const STEP = 501;
const STOP = 8;
const CHECKPOINT_MS = 300;
const UDP_LATENCY_GRACE_MS = 30;
const SLOW_PATH_RETRY_MS = 30000;
const PROBE = new Uint8Array([0]);

export class BattleMotion {
  constructor(socket) {
    this.socket = socket;
    this.forceUdp = new URLSearchParams(location.search).get('udp') === '1';
    this.offerSentAt = null;
    this.scene = 0;
    this.nextOffer = 0;
    this.lastMove = 0;
    this.lastReliable = 0;
    this.socket.addEventListener('close', () => this.reset());
  }

  send(frame) {
    const bytes = frame instanceof Uint8Array ? frame : new Uint8Array(frame);
    const view = new DataView(bytes.buffer, bytes.byteOffset, bytes.byteLength);
    const step = bytes.length === 17 && view.getUint16(2, true) === STEP && bytes[12] < STOP;
    const scene = step ? view.getUint32(13, true) : 0;
    const now = performance.now();
    if (scene) {
      this.lastMove = now;
      if (this.active && this.scene === scene && now - this.lastReliable < CHECKPOINT_MS) {
        const packet = new Uint8Array(8 + bytes.length);
        const header = new DataView(packet.buffer);
        header.setUint32(0, this.epoch, true);
        header.setUint32(4, ++this.sequence, true);
        packet.set(bytes, 8);
        if (this.write(packet)) return;
      }
    }
    this.socket.send(frame);
    if (this.armed) this.epoch += 1;
    this.scene = scene;
    this.lastReliable = now;
    if (scene && !this.transport && now >= this.nextOffer) this.requestOffer(now);
  }

  async requestOffer(now) {
    this.nextOffer = now + 5500;
    this.policy ??= fetch(new URL('../../api/auth_config', import.meta.url), {
      cache: 'no-store', signal: AbortSignal.timeout(2500),
    }).then(async response => response.ok ? (await response.json()).battleMotion : '').catch(() => '');
    const policy = await this.policy;
    if (policy !== 'available' && !(policy === 'opt-in' && this.forceUdp)) {
      this.nextOffer = Infinity;
      return;
    }
    if (!this.transport && this.scene && this.socket.readyState === WebSocket.OPEN) {
      this.offerSentAt = performance.now();
      this.socket.send(this.forceUdp ? 'bb-motion/1 opt-in' : 'bb-motion/1');
    }
  }

  control(message) {
    const info = JSON.parse(message);
    if (info.type === 'battle-motion' && this.offerSentAt !== null && !this.transport) {
      const tcpRtt = performance.now() - this.offerSentAt;
      this.offerSentAt = null;
      void this.connect(info, tcpRtt);
    } else if (info.type === 'battle-motion-ready' && this.armed) {
      this.active = true;
    }
  }

  async connect({ url, sha256 }, tcpRtt) {
    if (!/^https:\/\//.test(url) || !/^[\da-f]{64}$/.test(sha256)) return;
    const hash = Uint8Array.from(sha256.match(/../g), pair => Number.parseInt(pair, 16));
    let transport;
    try {
      transport = new WebTransport(url, {
        requireUnreliable: true,
        serverCertificateHashes: [{ algorithm: 'sha-256', value: hash }],
      });
      this.transport = transport;
      const close = () => { if (this.transport === transport) this.reset(); };
      transport.closed.then(close, close);
      this.timer = setTimeout(close, 2500);
      await transport.ready;
      if (this.transport !== transport) return;
      if (transport.datagrams.maxDatagramSize < 25) return close();
      this.writer = transport.datagrams.writable.getWriter();
      this.reader = transport.datagrams.readable.getReader();
      this.lastAck = performance.now();
      clearTimeout(this.timer);
      this.timer = setInterval(() => {
        const now = performance.now();
        if (now - this.lastAck > 1600 || now - this.lastMove > 10000) close();
        else this.write(PROBE);
      }, 400);
      const probeSentAt = performance.now();
      this.write(PROBE);
      while (this.transport === transport) {
        const { done, value } = await this.reader.read();
        if (done || this.transport !== transport) break;
        if (value.length === 1 && value[0] === PROBE[0]) {
          this.lastAck = performance.now();
          if (!this.armed && this.socket.readyState === WebSocket.OPEN) {
            const udpRtt = this.lastAck - probeSentAt;
            if (!this.forceUdp && udpRtt > tcpRtt + UDP_LATENCY_GRACE_MS) {
              this.nextOffer = this.lastAck + SLOW_PATH_RETRY_MS;
              return close();
            }
            this.socket.send('bb-motion/1 ready');
            this.armed = true;
            this.epoch = 0;
            this.sequence = 0;
          }
        }
      }
      close();
    } catch {
      if (this.transport === transport) this.reset();
    }
  }

  write(bytes) {
    const writer = this.writer;
    if (!writer || this.writing || writer.desiredSize <= 0) return false;
    this.writing = true;
    writer.write(bytes).then(() => {
      if (this.writer === writer) this.writing = false;
    }, () => {
      if (this.writer === writer) this.reset();
    });
    return true;
  }

  reset() {
    clearInterval(this.timer);
    const transport = this.transport;
    this.transport = this.writer = this.reader = null;
    this.active = this.armed = this.writing = false;
    this.offerSentAt = null;
    if (transport) transport.close();
  }
}
