"""Resilient network transport helper for api.deepseek.com on macOS Fake-IP TUN setups.

When macOS VPN tools (Clash / Surge / Shadowrocket TUN) hijack `api.deepseek.com` into
RFC 2544 Fake-IP space (`198.18.0.0/15`), overseas proxy nodes frequently drop or fail
TLS handshakes (`[SSL: WRONG_VERSION_NUMBER]`) toward DeepSeek's domestic servers.
If Fake-IP hijacking is detected and a physical local interface (`en0` / `en1`) can
resolve and reach `api.deepseek.com` directly, this wrapper routes TCP via that physical
interface while preserving standard TLS SNI and certificate verification, falling back
cleanly to default OS routing if direct connection fails.
"""
from __future__ import annotations

import os
import socket
import struct
import subprocess
import sys
import threading
import time

DEEPSEEK_HOST = 'api.deepseek.com'
MACOS_IP_BOUND_IF = 25
PUBLIC_DNS_SERVERS = ('223.5.5.5', '119.29.29.29')
CACHE_TTL_SECONDS = 300.0

_LOCK = threading.Lock()
_CACHED_ROUTE: tuple[float, str | None, list[str]] = (0.0, None, [])


def _is_fake_ip_hijacked(host: str = DEEPSEEK_HOST) -> bool:
    try:
        infos = socket.getaddrinfo(host, 443, type=socket.SOCK_STREAM)
    except OSError:
        return False
    for family, _, _, _, sockaddr in infos:
        addr = str(sockaddr[0])
        if family == socket.AF_INET and (addr.startswith('198.18.') or addr.startswith('198.19.')):
            return True
        if ':c612:' in addr.lower() or ':c613:' in addr.lower():
            return True
    return False


def _parse_dns_a_records(packet: bytes, query_len: int) -> list[str]:
    if len(packet) < 12 + query_len:
        return []
    ancount = struct.unpack('>H', packet[6:8])[0]
    pos = 12 + query_len
    ips: list[str] = []
    for _ in range(ancount):
        if pos >= len(packet):
            break
        if packet[pos] & 0xC0 == 0xC0:
            pos += 2
        else:
            while pos < len(packet) and packet[pos] != 0:
                pos += 1 + packet[pos]
            pos += 1
        if pos + 10 > len(packet):
            break
        rtype, _, _, rdlen = struct.unpack('>HHIH', packet[pos:pos + 10])
        pos += 10
        if rtype == 1 and rdlen == 4 and pos + 4 <= len(packet):
            ip = socket.inet_ntoa(packet[pos:pos + 4])
            if not (ip.startswith('198.18.') or ip.startswith('198.19.') or ip.startswith('127.')):
                ips.append(ip)
        pos += rdlen
    return ips


def _resolve_direct_route() -> tuple[str | None, list[str]]:
    global _CACHED_ROUTE
    if sys.platform != 'darwin' or os.environ.get('QUANT_DISABLE_DEEPSEEK_DIRECT') == '1':
        return None, []
    now = time.monotonic()
    with _LOCK:
        ts, cached_ip, cached_targets = _CACHED_ROUTE
        if ts and (now - ts) < CACHE_TTL_SECONDS:
            return cached_ip, cached_targets

    if not _is_fake_ip_hijacked(DEEPSEEK_HOST):
        with _LOCK:
            _CACHED_ROUTE = (now, None, [])
        return None, []

    qname = b''.join(bytes([len(p)]) + p.encode('ascii') for p in DEEPSEEK_HOST.split('.')) + b'\x00'
    query = struct.pack('>HHHHHH', 0x5A3C, 0x0100, 1, 0, 0, 0) + qname + struct.pack('>HH', 1, 1)
    query_len = len(qname) + 4

    for iface in ('en0', 'en1', 'en2'):
        try:
            if_idx = socket.if_nametoindex(iface)
            local_ip = subprocess.check_output(['ipconfig', 'getifaddr', iface], text=True, timeout=1.5).strip()
            if not local_ip or local_ip.startswith('198.18.') or local_ip.startswith('127.'):
                continue
        except Exception:
            continue

        for dns_ip in PUBLIC_DNS_SERVERS:
            sock = None
            try:
                sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
                sock.setsockopt(socket.IPPROTO_IP, MACOS_IP_BOUND_IF, struct.pack('I', if_idx))
                sock.settimeout(1.8)
                sock.sendto(query, (dns_ip, 53))
                data, _ = sock.recvfrom(512)
                ips = _parse_dns_a_records(data, query_len)
                if ips:
                    with _LOCK:
                        _CACHED_ROUTE = (now, local_ip, ips)
                    return local_ip, ips
            except OSError:
                continue
            finally:
                if sock is not None:
                    sock.close()

    with _LOCK:
        _CACHED_ROUTE = (now, None, [])
    return None, []


class _DirectDeepSeekNetworkBackend:
    def __init__(self, inner):
        self._inner = inner

    def __getattr__(self, name: str):
        return getattr(self._inner, name)

    async def connect_tcp(self, host: str, port: int, timeout: float | None = None, local_address: str | None = None, socket_options=None):
        if host == DEEPSEEK_HOST and local_address is None:
            iface_ip, target_ips = _resolve_direct_route()
            if iface_ip and target_ips:
                for target_ip in target_ips[:2]:
                    try:
                        return await self._inner.connect_tcp(
                            target_ip, port, timeout=timeout, local_address=iface_ip, socket_options=socket_options,
                        )
                    except Exception:
                        continue
        return await self._inner.connect_tcp(
            host, port, timeout=timeout, local_address=local_address, socket_options=socket_options,
        )


def configure_deepseek_httpx_client(client):
    """Attach Fake-IP bypass backend to an httpx / httpx2 AsyncClient when applicable."""
    if sys.platform != 'darwin' or os.environ.get('QUANT_DISABLE_DEEPSEEK_DIRECT') == '1':
        return client
    transport = getattr(client, '_transport', None)
    pool = getattr(transport, '_pool', None)
    backend = getattr(pool, '_network_backend', None)
    if backend is None or isinstance(backend, _DirectDeepSeekNetworkBackend):
        return client
    iface_ip, target_ips = _resolve_direct_route()
    if iface_ip and target_ips:
        mounts = getattr(client, '_mounts', None)
        if isinstance(mounts, dict):
            mounts.clear()
        pool._network_backend = _DirectDeepSeekNetworkBackend(backend)
    return client
