import requests

from qanime import anilist


class FakeResponse:
    def __init__(self, data):
        self.data = data

    def raise_for_status(self):
        pass

    def json(self):
        return self.data


def media(english, romaji, poster="https://img.example/x.jpg", score=80):
    return {"title": {"english": english, "romaji": romaji},
            "coverImage": {"large": poster}, "averageScore": score}


def test_discover(monkeypatch):
    sent = {}

    def fake_post(url, json=None, **kwargs):
        sent["url"], sent["variables"] = url, json["variables"]
        return FakeResponse({"data": {
            "trending": {"media": [
                media("Frieren: Beyond Journey's End", "Sousou no Frieren"),
                media(None, "Kusuriya no Hitorigoto", score=None),  # no English title
                media(None, None),                                  # no title at all: dropped
            ]},
            "popular": {"media": [media("Attack on Titan", "Shingeki no Kyojin", poster=None)]},
        }})

    monkeypatch.setattr(requests, "post", fake_post)
    result = anilist.discover(per_section=5)

    assert sent == {"url": anilist.API, "variables": {"n": 5}}
    assert result == {
        "trending": [
            {"title": "Frieren: Beyond Journey's End", "poster": "https://img.example/x.jpg", "score": 80},
            {"title": "Kusuriya no Hitorigoto", "poster": "https://img.example/x.jpg", "score": None},
        ],
        "popular": [{"title": "Attack on Titan", "poster": None, "score": 80}],
    }


def test_discover_handles_missing_data(monkeypatch):
    monkeypatch.setattr(requests, "post", lambda *a, **k: FakeResponse({"errors": [{"message": "rate limited"}]}))
    assert anilist.discover() == {"trending": [], "popular": []}
