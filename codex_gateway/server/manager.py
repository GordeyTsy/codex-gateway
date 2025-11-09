from __future__ import annotations

import asyncio
import contextlib
import secrets
import time
from dataclasses import dataclass, field
from typing import Dict, Iterable, List, Optional

from ..config import ConfigStore, GatewayConfig, TokenPolicy


@dataclass
class Tunnel:
    tunnel_id: str
    token_name: str
    display_host: str
    target_host: str
    target_port: int
    reader: asyncio.StreamReader
    writer: asyncio.StreamWriter
    idle_timeout: int
    created_at: float = field(default_factory=lambda: time.time())
    last_activity: float = field(default_factory=lambda: time.time())
    upload_open: bool = True
    download_open: bool = True

    def mark_activity(self) -> None:
        self.last_activity = time.time()

    def mark_upload_closed(self) -> None:
        self.upload_open = False
        self.mark_activity()

    def mark_download_closed(self) -> None:
        self.download_open = False
        self.mark_activity()

    def is_finished(self) -> bool:
        return not self.upload_open and not self.download_open


class TunnelManager:
    def __init__(self, config_store: ConfigStore):
        self._config_store = config_store
        self._tunnels: Dict[str, Tunnel] = {}
        self._lock = asyncio.Lock()
        self._cleanup_task: Optional[asyncio.Task[None]] = None
        self._token_counts: Dict[str, int] = {}

    def start(self) -> None:
        if self._cleanup_task is None:
            loop = asyncio.get_running_loop()
            self._cleanup_task = loop.create_task(self._cleanup_loop())

    async def shutdown(self) -> None:
        if self._cleanup_task:
            self._cleanup_task.cancel()
            with contextlib.suppress(asyncio.CancelledError):
                await self._cleanup_task
            self._cleanup_task = None
        await self._close_all()

    async def create_tunnel(
        self,
        token: TokenPolicy,
        target_host: str,
        target_port: int,
        resolved_ips: Iterable[str],
    ) -> Tunnel:
        config = self._config_store.current()
        idle_timeout = token.idle_timeout_seconds or config.defaults.idle_timeout_seconds
        max_tunnels = token.max_tunnels or config.defaults.max_tunnels_per_token

        async with self._lock:
            current = self._token_counts.get(token.name, 0)
            if current >= max_tunnels:
                raise RuntimeError("too many active tunnels for this token")

            ip_list = list(resolved_ips)
            primary_ip = ip_list[0] if ip_list else None
            target_for_dial = primary_ip or target_host
            reader, writer = await asyncio.open_connection(target_for_dial, target_port)
            tunnel_id = secrets.token_hex(16)
            tunnel = Tunnel(
                tunnel_id=tunnel_id,
                token_name=token.name,
                display_host=f"{target_host}:{target_port}",
                target_host=target_for_dial,
                target_port=target_port,
                reader=reader,
                writer=writer,
                idle_timeout=idle_timeout,
            )
            self._tunnels[tunnel_id] = tunnel
            self._token_counts[token.name] = current + 1
            return tunnel

    async def get_tunnel(self, tunnel_id: str) -> Tunnel:
        tunnel = self._tunnels.get(tunnel_id)
        if not tunnel:
            raise KeyError("unknown tunnel")
        return tunnel

    async def close_tunnel(self, tunnel_id: str) -> None:
        async with self._lock:
            tunnel = self._tunnels.pop(tunnel_id, None)
            if tunnel:
                await self._terminate_tunnel(tunnel)

    async def _terminate_tunnel(self, tunnel: Tunnel) -> None:
        writer = tunnel.writer
        writer.close()
        with contextlib.suppress(Exception):
            await writer.wait_closed()
        self._token_counts[tunnel.token_name] = max(0, self._token_counts.get(tunnel.token_name, 1) - 1)

    async def _cleanup_loop(self) -> None:
        try:
            while True:
                await asyncio.sleep(5)
                now = time.time()
                stale: List[str] = []
                for tunnel_id, tunnel in list(self._tunnels.items()):
                    if now - tunnel.last_activity > tunnel.idle_timeout:
                        stale.append(tunnel_id)
                for tunnel_id in stale:
                    await self.close_tunnel(tunnel_id)
        except asyncio.CancelledError:
            raise

    async def _close_all(self) -> None:
        for tunnel_id in list(self._tunnels.keys()):
            await self.close_tunnel(tunnel_id)
