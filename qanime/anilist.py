"""Trending / popular anime from AniList's public GraphQL API (no key needed).

AniList is only used for discovery on the start page. Clicking a title runs a
normal search on the streaming site, so this module never touches streams.
"""

import requests

API = "https://graphql.anilist.co"

_FIELDS = "title { romaji english } coverImage { large } averageScore"
QUERY = f"""
query ($n: Int) {{
  trending: Page(perPage: $n) {{
    media(type: ANIME, sort: TRENDING_DESC, isAdult: false) {{ {_FIELDS} }}
  }}
  popular: Page(perPage: $n) {{
    media(type: ANIME, sort: POPULARITY_DESC, isAdult: false) {{ {_FIELDS} }}
  }}
}}
"""


def _to_card(media: dict) -> dict:
    title = media.get("title") or {}
    # English titles match the streaming site's search better; romaji as fallback.
    name = title.get("english") or title.get("romaji") or ""
    return {
        "title": name,
        "poster": (media.get("coverImage") or {}).get("large"),
        "score": media.get("averageScore"),
    }


def discover(per_section: int = 15) -> dict:
    """Return {"trending": [...], "popular": [...]}; each item has title, poster, score."""
    r = requests.post(API, json={"query": QUERY, "variables": {"n": per_section}}, timeout=10)
    r.raise_for_status()
    data = r.json().get("data") or {}
    return {
        key: [c for c in map(_to_card, (data.get(key) or {}).get("media") or []) if c["title"]]
        for key in ("trending", "popular")
    }
