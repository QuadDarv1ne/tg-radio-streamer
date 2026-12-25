from bot.control_http import default_control_timeout


def test_default_control_timeout_loca_lt() -> None:
    assert default_control_timeout("https://x.loca.lt") == 45.0


def test_default_control_timeout_env_override() -> None:
    assert default_control_timeout("https://x.loca.lt", "120") == 120.0
    assert default_control_timeout("https://x", "bad") == 20.0