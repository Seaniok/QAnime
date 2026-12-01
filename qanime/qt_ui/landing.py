from pathlib import Path

from PySide6.QtCore import (
    QEasingCurve,
    QParallelAnimationGroup,
    QPropertyAnimation,
    QSize,
    Qt,
    QTimer,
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
    QVBoxLayout,
    QWidget,
)

BG = Path(__file__).resolve().parents[1] / "resources" / "killua.jpg"
ACCENT = QColor("#6c5ce7")
SHELF_THUMB = QSize(88, 125)
# Rows shown on the start page; add ("popular", "All-time popular") for a second row.
SECTIONS = (("trending", "Trending now"),)


def _cover(pm: QPixmap) -> QPixmap:
    """Scale and center-crop a poster to exactly SHELF_THUMB, so the row stays even."""
    scaled = pm.scaled(SHELF_THUMB, Qt.AspectRatioMode.KeepAspectRatioByExpanding,
                       Qt.TransformationMode.SmoothTransformation)
    x = (scaled.width() - SHELF_THUMB.width()) // 2
    y = (scaled.height() - SHELF_THUMB.height()) // 2
    return scaled.copy(x, y, SHELF_THUMB.width(), SHELF_THUMB.height())


class Shelf(QListWidget):
    """One horizontal, scrollable row of posters."""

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

    def wheelEvent(self, ev):
        # Let a normal (vertical) mouse wheel scroll the row sideways.
        d = ev.angleDelta()
        bar = self.horizontalScrollBar()
        bar.setValue(bar.value() - (d.y() if abs(d.y()) > abs(d.x()) else d.x()))
        ev.accept()


class LandingPage(QWidget):
    searchRequested = Signal(str)

    def __init__(self, parent=None):
        super().__init__(parent)
        self._bg = QPixmap(str(BG)) if BG.exists() else QPixmap()
        self._scaled = QPixmap()
        self._played = False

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

        col.addWidget(logo)
        col.addSpacing(12)
        col.addWidget(self.search)

        outer.addWidget(self.content, 0, Qt.AlignmentFlag.AlignHCenter)

        # Discovery rows, hidden until AniList data arrives.
        self.sections = QWidget()
        self.sections.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground)
        sec = QVBoxLayout(self.sections)
        sec.setContentsMargins(0, 56, 0, 0)
        sec.setSpacing(8)
        self.shelves = {}
        for key, label in SECTIONS:
            sec.addWidget(QLabel(label, objectName="shelfTitle"))
            shelf = Shelf()
            shelf.itemClicked.connect(self._shelf_clicked)
            sec.addWidget(shelf)
            self.shelves[key] = shelf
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

    def set_sections(self, data: dict, load_poster):
        """Fill the rows from anilist.discover(); load_poster(url, apply) fetches covers."""
        placeholder = QPixmap(SHELF_THUMB)
        placeholder.fill(QColor("#1a1b1d"))
        for key, shelf in self.shelves.items():
            shelf.clear()
            for card in data.get(key, []):
                item = QListWidgetItem(QIcon(placeholder), "")  # poster only; title on hover
                item.setData(Qt.ItemDataRole.UserRole, card["title"])
                item.setSizeHint(shelf.gridSize())
                score = f"  ·  {card['score']}%" if card.get("score") else ""
                item.setToolTip(f"{card['title']}{score}")
                shelf.addItem(item)
                if card.get("poster"):
                    load_poster(card["poster"], lambda pm, it=item: it.setIcon(QIcon(_cover(pm))))
        self.sections.setVisible(any(s.count() for s in self.shelves.values()))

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
        if not self._bg.isNull():
            self._scaled = self._bg.scaled(
                self.size(), Qt.AspectRatioMode.KeepAspectRatioByExpanding,
                Qt.TransformationMode.SmoothTransformation)

    def paintEvent(self, ev):
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.SmoothPixmapTransform)
        p.fillRect(self.rect(), QColor("#131415"))
        if not self._scaled.isNull():
            x = (self.width() - self._scaled.width()) // 2
            y = (self.height() - self._scaled.height()) // 2
            p.drawPixmap(x, y, self._scaled)
        g = QLinearGradient(0, 0, 0, self.height())
        g.setColorAt(0.0, QColor(19, 20, 21, 238))
        g.setColorAt(0.5, QColor(19, 20, 21, 215))
        g.setColorAt(1.0, QColor(19, 20, 21, 252))
        p.fillRect(self.rect(), g)
