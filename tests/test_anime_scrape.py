import base64
import json
from itertools import cycle

import pytest
import requests

from qanime import anime_scrape


class FakeResponse:
    """Udaje obiekt odpowiedzi z requests."""
    def __init__(self, data=None, text="", status=200):
        self.data = data
        self.text = text
        self.status_code = status

    def raise_for_status(self):
        if self.status_code >= 400:
            raise requests.exceptions.HTTPError(response=self)

    def json(self):
        if self.data is None:
            raise ValueError("not JSON")
        return self.data


def encrypt_blob(payload: dict) -> str:
    """Odwrotność deobfuscate_blob: JSON -> XOR z kluczem -> base64."""
    raw = json.dumps(payload).encode("utf-8")
    xored = bytes(b ^ k for b, k in zip(raw, cycle(b"otaku-embed-v1")))
    return base64.b64encode(xored).decode("ascii")

HIANIME_EPISODES_HTML = """
<a title="To You Two Thousand Years Later"
   class="ssl-item ep-item"
   data-number="1"
   data-id="4402"
   href="https://hianime.fm/watch/attack-on-titan-240?ep=4402">
    <div class="ssli-order">1</div>
    <div class="ssli-detail">
        <div class="ep-name dynamic-name"
             data-jname="Ni Sen-Nen-Go no Kimi e"
             title="To You Two Thousand Years Later">
            To You Two Thousand Years Later
        </div>
    </div>
    <div class="ssli-btn">
        <div class="btn btn-circle"><i class="fas fa-play"></i></div>
    </div>
    <div class="clearfix"></div>
</a>
"""

HIANIME_DOWNLOAD_M3U8_HTML = """
<div class="server-item" data-type="sub" data-server-name="ZokoAnime"
     data-hash="aHR0cHM6Ly96b2tvYW5pbWUudmlkZW8vc3RyZWFtL21hbC8xNjQ5OC8xL3N1Yg=="></div>
<div class="server-item" data-type="sub" data-server-name="HD-1"
     data-hash="aHR0cHM6Ly9tZWdhcGxheS5idXp6L3N0cmVhbS9zLTIvMzMwMy9zdWI/cz10Y2Ru"></div>
"""

def test_hianime_episodes(monkeypatch):
    monkeypatch.setattr(requests, "get", lambda *args, **kwargs: FakeResponse({"html": HIANIME_EPISODES_HTML}))
    result = anime_scrape.hianime_episodes(240)
    assert result == [
        {"id": "4402", "number": "1", "title": "To You Two Thousand Years Later"}
    ]

def test_hianime_download_m3u8(monkeypatch):
    monkeypatch.setattr(requests, "get", lambda *args, **kwargs: FakeResponse({"html": HIANIME_DOWNLOAD_M3U8_HTML}))
    result = anime_scrape.hianime_download_m3u8(4402, "sub")
    assert result == {
        "type": "sub", "name": "ZokoAnime", "embed_url": "https://zokoanime.video/stream/mal/16498/1/sub"
    }


# --- search ---

HIANIME_SEARCH_HTML = """
<div class="flw-item">
    <img data-src="https://img.example/aot.jpg" src="placeholder.gif">
    <h3 class="film-name">
        <a title="Attack on Titan" href="/attack-on-titan-112">Attack on Titan</a>
    </h3>
    <div class="description">  Humans fight titans.  </div>
</div>
<div class="flw-item">
    <img src="https://img.example/aot2.jpg">
    <h3 class="film-name">
        <a title="Attack on Titan Season 2" href="/attack-on-titan-season-2-113">AoT S2</a>
    </h3>
</div>
<div id="top-viewed-day" class="anif-block-chart">
    <ul class="ulclear"><li class="item-top"><div class="film-detail">
        <h3 class="film-name"><a title="One Piece" href="/one-piece-100">One Piece</a></h3>
    </div></li></ul>
</div>
"""


def test_hianime_search(monkeypatch):
    monkeypatch.setattr(requests, "get", lambda *args, **kwargs: FakeResponse(text=HIANIME_SEARCH_HTML))
    result = anime_scrape.hianime_search("attack on titan")
    assert result == [
        {
            "title": "Attack on Titan",
            "link": "/attack-on-titan-112",
            "id": "112",
            "poster": "https://img.example/aot.jpg",  # data-src wins over src
            "description": "Humans fight titans.",
        },
        {
            "title": "Attack on Titan Season 2",
            "link": "/attack-on-titan-season-2-113",
            "id": "113",
            "poster": "https://img.example/aot2.jpg",  # falls back to src
            "description": "",
        },
        # the sidebar's "Top viewed" One Piece is not a search result
    ]


def test_hianime_search_caps_at_ten(monkeypatch):
    card = '<div class="flw-item"><h3 class="film-name"><a title="T{0}" href="/t-{0}">T</a></h3></div>'
    page = "".join(card.format(i) for i in range(15))
    monkeypatch.setattr(requests, "get", lambda *a, **k: FakeResponse(text=page))
    assert [a["id"] for a in anime_scrape.hianime_search("t")] == [str(i) for i in range(10)]


def test_hianime_search_encodes_query(monkeypatch):
    seen = {}

    def fake_get(url, **kwargs):
        seen["url"] = url
        return FakeResponse(text="")

    monkeypatch.setattr(requests, "get", fake_get)
    anime_scrape.hianime_search("Fate/stay night: UBW & more #2")
    assert seen["url"].endswith("/search?keyword=Fate%2Fstay+night%3A+UBW+%26+more+%232")


@pytest.mark.parametrize("exc, message", [
    (requests.exceptions.ConnectionError(), "Couldn't connect"),
    (requests.exceptions.ReadTimeout(), "took too long"),
])
def test_network_errors_become_scrape_errors(monkeypatch, exc, message):
    def boom(*args, **kwargs):
        raise exc

    monkeypatch.setattr(requests, "get", boom)
    with pytest.raises(anime_scrape.ScrapeError, match=message):
        anime_scrape.hianime_search("naruto")


def test_http_error_status_is_reported(monkeypatch):
    monkeypatch.setattr(requests, "get", lambda *a, **k: FakeResponse(text="blocked", status=403))
    with pytest.raises(anime_scrape.ScrapeError, match="403"):
        anime_scrape.hianime_search("naruto")


def test_non_json_response_is_reported(monkeypatch):
    # e.g. a Cloudflare HTML page instead of the JSON the endpoint normally returns
    monkeypatch.setattr(requests, "get", lambda *a, **k: FakeResponse(text="<html>checking your browser</html>"))
    with pytest.raises(anime_scrape.ScrapeError, match="unexpected response"):
        anime_scrape.hianime_episodes(240)


# --- deobfuscate_blob ---

def test_deobfuscate_blob_round_trip():
    payload = {"src": "https://cdn.example/master.m3u8", "subtitles": []}
    assert anime_scrape.deobfuscate_blob(encrypt_blob(payload)) == payload


# --- extract_video_data ---

def test_extract_video_data(monkeypatch):
    blob = encrypt_blob({
        "src": "https://cdn.example/master.m3u8",
        "subtitles": [
            {"src": "https://cdn.example/es.vtt", "default": False},
            {"src": "https://cdn.example/en.vtt", "default": True},
            {"label": "broken track without src"},
        ],
    })
    page = f'<html><script>window.__P="{blob}";</script></html>'
    seen = {}

    def fake_get(url, headers=None, **kwargs):
        seen["url"], seen["headers"] = url, headers
        return FakeResponse(text=page)

    monkeypatch.setattr(requests, "get", fake_get)
    info = {"type": "sub", "name": "ZokoAnime", "embed_url": "https://zokoanime.video/stream/mal/1/1/sub"}
    result = anime_scrape.extract_video_data(info)

    assert seen["url"] == "https://zokoanime.video/stream/mal/1/1/sub"
    assert seen["headers"]["Referer"] == "https://zokoanime.video/"
    assert result["m3u8_url"] == "https://cdn.example/master.m3u8"
    # default track first, tracks without src dropped
    assert result["subs"] == ["https://cdn.example/en.vtt", "https://cdn.example/es.vtt"]


def test_extract_video_data_without_blob_returns_input(monkeypatch):
    monkeypatch.setattr(requests, "get", lambda *args, **kwargs: FakeResponse(text="<html>nothing here</html>"))
    info = {"embed_url": "https://zokoanime.video/stream/mal/1/1/sub"}
    result = anime_scrape.extract_video_data(info)
    assert "m3u8_url" not in result
    assert result == {"embed_url": "https://zokoanime.video/stream/mal/1/1/sub"}


# --- server order and fallback ---

def b64(s: str) -> str:
    return base64.b64encode(s.encode()).decode()


SERVERS_HTML = f"""
<div class="server-item" data-type="sub" data-server-name="HD-1" data-hash="{b64('https://megaplay.example/1/sub')}"></div>
<div class="server-item" data-type="sub" data-server-name="ZokoStream" data-hash="{b64('https://zoko.example/1/sub?s=backup')}"></div>
<div class="server-item" data-type="sub" data-server-name="ZokoAnime" data-hash="{b64('https://zoko.example/1/sub')}"></div>
<div class="server-item" data-type="dub" data-server-name="ZokoAnime" data-hash="{b64('https://zoko.example/1/dub')}"></div>
"""


def test_hianime_servers_preferred_first(monkeypatch):
    monkeypatch.setattr(requests, "get", lambda *a, **k: FakeResponse({"html": SERVERS_HTML}))
    names = [s["name"] for s in anime_scrape.hianime_servers(1, "sub")]
    assert names == ["ZokoAnime", "ZokoStream", "HD-1"]


def fake_site(pages: dict):
    """requests.get stand-in: the servers endpoint, then one embed page per URL."""
    def get(url, **kwargs):
        if "episode/servers" in url:
            return FakeResponse({"html": SERVERS_HTML})
        page = pages[url]
        if isinstance(page, Exception):
            raise page
        return FakeResponse(text=page)
    return get


def player_page(src: str) -> str:
    return f'<script>window.__P="{encrypt_blob({"src": src})}";</script>'


def test_resolve_stream_falls_back_to_next_server(monkeypatch):
    monkeypatch.setattr(requests, "get", fake_site({
        "https://zoko.example/1/sub": "<html>episode not uploaded yet</html>",  # no blob
        "https://zoko.example/1/sub?s=backup": player_page("https://cdn.example/backup.m3u8"),
    }))
    info = anime_scrape.resolve_stream(1, "sub")
    assert info["name"] == "ZokoStream"
    assert info["m3u8_url"] == "https://cdn.example/backup.m3u8"


def test_resolve_stream_skips_server_with_network_error(monkeypatch):
    monkeypatch.setattr(requests, "get", fake_site({
        "https://zoko.example/1/sub": requests.exceptions.ConnectionError(),
        "https://zoko.example/1/sub?s=backup": player_page("https://cdn.example/backup.m3u8"),
    }))
    assert anime_scrape.resolve_stream(1, "sub")["name"] == "ZokoStream"


def test_resolve_stream_all_servers_fail(monkeypatch):
    monkeypatch.setattr(requests, "get", fake_site({
        "https://zoko.example/1/sub": "<html></html>",
        "https://zoko.example/1/sub?s=backup": requests.exceptions.ReadTimeout(),
        "https://megaplay.example/1/sub": "<html>different player</html>",
    }))
    with pytest.raises(anime_scrape.ScrapeError, match="None of the servers.*took too long"):
        anime_scrape.resolve_stream(1, "sub")


def test_resolve_stream_no_servers_for_type(monkeypatch):
    monkeypatch.setattr(requests, "get", lambda *a, **k: FakeResponse({"html": ""}))
    with pytest.raises(anime_scrape.ScrapeError, match="No dub version"):
        anime_scrape.resolve_stream(1, "dub")
