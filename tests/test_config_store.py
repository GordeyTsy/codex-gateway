from pathlib import Path

from codex_gateway.config import ConfigStore, GatewayConfig, GatewayDefaults, TokenPolicy, dump_config
from codex_gateway.policy import parse_allow_rule


def test_config_store_reload(tmp_path: Path):
    cfg_path = tmp_path / "gateway.yaml"
    token = TokenPolicy(
        name="test",
        secret="s3cret",
        allow=[parse_allow_rule("service.local:8080")],
    )
    config = GatewayConfig(tokens=[token])
    dump_config(config, cfg_path)

    store = ConfigStore(cfg_path)
    assert store.token_by_secret("s3cret") is not None

    # mutate and ensure reload picks change
    token2 = TokenPolicy(name="new", secret="abc", allow=[parse_allow_rule("*.svc.cluster.local")])
    config.tokens.append(token2)
    dump_config(config, cfg_path)

    assert store.token_by_secret("abc") is not None
