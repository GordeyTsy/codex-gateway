from __future__ import annotations

import asyncio
import contextlib
import logging
from pathlib import Path
from typing import AsyncIterator

from fastapi import FastAPI, HTTPException, Request, Response
from fastapi.responses import JSONResponse, StreamingResponse
from pydantic import BaseModel

from ..config import ConfigStore, TokenPolicy
from .manager import TunnelManager
from .targets import parse_target, resolve_target


class CreateTunnelPayload(BaseModel):
    token: str
    target: str


logger = logging.getLogger("uvicorn.error")


def create_app(config_path: Path) -> FastAPI:
    config_store = ConfigStore(config_path)
    manager = TunnelManager(config_store)
    app = FastAPI(title="Codex Gateway", version="0.1.0")

    def ensure_token(secret: str) -> TokenPolicy:
        token = config_store.token_by_secret(secret)
        if not token:
            raise HTTPException(status_code=401, detail="invalid token")
        return token

    @app.on_event("startup")
    async def _startup() -> None:
        manager.start()

    @app.on_event("shutdown")
    async def _shutdown() -> None:
        await manager.shutdown()

    @app.get("/healthz")
    async def health() -> dict[str, str]:
        return {"status": "ok"}

    @app.post("/v1/tunnels")
    async def create_tunnel(payload: CreateTunnelPayload) -> JSONResponse:
        token = ensure_token(payload.token)
        try:
            host, port = parse_target(payload.target)
        except ValueError as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc

        host_allowed = token.allows_target(host, port, [])
        try:
            ips = await resolve_target(host, port)
        except OSError as exc:
            if not host_allowed:
                raise HTTPException(status_code=403, detail="target not allowed for this token") from exc
            logger.warning("Failed to resolve %s:%s - %s", host, port, exc)
            print(f"[gateway] failed to resolve {host}:{port} -> {exc}")
            raise HTTPException(status_code=502, detail=f"failed to resolve target: {exc}") from exc

        if not token.allows_target(host, port, ips) and not host_allowed:
            raise HTTPException(status_code=403, detail="target not allowed for this token")

        try:
            tunnel = await manager.create_tunnel(token, host, port, ips)
        except RuntimeError as exc:
            raise HTTPException(status_code=429, detail=str(exc)) from exc
        except OSError as exc:
            logger.warning("Failed to connect %s:%s - %s", host, port, exc)
            print(f"[gateway] failed to connect {host}:{port} -> {exc}")
            raise HTTPException(status_code=502, detail=f"failed to connect target: {exc}") from exc

        return JSONResponse({"tunnel_id": tunnel.tunnel_id, "target": tunnel.display_host})

    @app.post("/v1/tunnels/{tunnel_id}/upload")
    async def upload(tunnel_id: str, request: Request) -> Response:
        try:
            tunnel = await manager.get_tunnel(tunnel_id)
        except KeyError:
            raise HTTPException(status_code=404, detail="unknown tunnel")
        if not tunnel.upload_open:
            raise HTTPException(status_code=409, detail="upload already finished")

        writer = tunnel.writer
        try:
            async for chunk in request.stream():
                if not chunk:
                    continue
                writer.write(chunk)
                await writer.drain()
                tunnel.mark_activity()
        except asyncio.CancelledError:
            raise
        except Exception as exc:  # pragma: no cover - network failure
            raise HTTPException(status_code=500, detail=f"failed to write to target: {exc}") from exc
        finally:
            with contextlib.suppress(Exception):
                writer.write_eof()
                await writer.drain()
            tunnel.mark_upload_closed()
            if tunnel.is_finished():
                await manager.close_tunnel(tunnel_id)
        return Response(status_code=204)

    @app.get("/v1/tunnels/{tunnel_id}/download")
    async def download(tunnel_id: str) -> StreamingResponse:
        try:
            tunnel = await manager.get_tunnel(tunnel_id)
        except KeyError:
            raise HTTPException(status_code=404, detail="unknown tunnel")
        if not tunnel.download_open:
            raise HTTPException(status_code=409, detail="download already finished")

        async def reader() -> AsyncIterator[bytes]:
            try:
                while True:
                    chunk = await tunnel.reader.read(65536)
                    if not chunk:
                        break
                    tunnel.mark_activity()
                    yield chunk
            finally:
                tunnel.mark_download_closed()
                if tunnel.is_finished():
                    await manager.close_tunnel(tunnel_id)

        return StreamingResponse(reader(), media_type="application/octet-stream")

    @app.delete("/v1/tunnels/{tunnel_id}")
    async def delete_tunnel(tunnel_id: str) -> Response:
        await manager.close_tunnel(tunnel_id)
        return Response(status_code=204)

    return app
