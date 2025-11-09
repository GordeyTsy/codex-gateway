from __future__ import annotations

import ipaddress
from dataclasses import dataclass
from typing import Iterable, Optional


@dataclass
class AllowRule:
    raw: str
    kind: str
    host: Optional[str] = None
    suffix: Optional[str] = None
    network: Optional[ipaddress._BaseNetwork] = None
    port: Optional[int] = None

    def matches(self, host: str, port: int, ips: Iterable[str]) -> bool:
        if self.port is not None and port != self.port:
            return False
        host_lc = host.lower()

        if self.kind == "any":
            return True
        if self.kind == "exact_host":
            return host_lc == (self.host or "").lower()
        if self.kind == "suffix":
            suffix = (self.suffix or "").lower()
            return host_lc == suffix or host_lc.endswith(f".{suffix}")
        if self.kind == "cidr":
            network = self.network
            if network is None:
                return False
            for candidate in ips or []:
                try:
                    ip_obj = ipaddress.ip_address(candidate)
                except ValueError:
                    continue
                if ip_obj in network:
                    return True
            return False
        return False


def parse_allow_rule(raw: str) -> AllowRule:
    raw = raw.strip()
    if not raw:
        raise ValueError("Allow rule cannot be empty")
    if raw == "*":
        return AllowRule(raw=raw, kind="any")

    host, port = _split_host_port(raw)
    if "/" in host:
        network = ipaddress.ip_network(host, strict=False)
        if port is not None:
            raise ValueError(f"CIDR rule '{raw}' cannot pin a port")
        return AllowRule(raw=raw, kind="cidr", network=network)

    if host.startswith("*."):
        suffix = host[2:]
        if not suffix:
            raise ValueError(f"Invalid wildcard rule '{raw}'")
        return AllowRule(raw=raw, kind="suffix", suffix=suffix, port=port)

    return AllowRule(raw=raw, kind="exact_host", host=host, port=port)


def _split_host_port(value: str) -> tuple[str, Optional[int]]:
    if value.startswith("["):
        end = value.find("]")
        if end == -1:
            raise ValueError(f"Invalid IPv6 rule '{value}'")
        host = value[1:end]
        remainder = value[end + 1 :]
        if remainder.startswith(":"):
            return host, int(remainder[1:])
        return host, None

    if value.count(":") == 0:
        return value, None

    if value.count(":") == 1:
        host, port_str = value.split(":", 1)
        if port_str.isdigit():
            return host, int(port_str)
        return value, None

    # IPv6 without brackets is not allowed for host:port, treat as literal host.
    return value, None

