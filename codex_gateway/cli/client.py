from __future__ import annotations

import asyncio
import signal
from dataclasses import dataclass
from pathlib import Path
from typing import Optional

import httpx
import typer
from rich.console import Console


console = Console()
cli_app = typer.Typer(help="Expose TCP services through the HTTPS Codex Gateway")


@dataclass
class ListenEndpoint:
    host: str
    port: int


def _parse_listen(value: str) -> ListenEndpoint:
    if value.startswith("["):
        end = value.find("]")
        if end == -1:
            raise typer.BadParameter("invalid IPv6 listen address")
        host = value[1:end]
        rest = value[end + 1 :]
        if not rest.startswith(":"):
            raise typer.BadParameter("missing port in listen")
        port = int(rest[1:])
        return ListenEndpoint(host, port)
    if ":" not in value:
        raise typer.BadParameter("listen must be host:port")
    host, port_str = value.rsplit(":", 1)
    port = int(port_str)
    return ListenEndpoint(host, port)


async def _handle_connection(
    reader: asyncio.StreamReader,
    writer: asyncio.StreamWriter,
    client: httpx.AsyncClient,
    token: str,
    target: str,
) -> None:
    peer = writer.get_extra_info("peername")
    console.log(f"Accepted connection from {peer}")

    try:
        resp = await client.post("/v1/tunnels", json={"token": token, "target": target})
        resp.raise_for_status()
        tunnel_id = resp.json()["tunnel_id"]
    except Exception as exc:
        console.log(f"[red]Failed to create tunnel: {exc}[/red]")
        writer.close()
        await writer.wait_closed()
        return

    async def pump_upload() -> None:
        async def body():
            while True:
                data = await reader.read(65536)
                if not data:
                    break
                yield data

        async with client.stream("POST", f"/v1/tunnels/{tunnel_id}/upload", content=body()) as upload_resp:
            upload_resp.raise_for_status()

    async def pump_download() -> None:
        async with client.stream("GET", f"/v1/tunnels/{tunnel_id}/download") as download_resp:
            download_resp.raise_for_status()
            async for chunk in download_resp.aiter_raw():
                if not chunk:
                    break
                writer.write(chunk)
                await writer.drain()

    async def close_remote() -> None:
        try:
            await client.delete(f"/v1/tunnels/{tunnel_id}")
        except Exception:
            pass

    tasks = [
        asyncio.create_task(pump_upload(), name="upload"),
        asyncio.create_task(pump_download(), name="download"),
    ]
    try:
        await asyncio.gather(*tasks)
    except Exception as exc:
        console.log(f"[red]Tunnel error: {exc}[/red]")
    finally:
        for task in tasks:
            if not task.done():
                task.cancel()
        await asyncio.gather(*tasks, return_exceptions=True)
    await close_remote()
    writer.close()
    await writer.wait_closed()
    console.log(f"Closed connection from {peer}")


@cli_app.command("tunnel")
def tunnel_command(
    gateway_url: str = typer.Option(
        ...,
        "--gateway-url",
        envvar="CODEX_GATEWAY_URL",
        help="Base HTTPS URL of the Codex Gateway (e.g. https://gateway.example.com)",
    ),
    token: str = typer.Option(..., "--token", envvar="CODEX_GATEWAY_TOKEN", help="Access token"),
    target: str = typer.Option(..., "--target", envvar="CODEX_GATEWAY_TARGET", help="Target host:port"),
    listen: str = typer.Option(
        "127.0.0.1:9000", "--listen", "-l", envvar="CODEX_GATEWAY_LISTEN", help="Local listen address"
    ),
    ca_file: Optional[Path] = typer.Option(
        None,
        "--ca-file",
        help="Custom CA bundle for validating the gateway certificate",
        exists=True,
        readable=True,
    ),
) -> None:
    endpoint = _parse_listen(listen)

    async def runner() -> None:
        timeout = httpx.Timeout(60.0, read=None)
        verify: object = str(ca_file) if ca_file else True
        async with httpx.AsyncClient(base_url=gateway_url, verify=verify, timeout=timeout) as client:
            server = await asyncio.start_server(
                lambda r, w: _handle_connection(r, w, client, token, target), endpoint.host, endpoint.port
            )
            addrs = ", ".join(str(sock.getsockname()) for sock in server.sockets or [])
            console.print(f"[green]Listening on {addrs}, forwarding to {target} via {gateway_url}[/green]")

            stop_event = asyncio.Event()

            def _signal_handler(*_: object) -> None:
                stop_event.set()

            loop = asyncio.get_running_loop()
            for sig in (signal.SIGINT, signal.SIGTERM):
                loop.add_signal_handler(sig, _signal_handler)

            await stop_event.wait()
            server.close()
            await server.wait_closed()

    asyncio.run(runner())


app = cli_app
