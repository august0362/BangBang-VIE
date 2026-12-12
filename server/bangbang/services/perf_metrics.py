"""B5 bounded performance telemetry for the gameplay server.

Records latency histograms and monotonic counters in-process with fixed
memory (no per-request logs, no unbounded sample lists). A read-only JSON
snapshot can be exposed on a loopback HTTP port only when
``BB_B5_METRICS=1``; recording itself costs a few microseconds and can be
disabled with ``BB_PERF_METRICS=0``.

This module never changes game rules, room state, or persistence.
"""
from __future__ import annotations

import json
import os
import threading
import time

try:
    import resource
except ImportError:
    resource = None

MAX_SAMPLES = 2048
ACTIVE = os.environ.get('BB_PERF_METRICS', '1') != '0'
_LOCK = threading.Lock()
_HISTS: dict[str, list] = {}
_COUNTERS: dict[str, float] = {}
_GAUGES: dict[str, float] = {}
_STARTED = time.monotonic()


class _Histogram:
    __slots__ = ('slots', 'index', 'count', 'total', 'lowest', 'highest')

    def __init__(self):
        self.slots: list[float] = []
        self.index = 0
        self.count = 0
        self.total = 0.0
        self.lowest = float('inf')
        self.highest = 0.0

    def add(self, value: float) -> None:
        value = float(value)
        if len(self.slots) < MAX_SAMPLES:
            self.slots.append(value)
        else:
            self.slots[self.index] = value
            self.index = (self.index + 1) % MAX_SAMPLES
        self.count += 1
        self.total += value
        if value < self.lowest:
            self.lowest = value
        if value > self.highest:
            self.highest = value


def _hist(name: str) -> _Histogram:
    hist = _HISTS.get(name)
    if hist is None:
        hist = _HISTS[name] = _Histogram()
    return hist


def observe(name: str, milliseconds: float) -> None:
    """Record one latency sample in milliseconds."""
    if not ACTIVE:
        return
    with _LOCK:
        _hist(name).add(milliseconds)


def incr(name: str, amount: float = 1.0) -> None:
    if not ACTIVE:
        return
    with _LOCK:
        _COUNTERS[name] = _COUNTERS.get(name, 0.0) + amount


def gauge(name: str, value: float) -> None:
    if not ACTIVE:
        return
    with _LOCK:
        _GAUGES[name] = float(value)


def _percentile(ordered: list[float], fraction: float) -> float:
    if not ordered:
        return 0.0
    index = min(len(ordered) - 1, max(0, int(round(fraction * (len(ordered) - 1)))))
    return ordered[index]


def snapshot(reset: bool = False) -> dict:
    global _STARTED
    with _LOCK:
        histograms = {}
        for name, hist in _HISTS.items():
            if not hist.slots:
                continue
            ordered = sorted(hist.slots)
            histograms[name] = {
                'count': hist.count,
                'samples': len(ordered),
                'mean': round(hist.total / hist.count, 4) if hist.count else 0.0,
                'min': round(hist.lowest, 4) if hist.lowest != float('inf') else 0.0,
                'p50': round(_percentile(ordered, 0.50), 4),
                'p95': round(_percentile(ordered, 0.95), 4),
                'p99': round(_percentile(ordered, 0.99), 4),
                'max': round(hist.highest, 4),
            }
        counters = dict(_COUNTERS)
        gauges = dict(_GAUGES)
        if reset:
            _HISTS.clear()
            _COUNTERS.clear()
            _GAUGES.clear()
            _STARTED = time.monotonic()
    try:
        peak_kb = resource.getrusage(resource.RUSAGE_SELF).ru_maxrss
        cpu = resource.getrusage(resource.RUSAGE_SELF)
        with open('/proc/self/statm', 'r', encoding='ascii') as handle:
            current_kb = int(handle.read().split()[1]) * (os.sysconf('SC_PAGE_SIZE') // 1024)
    except (AttributeError, OSError, ValueError, IndexError):
        peak_kb, current_kb, cpu = 0, 0, None
    import gc
    return {
        'ts_ms': int(time.time() * 1000),
        'uptime_s': round(time.monotonic() - _STARTED, 3),
        'pid': os.getpid(),
        'rss_mb': round(current_kb / 1024.0, 2),
        'rss_peak_mb': round(peak_kb / 1024.0, 2),
        'cpu_s': round(cpu.ru_utime + cpu.ru_stime, 3) if cpu else None,
        'threads': threading.active_count(),
        'gc_counts': list(gc.get_count()),
        'counters': counters,
        'gauges': gauges,
        'histograms': histograms,
    }


def memory_report(limit: int = 20) -> dict:
    """On-demand object census; never called from the game loop."""
    import gc
    import sys
    from collections import Counter
    counts: Counter = Counter()
    sizes: Counter = Counter()
    total = 0
    for obj in gc.get_objects():
        total += 1
        try:
            name = type(obj).__name__
            counts[name] += 1
            sizes[name] += sys.getsizeof(obj)
        except (TypeError, OSError):
            continue
    return {
        'objects': total,
        'types': [{'type': name, 'count': count,
                   'shallow_mb': round(sizes[name] / 1e6, 2)}
                  for name, count in counts.most_common(limit)],
        'sizes': [{'type': name, 'count': counts[name],
                   'shallow_mb': round(size / 1e6, 2)}
                  for name, size in sizes.most_common(limit)],
        'gc_counts': list(gc.get_count()),
        'gc_threshold': list(gc.get_threshold()),
    }


def _handler_factory():
    from http.server import BaseHTTPRequestHandler

    class Handler(BaseHTTPRequestHandler):
        protocol_version = 'HTTP/1.1'

        def log_message(self, fmt, *args):
            return

        def do_GET(self):
            from urllib.parse import urlsplit
            path = urlsplit(self.path).path
            if path not in ('/b5/metrics', '/b5/metrics/'):
                self.send_error(404)
                return
            reset = 'reset=1' in self.path
            value = memory_report() if 'memory=1' in self.path else snapshot(reset=reset)
            body = json.dumps(value, separators=(',', ':')).encode('utf-8')
            self.send_response(200)
            self.send_header('Content-Type', 'application/json')
            self.send_header('Cache-Control', 'no-store')
            self.send_header('Content-Length', str(len(body)))
            self.end_headers()
            self.wfile.write(body)

    return Handler


def start_http(bind: str = '127.0.0.1', port: int = 19401) -> object:
    """Start the read-only metrics endpoint; returns the server object."""
    from http.server import ThreadingHTTPServer

    server = ThreadingHTTPServer((bind, int(port)), _handler_factory())
    server.daemon_threads = True
    thread = threading.Thread(target=server.serve_forever, name='bb-b5-metrics', daemon=True)
    thread.start()
    return server
