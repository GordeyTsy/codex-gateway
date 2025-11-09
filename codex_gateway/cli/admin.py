from __future__ import annotations

import secrets
from pathlib import Path
from typing import List, Optional

import typer
from rich.table import Table
from rich.console import Console

from ..config import (
    GatewayConfig,
    TokenPolicy,
    dump_config,
    load_config,
)
from ..policy import parse_allow_rule

cli_app = typer.Typer(help="Manage Codex Gateway tokens")
console = Console()


def _load_config(path: Path) -> GatewayConfig:
    if path.exists():
        return load_config(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    cfg = GatewayConfig()
    dump_config(cfg, path)
    return cfg


@cli_app.command("list")
def list_tokens(
    config: Path = typer.Option(..., "--config", "-c", help="Path to gateway config", exists=False),
) -> None:
    cfg = _load_config(config)
    table = Table(title="Configured tokens")
    table.add_column("Name")
    table.add_column("Secret")
    table.add_column("Allowed targets")
    table.add_column("Notes")
    for token in cfg.tokens:
        allow = "\n".join(rule.raw for rule in token.allow)
        table.add_row(token.name, token.secret, allow, token.note or "")
    console.print(table)


@cli_app.command("create")
def create_token(
    config: Path = typer.Option(..., "--config", "-c", help="Path to gateway config", exists=False),
    name: str = typer.Option(..., "--name", "-n", help="Token name"),
    allow: List[str] = typer.Option(..., "--allow", "-a", help="Allowed host[:port] or CIDR", metavar="TARGET"),
    note: Optional[str] = typer.Option(None, "--note", help="Free-form description"),
    secret: Optional[str] = typer.Option(None, "--secret", help="Optional pre-defined secret"),
    max_tunnels: Optional[int] = typer.Option(None, "--max-tunnels", help="Override max tunnels for this token"),
    idle_timeout: Optional[int] = typer.Option(None, "--idle-timeout", help="Override idle timeout seconds"),
) -> None:
    cfg = _load_config(config)
    if any(token.name == name for token in cfg.tokens):
        raise typer.BadParameter(f"Token '{name}' already exists")
    generated_secret = secret or secrets.token_urlsafe(32)
    rules = [parse_allow_rule(item) for item in allow]
    cfg.tokens.append(
        TokenPolicy(
            name=name,
            secret=generated_secret,
            allow=rules,
            note=note,
            max_tunnels=max_tunnels,
            idle_timeout_seconds=idle_timeout,
        )
    )
    dump_config(cfg, config)
    console.print(f"[green]Token '{name}' created. Secret:[/green] {generated_secret}")


@cli_app.command("delete")
def delete_token(
    config: Path = typer.Option(..., "--config", "-c", help="Path to gateway config"),
    name: str = typer.Option(..., "--name", "-n", help="Token to delete"),
) -> None:
    cfg = _load_config(config)
    before = len(cfg.tokens)
    cfg.tokens = [token for token in cfg.tokens if token.name != name]
    if len(cfg.tokens) == before:
        raise typer.BadParameter(f"Token '{name}' not found")
    dump_config(cfg, config)
    console.print(f"[yellow]Token '{name}' deleted[/yellow]")


app = cli_app
