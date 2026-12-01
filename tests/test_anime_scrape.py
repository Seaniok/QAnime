import base64
import json
from itertools import cycle

import requests

from qanime import anime_scrape


class FakeResponse:
    """Udaje obiekt odpowiedzi z requests."""
    def __init__(self, data=None, text=""):
        self.data = data
        self.text = text

    def json(self):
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
<h3 class="film-name"><a title="No Card" href="/no-card-999">No Card</a></h3>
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
        {
            "title": "No Card",
            "link": "/no-card-999",
            "id": "999",
            "poster": None,
            "description": "",
        },
    ]


def test_hianime_search_connection_error_returns_empty(monkeypatch):
    def boom(*args, **kwargs):
        raise requests.exceptions.ConnectionError()

    monkeypatch.setattr(requests, "get", boom)
    assert anime_scrape.hianime_search("naruto") == []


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
