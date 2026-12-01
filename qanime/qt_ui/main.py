import shutil
import subprocess
import sys
from pathlib import Path
from urllib.parse import urlparse

from PySide6.QtCore import QEasingCurve, QPropertyAnimation, QSize, Qt
from PySide6.QtGui import QColor, QIcon, QPixmap
from PySide6.QtWidgets import (
    QApplication,
    QButtonGroup,
    QGraphicsOpacityEffect,
    QHBoxLayout,
    QLabel,
    QListWidget,
    QListWidgetItem,
    QMainWindow,
    QMessageBox,
    QPushButton,
    QStackedWidget,
    QVBoxLayout,
    QWidget,
)

from qanime import anilist, anime_scrape
from qanime.qt_ui.landing import LandingPage
from qanime.qt_ui.workers import run_async

THUMB = QSize(140, 200)

MPV_INSTALL = {
    "darwin": "brew install mpv",
    "win32": "winget install mpv",
}.get(sys.platform, "sudo apt install mpv  (or your distro's package manager)")


def _placeholder() -> QPixmap:
    pm = QPixmap(THUMB)
    pm.fill(QColor("#1a1b1d"))
    return pm


class MainWindow(QMainWindow):
    def __init__(self):
        super().__init__()
        self.setWindowTitle("QAnime")
        self.resize(1100, 720)
        self.results = []
        self.episodes = []
        self.poster_cache = {}
        self._jobs = []  # keep worker references alive
        self._latest = {}  # tag -> number of the newest job with that tag (see _run)
        self._current_anime = None

        self.stack = QStackedWidget()
        self.setCentralWidget(self.stack)

        self.landing = LandingPage()
        self.landing.searchRequested.connect(self.do_search)
        self.landing.trendingRequested.connect(self._load_discover)
        self.stack.addWidget(self.landing)

        # Page 1: results grid
        results_page = QWidget(objectName="root")
        outer = QVBoxLayout(results_page)
        outer.setContentsMargins(16, 16, 16, 8)
        outer.setSpacing(12)
        self.stack.addWidget(results_page)

        back_home = QPushButton("Back", objectName="backBtn")
        back_home.setCursor(Qt.CursorShape.PointingHandCursor)
        back_home.clicked.connect(lambda: self._goto(0))
        hdr = QHBoxLayout()
        hdr.addWidget(back_home)
        hdr.addStretch(1)
        outer.addLayout(hdr)

        self.anime_list = QListWidget()
        self.anime_list.setViewMode(QListWidget.ViewMode.IconMode)
        self.anime_list.setIconSize(THUMB)
        self.anime_list.setResizeMode(QListWidget.ResizeMode.Adjust)
        self.anime_list.setMovement(QListWidget.Movement.Static)
        self.anime_list.setWordWrap(True)
        self.anime_list.setGridSize(QSize(THUMB.width() + 24, THUMB.height() + 56))
        self.anime_list.itemClicked.connect(self.load_episodes)
        outer.addWidget(self.anime_list, 1)

        # Page 2: anime details + episodes
        detail_page = QWidget(objectName="root")
        rl = QVBoxLayout(detail_page)
        rl.setContentsMargins(16, 16, 16, 8)
        rl.setSpacing(12)
        self.stack.addWidget(detail_page)

        back_results = QPushButton("Back to results", objectName="backBtn")
        back_results.setCursor(Qt.CursorShape.PointingHandCursor)
        back_results.clicked.connect(lambda: self._goto(1))
        hdr2 = QHBoxLayout()
        hdr2.addWidget(back_results)
        hdr2.addStretch(1)
        rl.addLayout(hdr2)

        top = QHBoxLayout()
        self.poster = QLabel(objectName="poster")
        self.poster.setFixedSize(THUMB)
        self.poster.setScaledContents(True)
        top.addWidget(self.poster, 0, Qt.AlignmentFlag.AlignTop)
        info = QVBoxLayout()
        self.title_lbl = QLabel("", objectName="heading")
        self.title_lbl.setWordWrap(True)
        self.meta_lbl = QLabel("", objectName="meta")
        self.meta_lbl.setWordWrap(True)
        self.meta_lbl.setAlignment(Qt.AlignmentFlag.AlignTop)
        info.addWidget(self.title_lbl)
        info.addWidget(self.meta_lbl, 1)
        top.addLayout(info, 1)
        rl.addLayout(top)

        self.episode_list = QListWidget()
        self.episode_list.itemDoubleClicked.connect(self.play)
        rl.addWidget(self.episode_list, 1)
        controls = QHBoxLayout()
        controls.setSpacing(0)
        self.audio_group = QButtonGroup(self)
        for i, (label, kind) in enumerate((("Sub", "sub"), ("Dub", "dub"))):
            btn = QPushButton(label, objectName="segLeft" if i == 0 else "segRight")
            btn.setCheckable(True)
            btn.setChecked(kind == "sub")
            btn.setCursor(Qt.CursorShape.PointingHandCursor)
            btn.setProperty("kind", kind)
            self.audio_group.addButton(btn)
            controls.addWidget(btn)
        controls.addSpacing(12)
        self.play_btn = QPushButton("Play episode")
        self.play_btn.clicked.connect(self.play_selected)
        controls.addWidget(self.play_btn, 1)
        rl.addLayout(controls)

        self.statusBar().showMessage("Ready")

    # --- start page: trending (loaded only when the user opens it) ---
    def _load_discover(self):
        def done(data):
            if any(data.values()):
                self.landing.set_sections(data, self._load_poster)
            else:
                failed()

        def failed(*_):
            self.landing.trending_failed()
            self.statusBar().showMessage("Couldn't load trending anime. Try again in a moment.", 6000)

        job = run_async(anilist.discover, on_done=done, on_error=failed)
        self._jobs.append(job)
        job.signals.finished.connect(lambda *_: self._jobs.remove(job) if job in self._jobs else None)
        job.signals.error.connect(lambda *_: self._jobs.remove(job) if job in self._jobs else None)

    # --- helpers ---
    def _run(self, fn, *args, on_done, busy=None, tag=None):
        """Run fn in the background. Jobs with a tag are "latest wins": when a newer job
        with the same tag has started, an older job's result or error is ignored."""
        if busy:
            self.statusBar().showMessage(busy)
        token = self._latest[tag] = self._latest.get(tag, 0) + 1

        def is_current():
            return tag is None or self._latest.get(tag) == token

        def done(result):
            if is_current():
                on_done(result)

        def error(msg):
            if is_current():
                self._error(msg)

        job = run_async(fn, *args, on_done=done, on_error=error)
        self._jobs.append(job)
        job.signals.finished.connect(lambda *_: self._jobs.remove(job) if job in self._jobs else None)
        job.signals.error.connect(lambda *_: self._jobs.remove(job) if job in self._jobs else None)

    # --- search ---
    def do_search(self, query):
        query = query.strip()
        if not query:
            return
        self.landing.set_busy(True)
        self._run(anime_scrape.hianime_search, query, tag="search",
                  on_done=self._search_done, busy=f"Searching “{query}”…")

    def _goto(self, index):
        if self.stack.currentIndex() == index:
            return
        # Finish any page fade still running; two at once fight over the same widget.
        for anim in getattr(self, "_fade", ()):
            anim.stop()
        self.stack.setGraphicsEffect(None)
        eff = QGraphicsOpacityEffect(self.stack)
        self.stack.setGraphicsEffect(eff)
        out = QPropertyAnimation(eff, b"opacity", self)
        out.setDuration(180)
        out.setStartValue(1.0)
        out.setEndValue(0.0)
        inn = QPropertyAnimation(eff, b"opacity", self)
        inn.setDuration(320)
        inn.setStartValue(0.0)
        inn.setEndValue(1.0)
        inn.setEasingCurve(QEasingCurve.Type.OutCubic)

        def swap():
            self.stack.setCurrentIndex(index)
            inn.start()

        out.finished.connect(swap)
        inn.finished.connect(lambda: self.stack.setGraphicsEffect(None))
        self._fade = (out, inn)
        out.start()

    def _search_done(self, results):
        self.landing.set_busy(False)
        self.results = results
        self.anime_list.clear()
        self.episode_list.clear()
        if results:
            self._goto(1)
        for a in results:
            item = QListWidgetItem(QIcon(_placeholder()), a["title"])
            item.setSizeHint(self.anime_list.gridSize())
            item.setTextAlignment(Qt.AlignmentFlag.AlignHCenter | Qt.AlignmentFlag.AlignTop)
            item.setToolTip(a["title"])
            self.anime_list.addItem(item)
            url = a.get("poster")
            if url:
                self._load_poster(url, lambda pm, it=item: it.setIcon(QIcon(pm)))
        self.statusBar().showMessage(
            f"{len(results)} result(s)" if results else "No results", 5000)

    def _load_poster(self, url, apply):
        if url in self.poster_cache:
            apply(self.poster_cache[url])
            return

        def done(data):
            pm = QPixmap()
            if pm.loadFromData(data):
                self.poster_cache[url] = pm
                apply(pm)

        job = run_async(anime_scrape.hianime_poster, url, on_done=done)
        self._jobs.append(job)
        job.signals.finished.connect(lambda *_: self._jobs.remove(job) if job in self._jobs else None)

    # --- episodes ---
    def load_episodes(self, item):
        a = self.results[self.anime_list.row(item)]
        self._current_anime = a
        self.title_lbl.setText(a["title"])
        self.meta_lbl.setText(a.get("description", ""))
        self.poster.clear()
        if a.get("poster"):
            # Only apply if the user hasn't moved on to another anime meanwhile.
            self._load_poster(a["poster"], lambda pm, a=a: self.poster.setPixmap(pm)
                              if self._current_anime is a else None)
        self.episodes = []
        self.episode_list.clear()
        self._goto(2)
        self._run(anime_scrape.hianime_episodes, a["id"], tag="episodes",
                  on_done=self._episodes_done, busy="Loading episodes…")

    def _episodes_done(self, episodes):
        self.episodes = episodes
        self.episode_list.clear()
        for ep in episodes:
            self.episode_list.addItem(f"{ep['number']}   {ep['title']}")
        self.statusBar().showMessage(f"{len(episodes)} episode(s)", 5000)

    # --- playback ---
    def play_selected(self):
        item = self.episode_list.currentItem()
        if item:
            self.play(item)
        else:
            self.statusBar().showMessage("Select an episode first", 4000)

    def play(self, item):
        ep = self.episodes[self.episode_list.row(item)]
        self.play_btn.setEnabled(False)
        kind = self.audio_group.checkedButton().property("kind")
        self._run(anime_scrape.resolve_stream, ep["id"], kind, tag="play",
                  on_done=self._play_ready,
                  busy=f"Finding a {kind} stream for episode {ep['number']}…")

    def _play_ready(self, info):
        self.play_btn.setEnabled(True)
        p = urlparse(info["embed_url"])
        try:
            args = ["mpv", f"--http-header-fields=Referer: {p.scheme}://{p.netloc}/"]
            args += [f"--sub-file={s}" for s in info.get("subs", [])]
            if info.get("type") == "dub":
                args.append("--sid=no")  # subs loaded but hidden; toggle with 'j'
            args.append(info["m3u8_url"])
            subprocess.Popen(args)
            self.statusBar().showMessage(f"Playing in mpv ({info['name']})", 5000)
        except FileNotFoundError:
            self.statusBar().showMessage("mpv not found on PATH", 8000)

    def _error(self, msg):
        self.statusBar().showMessage(msg, 10000)
        self.landing.set_busy(False)
        self.play_btn.setEnabled(True)


def main():
    app = QApplication(sys.argv)
    qss = Path(__file__).with_name("style.qss")
    if qss.exists():
        app.setStyleSheet(qss.read_text(encoding="utf-8"))
    window = MainWindow()
    window.show()
    if shutil.which("mpv") is None:
        QMessageBox.warning(
            window,
            "mpv not found",
            "QAnime plays episodes in mpv, but it isn't installed or isn't on your PATH.\n\n"
            f"Install it with:\n    {MPV_INSTALL}\n\n"
            "You can still search and browse; playback will work once mpv is installed.",
        )
    sys.exit(app.exec())
