from __future__ import annotations

import secrets
import threading
from dataclasses import dataclass, field
from pathlib import Path
from typing import Dict, Iterable, List, Optional

import yaml

from .policy import AllowRule, parse_allow_rule


@dataclass
class TLSConfig:
    cert_file: Path
    key_file: Path


@dataclass
class TokenPolicy:
    name: str
    secret: str
    allow: List[AllowRule]
    note: Optional[str] = None
    max_tunnels: Optional[int] = None
    idle_timeout_seconds: Optional[int] = None

    def allows_target(self, host: str, port: int, ips: Iterable[str]) -> bool:
        return any(rule.matches(host, port, ips) for rule in self.allow)


@dataclass
class GatewayDefaults:
    idle_timeout_seconds: int = 120
    max_tunnels_per_token: int = 16


@dataclass
class GatewayConfig:
    listen: str = "0.0.0.0:8443"
    tls: Optional[TLSConfig] = None
    defaults: GatewayDefaults = field(default_factory=GatewayDefaults)
    tokens: List[TokenPolicy] = field(default_factory=list)

    def token_by_secret(self, secret: str) -> Optional[TokenPolicy]:
        for token in self.tokens:
            if secrets.compare_digest(token.secret, secret):
                return token
        return None


def _load_tokens(raw_tokens: Iterable[dict]) -> List[TokenPolicy]:
    tokens: List[TokenPolicy] = []
    for entry in raw_tokens:
        allow_rules = entry.get("allow") or []
        if not allow_rules:
            raise ValueError(f"Token '{entry.get('name')}' must define at least one allow rule")
        parsed_rules = [parse_allow_rule(rule) for rule in allow_rules]
        tokens.append(
            TokenPolicy(
                name=entry.get("name") or "unnamed",
                secret=entry["secret"],
                allow=parsed_rules,
                note=entry.get("note"),
                max_tunnels=entry.get("max_tunnels"),
                idle_timeout_seconds=entry.get("idle_timeout_seconds"),
            )
        )
    return tokens


def load_config(path: Path) -> GatewayConfig:
    data = yaml.safe_load(path.read_text()) or {}
    tls_data = data.get("tls")
    tls = None
    if tls_data:
        tls = TLSConfig(cert_file=Path(tls_data["cert_file"]), key_file=Path(tls_data["key_file"]))

    defaults_data = data.get("defaults") or {}
    defaults = GatewayDefaults(
        idle_timeout_seconds=int(defaults_data.get("idle_timeout_seconds", 120)),
        max_tunnels_per_token=int(defaults_data.get("max_tunnels_per_token", 16)),
    )
    tokens = _load_tokens(data.get("tokens") or [])
    return GatewayConfig(listen=data.get("listen", "0.0.0.0:8443"), tls=tls, defaults=defaults, tokens=tokens)


def dump_config(config: GatewayConfig, path: Path) -> None:
    doc: Dict[str, object] = {
        "listen": config.listen,
        "defaults": {
            "idle_timeout_seconds": config.defaults.idle_timeout_seconds,
            "max_tunnels_per_token": config.defaults.max_tunnels_per_token,
        },
        "tokens": [
            {
                "name": token.name,
                "secret": token.secret,
                "allow": [rule.raw for rule in token.allow],
                "note": token.note,
                "max_tunnels": token.max_tunnels,
                "idle_timeout_seconds": token.idle_timeout_seconds,
            }
            for token in config.tokens
        ],
    }
    if config.tls:
        doc["tls"] = {"cert_file": str(config.tls.cert_file), "key_file": str(config.tls.key_file)}
    path.write_text(yaml.safe_dump(doc, sort_keys=False))


class ConfigStore:
    """Thread-safe, auto-reloading config holder."""

    def __init__(self, path: Path):
        self._path = path
        self._lock = threading.Lock()
        self._mtime: float = 0.0
        self._config: Optional[GatewayConfig] = None

    def current(self) -> GatewayConfig:
        with self._lock:
            stat = self._path.stat()
            if self._config is None or stat.st_mtime > self._mtime:
                self._config = load_config(self._path)
                self._mtime = stat.st_mtime
            return self._config

    def token_by_secret(self, secret: str) -> Optional[TokenPolicy]:
        return self.current().token_by_secret(secret)

