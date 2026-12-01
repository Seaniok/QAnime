from __future__ import annotations

import base64
import json
import re
from itertools import cycle
from urllib.parse import quote_plus, urlparse

import requests
from bs4 import BeautifulSoup

from qanime import config as c

# Servers whose embed page uses the window.__P format we can decode, best first.
# Others are still tried last, in case they switch to the same format.
PREFERRED_SERVERS = ("ZokoAnime", "ZokoStream")


class ScrapeError(Exception):
    """A network or site problem, with a message that can be shown to the user."""


def _get(url: str, headers: dict | None = None) -> requests.Response:
    """GET with our User-Agent; turns every requests failure into a readable ScrapeError."""
    try:
        r = requests.get(url, headers={"User-Agent": c.AGENT, **(headers or {})}, timeout=10)
        r.raise_for_status()
        return r
    except requests.exceptions.Timeout:
        raise ScrapeError("The site took too long to respond. Try again in a moment.") from None
    except requests.exceptions.ConnectionError:
        raise ScrapeError("Couldn't connect to the site. Check your internet connection, "
                          "or the site may be down.") from None
    except requests.exceptions.HTTPError as e:
        raise ScrapeError(f"The site returned an error ({e.response.status_code}).") from None
    except requests.exceptions.RequestException as e:
        raise ScrapeError(f"Network error: {e}") from None


def _json_html(url: str) -> BeautifulSoup:
    """Fetch one of the site's JSON endpoints and parse the HTML fragment inside it."""
    try:
        data = _get(url).json()
    except ValueError:
        raise ScrapeError("The site sent an unexpected response. It may have changed.") from None
    return BeautifulSoup(data.get("html", ""), "html.parser")


def hianime_search(anime: str) -> list:
    """Search the site and return up to 10 results: title, link, id, poster, description."""
    r = _get(c.SEARCH_API % quote_plus(anime))
    content = BeautifulSoup(r.text, "html.parser")
    anime_list = []
    # Only real result cards (.flw-item). The page's sidebar ("Top viewed" charts) uses the
    # same h3.film-name markup, so searching for h3 alone mixed in unrelated popular titles.
    for card in content.select(".flw-item"):
        heading = card.find("h3", class_="film-name")
        link = heading.find("a") if heading else None
        if not link or not link.get("href"):
            continue
        anime_title = link.get("title") or link.get_text(strip=True)
        anime_link = link["href"]
        anime_id = anime_link.split("-")[-1]
        img = card.find("img")
        desc = card.find(class_="description")
        anime_list.append({
            "title": anime_title,
            "link": anime_link,
            "id": anime_id,
            "poster": (img.get("data-src") or img.get("src")) if img else None,
            "description": desc.get_text(strip=True) if desc else "",
        })
        if len(anime_list) == 10:
            break
    return anime_list


def hianime_poster(url: str) -> bytes:
    """Download poster image bytes."""
    return _get(url).content


def hianime_episodes(anime_id: int) -> list:
    """Return the episode list of an anime: id, number, title."""
    content = _json_html(c.EPISODES_API % anime_id)
    return [
        {"id": ep.get("data-id"), "number": ep.get("data-number"), "title": ep.get("title")}
        for ep in content.find_all("a", class_="ep-item")
    ]


def hianime_servers(episode_id: int, desired_type: str) -> list:
    """All servers for an episode with the wanted type (sub/dub), preferred ones first.

    Each item is {type, name, embed_url}; the embed URL comes from the base64 data-hash.
    """
    content = _json_html(c.SERVERS_API % episode_id)
    servers = []
    for server in content.find_all(class_="server-item"):
        if server.get("data-type") != desired_type or not server.get("data-hash"):
            continue
        servers.append({
            "type": desired_type,
            "name": server.get("data-server-name"),
            "embed_url": base64.b64decode(server.get("data-hash")).decode("utf-8"),
        })

    def rank(s):
        name = s["name"]
        return PREFERRED_SERVERS.index(name) if name in PREFERRED_SERVERS else len(PREFERRED_SERVERS)

    return sorted(servers, key=rank)  # stable: unknown servers keep the site's order


def hianime_download_m3u8(episode_id: int, desired_type: str) -> dict:
    """The best server for an episode, or {} if there is none."""
    servers = hianime_servers(episode_id, desired_type)
    return servers[0] if servers else {}


def deobfuscate_blob(encrypted_blob: str) -> dict:
    """Base64-decode and XOR-decrypt the embed page's window.__P blob into JSON."""
    decoded_bytes = base64.b64decode(encrypted_blob)
    key = b"otaku-embed-v1"
    decrypted = bytes(byte ^ k for byte, k in zip(decoded_bytes, cycle(key)))
    return json.loads(decrypted.decode("utf-8"))


def extract_video_data(server_info: dict) -> dict:
    """Add m3u8_url and subs to server_info by decoding its embed page.

    Returns server_info unchanged if the page has no blob we can decode.
    Raises ScrapeError if the embed page can't be loaded.
    """
    embed_url = server_info.get("embed_url")
    parsed_url = urlparse(embed_url)
    referer = f"{parsed_url.scheme}://{parsed_url.netloc}/"
    html_text = _get(embed_url, headers={"Referer": referer}).text

    blob_match = re.search(r'window\.__P="([^"]+)"', html_text)
    if not blob_match:
        return server_info

    try:
        decrypted_json = deobfuscate_blob(blob_match.group(1))
    except ValueError:  # bad base64, bad UTF-8 or bad JSON: format changed
        return server_info
    if not isinstance(decrypted_json, dict):
        return server_info
    server_info["m3u8_url"] = decrypted_json.get("src")
    # default track first so mpv selects it
    subs = sorted(decrypted_json.get("subtitles") or [], key=lambda t: not t.get("default"))
    server_info["subs"] = [t["src"] for t in subs if t.get("src")]
    return server_info


def resolve_stream(episode_id: int, desired_type: str) -> dict:
    """Try each server until one gives a playable m3u8.

    Returns the server info with m3u8_url and subs; raises ScrapeError if none work.
    """
    servers = hianime_servers(episode_id, desired_type)
    if not servers:
        raise ScrapeError(f"No {desired_type} version is available for this episode.")
    last_error = None
    for server in servers:
        try:
            info = extract_video_data(dict(server))
        except ScrapeError as e:
            last_error = e
            continue
        if info.get("m3u8_url"):
            return info
    names = ", ".join(s["name"] for s in servers)
    detail = f" Last error: {last_error}" if last_error else ""
    raise ScrapeError(f"None of the servers ({names}) gave a playable stream.{detail}")
