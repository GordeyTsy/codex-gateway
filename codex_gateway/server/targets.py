from __future__ import annotations

import asyncio
import ipaddress
from typing import List, Tuple


def parse_target(value: str) -> Tuple[str, int]:
    value = value.strip()
    if not value:
        raise ValueError("target cannot be empty")

    host: str
    port_str: str
    if value.startswith("["):
        end = value.find("]")
        if end == -1:
            raise ValueError("invalid IPv6 target")
        host = value[1:end]
        remainder = value[end + 1 :]
        if not remainder.startswith(":"):
            raise ValueError("missing port in target")
        port_str = remainder[1:]
    else:
        if ":" not in value:
            raise ValueError("target must include host:port")
        host, port_str = value.rsplit(":", 1)

    if not port_str.isdigit():
        raise ValueError("port must be numeric")
    port = int(port_str)
    if port <= 0 or port > 65535:
        raise ValueError("invalid port range")
    return host, port


async def resolve_target(host: str, port: int) -> List[str]:
    loop = asyncio.get_running_loop()
    try:
        infos = await loop.getaddrinfo(host, port, type=0)
    except OSError as exc:
        try:
            ipaddress.ip_address(host)
            return [host]
        except ValueError:
            raise exc
    ips = []
    for _, _, _, _, sockaddr in infos:
        if sockaddr:
            ips.append(sockaddr[0])
    return ips
