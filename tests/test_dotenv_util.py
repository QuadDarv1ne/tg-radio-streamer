from pathlib import Path

from scripts.dotenv_util import update_dotenv_key


def test_update_dotenv_key_replace(tmp_path: Path) -> None:
    env = tmp_path / ".env"
    env.write_text("FOO=1\nCONTROL_URL=https://old.loca.lt\nBAR=2\n", encoding="utf-8")
    assert update_dotenv_key(env, "CONTROL_URL", "https://new.loca.lt") is True
    text = env.read_text(encoding="utf-8")
    assert "CONTROL_URL=https://new.loca.lt" in text
    assert "old.loca.lt" not in text
    assert "FOO=1" in text


def test_update_dotenv_key_noop(tmp_path: Path) -> None:
    env = tmp_path / ".env"
    env.write_text("CONTROL_URL=https://x.loca.lt\n", encoding="utf-8")
    assert update_dotenv_key(env, "CONTROL_URL", "https://x.loca.lt") is False
