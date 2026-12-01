<h1 align="center">qanime</h1>

<p align="center">
  Search for an anime, pick an episode, and watch it in <b>mpv</b>.<br>
  A small desktop app built with Python and Qt, with no browser and no ads.
</p>

<p align="center">
  <img alt="Python 3.9+" src="https://img.shields.io/badge/python-3.9%2B-3776ab?style=flat-square">
  <img alt="PySide6" src="https://img.shields.io/badge/UI-PySide6-41cd52?style=flat-square">
  <img alt="mpv" src="https://img.shields.io/badge/player-mpv-8e44ad?style=flat-square">
</p>

<p align="center">
  <img src="docs/screenshots/landing.png" alt="QAnime landing page" width="760">
</p>

> This is a hobby project and hosts no video. Please read the [legal note](#legal--disclaimer) before using or sharing it.

---

## Screenshots

| Results | Episodes |
|---|---|
| ![Search results](docs/screenshots/results.png) | ![Episode list](docs/screenshots/episodes.png) |

## Features

- Clean start page with just a search box; click **Show trending** to open a **Trending now** row (from [AniList](https://anilist.co)): hover a poster to see its title and score and to blend its artwork into the background, click it to search for it
- Search by title and browse results as a poster grid
- See the cover and synopsis, then the full episode list
- Double-click an episode to play it in `mpv`, with a **Sub / Dub** toggle
- If the main video server doesn't have an episode, the backup server is tried automatically
- Clear messages when something goes wrong (site down, timeout, no dub available, …) instead of empty results
- Dark UI; network calls run in background threads, so the window never freezes

Inspired by [ani-cli](https://github.com/pystardust/ani-cli).

---

## Quick start

You need [mpv](https://mpv.io/) for playback: `brew install mpv` (macOS), `winget install mpv` (Windows) or `sudo apt install mpv` (Linux). QAnime tells you on startup if it can't find it.

Then install QAnime with one command, using [uv](https://docs.astral.sh/uv/) (recommended) or [pipx](https://pipx.pypa.io/):

```bash
uv tool install git+https://github.com/Seaniok/QAnime
# or: pipx install git+https://github.com/Seaniok/QAnime
```

and run it:

```bash
qanime
```

uv handles Python and the virtual environment for you. To update later, run `uv tool upgrade qanime`.

Just want to try it without installing? `uvx --from git+https://github.com/Seaniok/QAnime qanime`

### Developing

```bash
git clone https://github.com/Seaniok/QAnime.git
cd QAnime
python -m venv .venv && source .venv/bin/activate   # Windows: .venv\Scripts\Activate.ps1
pip install -e ".[dev]"
qanime            # or: python -m qanime
pytest
```

With uv you can skip the venv: `uv run qanime` and `uv run --extra dev pytest`. To make the global `qanime` command run your working copy (edits show up on the next start), run `uv tool install --force --editable .` in the project folder.

### Using it

1. Type an anime title on the start page and press **Enter**, or click **Show trending** and pick a poster.
2. Click an anime in the results.
3. Choose **Sub** or **Dub**, then **double-click** an episode (or select one and press **Play episode**).
4. mpv opens and plays the stream. If something goes wrong, the status bar at the bottom says what happened.

---

## How it works

```
┌──────────┐  search   ┌────────────────┐  HTML/JSON   ┌───────────────┐
│  Qt UI   │ ────────► │ anime_scrape.py│ ───────────► │ streaming site│
│(PySide6) │ ◄──────── │(requests + bs4)│ ◄─────────── │(see config.py)│
└────┬─────┘  results  └────────────────┘              └───────────────┘
     │ m3u8 URL + Referer
     ▼
   ┌─────┐
   │ mpv │
   └─────┘
```

0. **Start page**: when you click **Show trending**, `anilist.py` fetches the trending list from AniList's public GraphQL API (no key needed); until then the app doesn't contact AniList. It is only used for discovery: clicking a poster runs a normal search on the streaming site.
1. **Search**: `hianime_search()` requests the site's search page (the query is URL-encoded, so titles like `Fate/Zero` or `Re:Zero` work) and parses the results with BeautifulSoup into title, link and numeric ID (at most 10 results).
2. **Episodes**: `hianime_episodes()` calls the episode-list endpoint for that ID. The JSON holds an HTML fragment, parsed into `{id, number, title}`.
3. **Servers**: `hianime_servers()` lists the video servers for the episode with the chosen type (`sub` or `dub`), base64-decodes each `data-hash` into an embed-page URL, and orders them best first (`ZokoAnime`, then its backup `ZokoStream`, then any others).
4. **Stream extraction**: `extract_video_data()` loads an embed page with a matching `Referer`, base64-decodes the obfuscated `window.__P` blob and XOR-decrypts it with a fixed key. The result contains the direct `.m3u8` (HLS) URL and subtitle tracks. `resolve_stream()` tries each server in order until one gives a playable link.
5. **Playback**: the UI starts `mpv` with the m3u8 URL and a `--http-header-fields=Referer: ...` argument, because the video host rejects requests without it.

Network problems are raised as `ScrapeError` with a message meant for the user, which the window shows in its status bar. Slow steps (search, posters, episodes, resolving the stream) run through `workers.py` on a background thread pool. If you click something new before an older request finishes, the older reply is ignored.

### Project layout

```
QAnime/
├── qanime/
│   ├── __main__.py        # entry point: python -m qanime
│   ├── anime_scrape.py    # all scraping and decoding logic, server fallback
│   ├── anilist.py         # trending list for the start page
│   ├── config.py          # base URL, endpoints, User-Agent
│   ├── resources/         # fallback background image
│   └── qt_ui/
│       ├── main.py        # main window: results, episodes, mpv launch
│       ├── landing.py     # start page: search box, trending row, backdrop
│       ├── workers.py     # background threads for network calls
│       └── style.qss      # theme
├── tests/                 # pytest tests (no network needed)
├── docs/screenshots/      # images used in this README
└── pyproject.toml         # dependencies and the `qanime` command
```

### Configuration

Endpoints and the User-Agent live in `qanime/config.py`:

```python
BASE_API     = "https://hianime.at"
SEARCH_API   = f"{BASE_API}/search?keyword=%s"
EPISODES_API = f"{BASE_API}/api/theme/episode/list/%s"
SERVERS_API  = f"{BASE_API}/api/theme/episode/servers?episodeId=%s"
```

Scrapers depend on a site's exact markup and API. **If the site changes its domain, HTML or encryption, QAnime breaks** until the selectors, endpoints or decoding key are updated. A changed domain only needs `BASE_API` edited.

---

## Troubleshooting

| Problem | Likely cause / fix |
|---|---|
| "mpv not found" on startup or in the status bar | mpv isn't installed or isn't on `PATH`; install it and restart QAnime |
| `ModuleNotFoundError` | Reinstall with `uv tool install --force git+https://github.com/Seaniok/QAnime`, or `pip install -e .` in your dev venv |
| "Couldn't connect to the site" / "took too long to respond" | Your connection, or the site is down or blocked in your region. If it lasts, the domain may have changed: update `BASE_API` in `config.py` |
| "The site returned an error (403)" or "unexpected response" | The site is blocking requests or has changed its API |
| "No dub version is available for this episode" | Switch to **Sub**; not every episode has a dub |
| "None of the servers … gave a playable stream" | The embed/encryption format changed, or the episode isn't uploaded yet |
| "Couldn't load trending anime" after clicking **Show trending** | AniList is slow or unreachable; click it again later. The rest of the app still works |
| Video opens but won't play | The Referer or stream host changed; check the embed URL logic |

---

## Credits and inspiration

- **[ani-cli](https://github.com/pystardust/ani-cli)** by pystardust and contributors. QAnime was heavily inspired by its approach (scrape, extract the stream link, hand it to a player). Go star it.

---

## Legal / Disclaimer

**QAnime is a hobby / educational project. It is not affiliated with, endorsed by, or connected to any anime studio, licensor, distributor, or streaming website.**

- **QAnime hosts, stores, and distributes no video content.** It is a client that sends requests to a third-party website and passes a link it finds to a media player. It does not bundle or redistribute any anime.
- **The third-party site it scrapes may host or link to copyrighted material without permission from the rights holders.** QAnime does not control that site and makes no claim about the legality of its content.
- **Watching or downloading copyrighted material without authorization may be illegal in your country.** You are solely responsible for how you use this software and for complying with the copyright laws, terms of service, and regulations that apply to you.
- **Scraping may violate a website's Terms of Service.** Use it at your own risk and don't hammer the site with automated requests.
- The authors and contributors provide this software **"as is", without warranty of any kind**, and accept no liability for any damages, legal claims, or consequences arising from its use.
- Rights holders who believe this project infringes their rights can open an issue or contact the repository owner.

**If you like an anime, support the creators.** Please use legal sources where you can, such as Crunchyroll, HIDIVE, Netflix, Amazon Prime Video, Disney+, or the official YouTube channels of the studios and distributors.

---

## License

Released under the GNU General Public License v3.0. See [LICENSE](LICENSE).
