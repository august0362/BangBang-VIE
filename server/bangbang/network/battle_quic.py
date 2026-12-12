"""Optional HTTP/3 WebTransport listener for battle movement datagrams."""
from __future__ import annotations

import asyncio
import ipaddress
import logging
import secrets
import threading
import time
from datetime import datetime, timedelta, timezone
from urllib.parse import urlsplit

from aioquic.asyncio import QuicConnectionProtocol
from aioquic.asyncio.server import QuicServer
from aioquic.h3.connection import H3_ALPN, H3Connection
from aioquic.h3.events import DatagramReceived, HeadersReceived, WebTransportStreamDataReceived
from aioquic.quic.configuration import QuicConfiguration
from aioquic.quic.events import ProtocolNegotiated
from cryptography import x509
from cryptography.hazmat.primitives import hashes
from cryptography.hazmat.primitives.asymmetric import ec


log = logging.getLogger('bangbang.battle_quic')
PREFIX = b'/motion/'
TICKET_LIFE = 8
MAX_CONNECTIONS = 120
PING = b'\x00'


class BattleQuic:
    def __init__(self, endpoint, origin, bind, opt_in):
        url = urlsplit(endpoint)
        if (url.scheme != 'https' or not url.hostname or url.username is not None
                or url.path not in ('', '/') or url.query or url.fragment or not origin):
            raise ValueError('Invalid battle QUIC endpoint or game origin')
        self.url = f'https://{url.netloc}'
        self.hostname = url.hostname
        self.authority = url.netloc.encode('ascii')
        self.origin = origin.encode('ascii')
        self.bind = bind
        self.opt_in = opt_in
        self.config = QuicConfiguration(is_client=False, alpn_protocols=H3_ALPN,
                                        idle_timeout=12, max_datagram_frame_size=65535,
                                        max_data=16384, max_stream_data=4096)
        self._lock = threading.Lock()
        self._tickets = {}
        self._fingerprint = ''
        self._started = threading.Event()
        self._loop = None
        self._stop = None

    def _certificate(self):
        key = ec.generate_private_key(ec.SECP256R1())
        subject = x509.Name([x509.NameAttribute(x509.NameOID.COMMON_NAME, self.hostname)])
        try:
            san = x509.IPAddress(ipaddress.ip_address(self.hostname))
        except ValueError:
            san = x509.DNSName(self.hostname)
        now = datetime.now(timezone.utc)
        cert = (x509.CertificateBuilder().subject_name(subject).issuer_name(subject)
                .public_key(key.public_key()).serial_number(x509.random_serial_number())
                .not_valid_before(now - timedelta(minutes=5)).not_valid_after(now + timedelta(days=13))
                .add_extension(x509.SubjectAlternativeName([san]), critical=False).sign(key, hashes.SHA256()))
        with self._lock:
            self.config.certificate = cert
            self.config.private_key = key
            self._fingerprint = cert.fingerprint(hashes.SHA256()).hex()

    def offer(self, relay):
        now = time.monotonic()
        with self._lock:
            for old, (expiry, _) in list(self._tickets.items()):
                if expiry <= now:
                    del self._tickets[old]
            if not self._fingerprint or len(self._tickets) >= MAX_CONNECTIONS:
                return None
            ticket = secrets.token_urlsafe(24)
            self._tickets[ticket] = (now + TICKET_LIFE, relay)
            offer = {'url': f'{self.url}/motion/{ticket}', 'sha256': self._fingerprint}
        relay.offer(ticket)
        return offer

    def claim(self, ticket):
        with self._lock:
            result = self._tickets.pop(ticket, None)
        if result and result[0] > time.monotonic() and result[1].authenticate(ticket):
            return result[1]
        return None

    async def _serve(self):
        loop = asyncio.get_running_loop()
        self._certificate()
        _, server = await loop.create_datagram_endpoint(
            lambda: LimitedServer(configuration=self.config, retry=True, create_protocol=self._protocol),
            local_addr=self.bind,
        )
        self._loop, self._stop = loop, asyncio.Event()
        self._started.set()
        try:
            while not self._stop.is_set():
                try:
                    await asyncio.wait_for(self._stop.wait(), timeout=timedelta(days=12).total_seconds())
                except TimeoutError:
                    self._certificate()
        finally:
            self._loop = None
            server.close()

    def _protocol(self, *args, **kwargs):
        return BattleProtocol(*args, service=self, **kwargs)

    def start(self):
        def run():
            try:
                asyncio.run(self._serve())
            except Exception:
                log.exception('Could not start the battle QUIC listener')
            finally:
                self._started.set()
        threading.Thread(target=run, name='bb-battle-quic', daemon=True).start()
        return self._started.wait(3) and self._loop is not None

    def close(self):
        loop = self._loop
        if loop is not None:
            loop.call_soon_threadsafe(self._stop.set)


class LimitedServer(QuicServer):
    def datagram_received(self, data, addr):
        # Each connection can have several active connection IDs. Keep a
        # bounded table and let established connections continue at the cap.
        if len(self._protocols) >= MAX_CONNECTIONS * 8:
            from aioquic.buffer import Buffer
            from aioquic.quic.packet import pull_quic_header
            try:
                header = pull_quic_header(Buffer(data=data), host_cid_length=self._configuration.connection_id_length)
            except ValueError:
                return
            if header.destination_cid not in self._protocols:
                return
        super().datagram_received(data, addr)


class BattleProtocol(QuicConnectionProtocol):
    def __init__(self, *args, service, **kwargs):
        super().__init__(*args, **kwargs)
        self.service = service
        self.http = None
        self.stream_id = None
        self.relay = None
        self.ticket = None
        self.budget = 60.0
        self.last = time.monotonic()

    def quic_event_received(self, event):
        if isinstance(event, ProtocolNegotiated):
            self.http = H3Connection(self.quic_connection, enable_webtransport=True)
        if self.http is None:
            return
        for received in self.http.handle_event(event):
            if isinstance(received, HeadersReceived):
                self._connect(received)
            elif isinstance(received, DatagramReceived) and received.stream_id == self.stream_id:
                self._receive(received.data)
            elif isinstance(received, WebTransportStreamDataReceived):
                self.close(reason_phrase='Datagrams only')

    def _connect(self, request):
        headers = dict(request.headers)
        path = headers.get(b':path', b'')
        if (self.stream_id is None and not request.stream_ended and headers.get(b':method') == b'CONNECT'
                and headers.get(b':protocol') == b'webtransport' and headers.get(b':scheme') == b'https'
                and headers.get(b':authority') == self.service.authority
                and headers.get(b'origin') == self.service.origin
                and path.startswith(PREFIX) and len(path) == len(PREFIX) + 32 and path.isascii()):
            ticket = path[len(PREFIX):].decode('ascii')
            relay = self.service.claim(ticket)
            if relay is not None:
                self.stream_id, self.relay, self.ticket = request.stream_id, relay, ticket
                self.http.send_headers(request.stream_id, [(b':status', b'200'), (b'sec-webtransport-http3-draft', b'draft02')])
                return
        self.http.send_headers(request.stream_id, [(b':status', b'403')], end_stream=True)

    def _receive(self, data):
        now = time.monotonic()
        self.budget = min(60.0, self.budget + (now - self.last) * 45) - 1
        self.last = now
        if self.budget < 0 or not self.relay.accepts(self.ticket):
            self.close(reason_phrase='Battle motion session ended')
        elif data == PING:
            self.http.send_datagram(self.stream_id, PING)
        else:
            self.relay.submit(self.ticket, data)
