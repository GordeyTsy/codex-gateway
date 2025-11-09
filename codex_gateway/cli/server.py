from __future__ import annotations

from pathlib import Path
from typing import Optional

import typer
import uvicorn

from ..config import load_config
from ..server.app import create_app

cli_app = typer.Typer(help="Run the Codex Gateway server")


def _split_listen(value: str) -> tuple[str, int]:
    if ":" not in value:
        raise typer.BadParameter("listen must be host:port")
    host, port_str = value.rsplit(":", 1)
    return host or "0.0.0.0", int(port_str)


@cli_app.command("serve")
def serve(
    config: Path = typer.Option(..., "--config", "-c", help="Path to gateway config (YAML)", exists=True),
    reload: bool = typer.Option(False, "--reload", help="Enable auto-reload (dev only)"),
) -> None:
    cfg = load_config(config)
    host, port = _split_listen(cfg.listen)
    ssl_certfile: Optional[str] = None
    ssl_keyfile: Optional[str] = None
    if cfg.tls:
        ssl_certfile = str(cfg.tls.cert_file)
        ssl_keyfile = str(cfg.tls.key_file)

    app = create_app(config)
    uvicorn_config = uvicorn.Config(
        app,
        host=host,
        port=port,
        ssl_certfile=ssl_certfile,
        ssl_keyfile=ssl_keyfile,
        reload=reload,
        log_level="info",
    )
    server = uvicorn.Server(uvicorn_config)
    server.run()


app = cli_app
