import html
from pathlib import Path

from PySide6.QtCore import (
    QEasingCurve,
    QParallelAnimationGroup,
    QPropertyAnimation,
    QSize,
    Qt,
    QTimer,
    QVariantAnimation,
    Signal,
)
from PySide6.QtGui import QColor, QIcon, QLinearGradient, QPainter, QPixmap
from PySide6.QtWidgets import (
    QAbstractItemView,
    QGraphicsOpacityEffect,
    QLabel,
    QLineEdit,
    QListWidget,
    QListWidgetItem,
    QPushButton,
    QSizePolicy,
    QVBoxLayout,
    QWidget,
)

BG = Path(__file__).resolve().parents[1] / "resources" / "hole_bleach.jpg"
ACCENT = QColor("#6c5ce7")
SHELF_THUMB = QSize(88, 125)
# Rows shown on the start page; add ("popular", "All-time popular") for a second row.
SECTIONS = (("trending", "Trending now"),)
BACKDROP_ROLE = Qt.ItemDataRole.UserRole + 1
CAPTION_ROLE = Qt.ItemDataRole.UserRole + 2


def _caption(card: dict) -> str:
    """'Title · 80%' as rich text, with the score muted."""
    score = card.get("score")
    extra = f'<span style="color:#8c8e92">&nbsp;&nbsp;·&nbsp;&nbsp;{score}%</span>' if score else ""
    return html.escape(card["title"]) + extra


def _dimmed(pm: QPixmap, alpha: int = 120) -> QPixmap:
    """Darken a sharp image (the start image) so its lines don't fight the text.
    Blurred banners don't need this; the shared overlay in paintEvent is enough for them."""
    out = QPixmap(pm)
    p = QPainter(out)
    p.fillRect(out.rect(), QColor(19, 20, 21, alpha))
    p.end()
    return out


def _blur(pm: QPixmap) -> QPixmap:
    """Cheap, strong blur: shrink to a few dozen pixels, then smoothly scale back up."""
    smooth = Qt.TransformationMode.SmoothTransformation
    return pm.scaledToWidth(48, smooth).scaledToWidth(160, smooth).scaledToWidth(640, smooth)


def _cover(pm: QPixmap) -> QPixmap:
    """Scale and center-crop a poster to exactly SHELF_THUMB, so the row stays even."""
    scaled = pm.scaled(SHELF_THUMB, Qt.AspectRatioMode.KeepAspectRatioByExpanding,
                       Qt.TransformationMode.SmoothTransformation)
    x = (scaled.width() - SHELF_THUMB.width()) // 2
    y = (scaled.height() - SHELF_THUMB.height()) // 2
    return scaled.copy(x, y, SHELF_THUMB.width(), SHELF_THUMB.height())


class Shelf(QListWidget):
    """One horizontal, scrollable row of posters."""

    mouseLeft = Signal()

    def __init__(self, parent=None):
        super().__init__(parent, objectName="shelf")
        self.setViewMode(QListWidget.ViewMode.IconMode)
        self.setFlow(QListWidget.Flow.LeftToRight)
        self.setWrapping(False)
        self.setMovement(QListWidget.Movement.Static)
        self.setIconSize(SHELF_THUMB)
        self.setGridSize(QSize(SHELF_THUMB.width() + 14, SHELF_THUMB.height() + 14))
        self.setHorizontalScrollMode(QAbstractItemView.ScrollMode.ScrollPerPixel)
        self.setVerticalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.setFixedHeight(self.gridSize().height() + 4)
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self.setMouseTracking(True)  # needed for itemEntered (hover)

    def wheelEvent(self, ev):
        # Let a normal (vertical) mouse wheel scroll the row sideways.
        d = ev.angleDelta()
        bar = self.horizontalScrollBar()
        bar.setValue(bar.value() - (d.y() if abs(d.y()) > abs(d.x()) else d.x()))
        ev.accept()

    def leaveEvent(self, ev):
        super().leaveEvent(ev)
        self.mouseLeft.emit()


class LandingPage(QWidget):
    searchRequested = Signal(str)
    trendingRequested = Signal()  # first time the Trending row is opened: please load it

    def __init__(self, parent=None):
        super().__init__(parent)
        self._played = False
        self._requested = False  # trendingRequested already sent (and not failed)
        self._have_data = False  # set_sections received at least one poster

        # Backdrop: the bundled start image; hovering a poster cross-fades to that
        # anime's blurred AniList banner, leaving the row fades back to the start image.
        self._home = _dimmed(QPixmap(str(BG))) if BG.exists() else QPixmap()
        self._bd = self._home
        self._bd_prev = QPixmap()
        self._fit = self._fit_prev = QPixmap()
        self._t = 1.0  # cross-fade progress, 0 = previous image, 1 = current
        self._fade = QVariantAnimation(self, startValue=0.0, endValue=1.0, duration=600,
                                       easingCurve=QEasingCurve.Type.OutCubic)
        self._fade.valueChanged.connect(self._on_fade)
        self._blurred = {}  # url -> blurred pixmap
        self._want = None   # backdrop url that should be shown
        self._load = None   # loader passed in by set_sections
        self._hover_timer = QTimer(self, singleShot=True, interval=150)
        self._hover_timer.timeout.connect(self._show_wanted)

        outer = QVBoxLayout(self)
        outer.setContentsMargins(24, 24, 24, 24)
        outer.addStretch(5)

        self.content = QWidget(objectName="heroContent")
        self.content.setFixedWidth(520)
        self.content.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground)
        col = QVBoxLayout(self.content)
        col.setContentsMargins(0, 0, 0, 0)
        col.setSpacing(10)

        logo = QLabel("qanime", objectName="logo")

        self.search = QLineEdit(objectName="heroSearch",
                                placeholderText="Title to search for")
        self.search.setClearButtonEnabled(True)
        self.search.returnPressed.connect(self._submit)

        # Trending is opt-in: closed on every start; AniList is only contacted once opened.
        self.trend_btn = QPushButton(objectName="trendToggle", checkable=True)
        self.trend_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self.trend_btn.toggled.connect(self._toggle_trending)
        self._update_toggle_text()

        col.addWidget(logo)
        col.addSpacing(12)
        col.addWidget(self.search)
        col.addSpacing(4)
        col.addWidget(self.trend_btn, 0, Qt.AlignmentFlag.AlignLeft)

        outer.addWidget(self.content, 0, Qt.AlignmentFlag.AlignHCenter)

        # Discovery rows: only shown when opened and AniList data has arrived.
        self.sections = QWidget()
        self.sections.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground)
        sec = QVBoxLayout(self.sections)
        sec.setContentsMargins(0, 32, 0, 0)
        sec.setSpacing(8)
        self.shelves = {}
        for key, label in SECTIONS:
            sec.addWidget(QLabel(label, objectName="shelfTitle"))
            shelf = Shelf()
            shelf.itemClicked.connect(self._shelf_clicked)
            shelf.itemEntered.connect(self._shelf_hovered)
            shelf.mouseLeft.connect(self._left_row)
            sec.addWidget(shelf)
            self.shelves[key] = shelf
        # Names the hovered poster; fixed height so the layout never jumps.
        self.caption = QLabel("", objectName="shelfCaption", textFormat=Qt.TextFormat.RichText)
        self.caption.setFixedHeight(28)
        # Long titles are clipped instead of forcing the window wider.
        self.caption.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Fixed)
        sec.addWidget(self.caption)
        self.sections.hide()
        outer.addWidget(self.sections)
        outer.addStretch(4)

        self._opacity = QGraphicsOpacityEffect(self.content)
        self._opacity.setOpacity(0.0)
        self.content.setGraphicsEffect(self._opacity)

    # --- public ---
    def set_busy(self, busy: bool):
        self.search.setEnabled(not busy)
        self.sections.setEnabled(not busy)
        self.search.setPlaceholderText("Searching…" if busy else "Title to search for")
        if not busy:
            self.search.setFocus()

    def focus_search(self):
        self.search.setFocus()

    def trending_failed(self):
        """Loading failed: close the row so the next click tries again."""
        self._requested = False
        self.trend_btn.blockSignals(True)
        self.trend_btn.setChecked(False)
        self.trend_btn.blockSignals(False)
        self._update_toggle_text()

    def _toggle_trending(self, on):
        if on and not self._requested:
            self._requested = True
            self.trendingRequested.emit()
        if not on:
            self._left_row()  # clear caption, back to the start image
        self.sections.setVisible(on and self._have_data)
        self._update_toggle_text()

    def _update_toggle_text(self):
        if not self.trend_btn.isChecked():
            self.trend_btn.setText("Show trending  ▾")
        elif self._have_data:
            self.trend_btn.setText("Hide trending  ▴")
        else:
            self.trend_btn.setText("Loading trending…")

    def set_sections(self, data: dict, load_poster):
        """Fill the rows from anilist.discover(); load_poster(url, apply) fetches covers."""
        self._load = load_poster
        placeholder = QPixmap(SHELF_THUMB)
        placeholder.fill(QColor("#1a1b1d"))
        for key, shelf in self.shelves.items():
            shelf.clear()
            for card in data.get(key, []):
                item = QListWidgetItem(QIcon(placeholder), "")  # poster only; caption on hover
                item.setData(Qt.ItemDataRole.UserRole, card["title"])
                item.setData(BACKDROP_ROLE, card.get("backdrop"))
                item.setData(CAPTION_ROLE, _caption(card))
                item.setSizeHint(shelf.gridSize())
                shelf.addItem(item)
                if card.get("poster"):
                    load_poster(card["poster"], lambda pm, it=item: it.setIcon(QIcon(_cover(pm))))
        self._have_data = any(s.count() for s in self.shelves.values())
        self.sections.setVisible(self._have_data and self.trend_btn.isChecked())
        self._update_toggle_text()

    def _left_row(self):
        """Mouse left the row: clear the caption and fade back to the start image."""
        self.caption.clear()
        self._hover_timer.stop()
        self._want = None
        self._set_backdrop(self._home)

    # --- backdrop + caption ---
    def _shelf_hovered(self, item):
        self.caption.setText(item.data(CAPTION_ROLE))
        url = item.data(BACKDROP_ROLE)
        if url and url != self._want:
            self._want = url
            self._hover_timer.start()  # debounce: don't fetch while sweeping across the row

    def _show_wanted(self):
        url = self._want
        if url in self._blurred:
            self._set_backdrop(self._blurred[url])
        elif self._load:
            self._load(url, lambda pm, u=url: self._backdrop_loaded(u, pm))

    def _backdrop_loaded(self, url, pm):
        self._blurred[url] = _blur(pm)
        if url == self._want:  # still the one the user is looking at
            self._set_backdrop(self._blurred[url])

    def _set_backdrop(self, pm):
        if pm.cacheKey() == self._bd.cacheKey():
            return
        self._bd_prev, self._fit_prev = self._bd, self._fit
        self._bd = pm
        self._fit = self._fitted(pm)
        self._fade.stop()
        self._fade.start()

    def _on_fade(self, value):
        self._t = value
        self.update()

    def _fitted(self, pm):
        if pm.isNull():
            return QPixmap()
        # Scale to physical pixels (2x on Retina), otherwise Qt stretches a half-size
        # image and the background looks soft no matter how sharp the source is.
        dpr = self.devicePixelRatioF()
        out = pm.scaled(self.size() * dpr, Qt.AspectRatioMode.KeepAspectRatioByExpanding,
                        Qt.TransformationMode.SmoothTransformation)
        out.setDevicePixelRatio(dpr)
        return out

    # --- internals ---
    def _submit(self):
        q = self.search.text().strip()
        if q:
            self.searchRequested.emit(q)

    def _shelf_clicked(self, item):
        title = item.data(Qt.ItemDataRole.UserRole)
        self.search.setText(title)
        self.searchRequested.emit(title)

    def showEvent(self, ev):
        super().showEvent(ev)
        if self._played:
            return
        self._played = True
        fade = QPropertyAnimation(self._opacity, b"opacity", self)
        fade.setDuration(250)
        fade.setStartValue(0.0)
        fade.setEndValue(1.0)
        fade.setEasingCurve(QEasingCurve.Type.OutCubic)
        self._intro = QParallelAnimationGroup(self)
        self._intro.addAnimation(fade)
        # Position is only known after layout; start it next tick.
        def start():
            self._intro.start()
            self.search.setFocus()

        QTimer.singleShot(0, start)

    def resizeEvent(self, ev):
        super().resizeEvent(ev)
        self._fit = self._fitted(self._bd)
        self._fit_prev = self._fitted(self._bd_prev)

    def paintEvent(self, ev):
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.SmoothPixmapTransform)
        p.fillRect(self.rect(), QColor("#131415"))
        for pm, opacity in ((self._fit_prev, 1.0), (self._fit, self._t)):
            if not pm.isNull() and opacity > 0:
                p.setOpacity(opacity)
                size = pm.deviceIndependentSize()  # in points, like self.width()
                p.drawPixmap(int((self.width() - size.width()) // 2),
                             int((self.height() - size.height()) // 2), pm)
        p.setOpacity(1.0)
        # Darken so the logo and search stay readable; heaviest at the bottom.
        g = QLinearGradient(0, 0, 0, self.height())
        g.setColorAt(0.0, QColor(19, 20, 21, 200))
        g.setColorAt(0.5, QColor(19, 20, 21, 175))
        g.setColorAt(1.0, QColor(19, 20, 21, 248))
        p.fillRect(self.rect(), g)
