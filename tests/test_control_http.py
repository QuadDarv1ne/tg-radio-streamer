from bot.control_http import (
    control_token_valid,
    default_control_timeout,
    extract_control_token,
    format_worker_http_error,
)


def test_default_control_timeout_loca_lt() -> None:
    assert default_control_timeout("https://x.loca.lt") == 45.0


def test_default_control_timeout_env_override() -> None:
    assert default_control_timeout("https://x.loca.lt", "120") == 120.0
    assert default_control_timeout("https://x", "bad") == 20.0


def test_extract_control_token_header_and_bearer() -> None:
    assert extract_control_token({"X-Control-Token": "abc"}) == "abc"
    assert extract_control_token({"Authorization": "Bearer xyz"}) == "xyz"
    assert extract_control_token({}) == ""


def test_control_token_valid() -> None:
    assert control_token_valid({"X-Control-Token": "secret"}, "secret")
    assert control_token_valid({"Authorization": "Bearer secret"}, "secret")
    assert not control_token_valid({"Authorization": "Bearer nope"}, "secret")


def test_format_worker_http_error_tunnel_hint() -> None:
    msg = format_worker_http_error(502, "Bad Gateway", "https://x.loca.lt")
    assert "502" in msg and "localtunnel" in msg
