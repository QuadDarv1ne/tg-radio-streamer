from __future__ import annotations

from bot.retunefm import is_retunefm_station_page, parse_retunefm_html, resolve_retunefm_page


def test_is_retunefm_page() -> None:
    assert is_retunefm_station_page("https://retunefm.com/radio/dfm-diskach-90-h/")
    assert not is_retunefm_station_page("https://retunefm.com/radio")
    assert not is_retunefm_station_page("https://stream.radioparadise.com/aac-320")


def test_parse_ld_json_stream() -> None:
    html = """
    <script type="application/ld+json">{"@type":"RadioStation","name":"DFM Test",
    "potentialAction":{"@type":"ListenAction","target":{"@type":"EntryPoint",
    "urlTemplate":"https://dfm-disc90.hostingradio.ru/disc9096.aacp"}}}</script>
    """
    stream, name = parse_retunefm_html(html)
    assert stream == "https://dfm-disc90.hostingradio.ru/disc9096.aacp"
    assert name == "DFM Test"


def test_resolve_page_uses_fetch(monkeypatch) -> None:
    html = '<script type="application/ld+json">{"@type":"RadioStation","name":"RP",'
    html += '"potentialAction":{"target":{"urlTemplate":"https://stream.radioparadise.com/aac-320"}}}</script>'

    monkeypatch.setattr("bot.retunefm._fetch_html", lambda url, **kw: html)
    stream, name = resolve_retunefm_page("https://retunefm.com/radio/radio-paradise-world-aac320/")
    assert stream == "https://stream.radioparadise.com/aac-320"
    assert name == "RP"
