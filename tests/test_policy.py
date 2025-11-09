from codex_gateway.policy import parse_allow_rule


def test_exact_host_match():
    rule = parse_allow_rule("db.internal:5432")
    assert rule.matches("db.internal", 5432, [])
    assert not rule.matches("db.internal", 5433, [])
    assert not rule.matches("other.internal", 5432, [])


def test_suffix_match():
    any_port_rule = parse_allow_rule("*.svc.cluster.local")
    assert any_port_rule.matches("api.svc.cluster.local", 80, [])
    assert any_port_rule.matches("api.svc.cluster.local", 81, [])
    assert not any_port_rule.matches("cluster.local", 80, [])

    specific_port_rule = parse_allow_rule("*.svc.cluster.local:443")
    assert specific_port_rule.matches("api.svc.cluster.local", 443, [])
    assert not specific_port_rule.matches("api.svc.cluster.local", 444, [])


def test_cidr_match():
    rule = parse_allow_rule("10.0.0.0/24")
    assert rule.matches("ignored", 8080, ["10.0.0.5"])
    assert not rule.matches("ignored", 8080, ["10.0.1.5"])
