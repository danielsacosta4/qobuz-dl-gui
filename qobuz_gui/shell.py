"""The window's frame: the bar at the top (search field, the places, Settings) and the strip of pages under it."""

from PySide6.QtCore import QSize, Qt, Signal
from PySide6.QtGui import QIcon
from PySide6.QtWidgets import QButtonGroup, QHBoxLayout, QPushButton, QWidget

from . import theme

# place id, label, and the pages inside it as (label, key). The window maps each key to a widget.
PLACES = [
    ("find", "Find", [("Search", "search"), ("Discover", "discover")]),
    ("downloads", "Downloads", [("Downloads", "download"), ("Playlist sync", "sync")]),
    ("library", "Library", [("Ready to send", "library"), ("Missing albums", "missing"), ("Problems", "problems")]),
    ("settings", "Settings", [("Settings", "settings"), ("Tools", "tools")]),
]


def place_of(key):
    for pid, _label, pages in PLACES:
        if any(k == key for _l, k in pages):
            return pid
    return PLACES[0][0]


class TopBar(QWidget):
    """Search field on the left; Find, Downloads, Library and the Settings button on the right."""
    placeChosen = Signal(str)

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setObjectName("topbar")
        self.setAttribute(Qt.WA_StyledBackground, True)
        self.setFixedHeight(44)
        self.lay = QHBoxLayout(self)
        self.lay.setContentsMargins(16, 0, 12, 0)
        self.lay.setSpacing(4)
        self.lay.addStretch(1)
        self.group = QButtonGroup(self)
        self.group.setExclusive(True)
        self.buttons = {}
        for pid, label, _pages in PLACES:
            b = QPushButton(label)
            b.setCheckable(True)
            b.setProperty("nav", True)
            b.setFocusPolicy(Qt.TabFocus)
            b.setAutoDefault(False)
            b.setCursor(Qt.PointingHandCursor)
            b.clicked.connect(lambda _c=False, p=pid: self.placeChosen.emit(p))
            self.group.addButton(b)
            self.buttons[pid] = b
            self.lay.addWidget(b)
        s = self.buttons["settings"]
        s.setText("")
        s.setToolTip("Settings")
        s.setAccessibleName("Settings")
        s.setFixedWidth(34)
        self.lay.insertSpacing(self.lay.count() - 1, 6)
        self._downloads = 0
        self.restyle()

    def adopt_search(self, field):
        """Moves the search field into the bar (it stays the Search page's own field)."""
        field.setParent(self)
        field.setMinimumWidth(320)
        field.setMaximumWidth(460)
        self.lay.insertWidget(0, field, 2)
        field.show()

    def set_place(self, pid):
        b = self.buttons.get(pid)
        if b is not None and not b.isChecked():
            b.setChecked(True)
        self.restyle()

    def set_downloads(self, n):
        self._downloads = n
        self.buttons["downloads"].setText(f"Downloads  {n}" if n else "Downloads")

    def restyle(self):
        """The Settings drawing follows the theme and whether Settings is the current place."""
        s = self.buttons["settings"]
        path = theme.asset("settings-on" if s.isChecked() else "settings")
        if path:
            s.setIcon(QIcon(path))
            s.setIconSize(QSize(16, 16))
        else:
            s.setText("⚙")


class Strip(QWidget):
    """The pages of the current place, as underlined labels. Hidden when the place has a single page."""
    pageChosen = Signal(str)

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setObjectName("strip")
        self.setAttribute(Qt.WA_StyledBackground, True)
        self.setFixedHeight(40)
        self.lay = QHBoxLayout(self)
        self.lay.setContentsMargins(16, 0, 16, 0)
        self.lay.setSpacing(0)
        self.lay.addStretch(1)
        self.group = QButtonGroup(self)
        self.group.setExclusive(True)
        self.buttons = {}

    def set_pages(self, pages, current):
        """pages: [(label, key)] that are available now."""
        for b in self.buttons.values():
            self.group.removeButton(b)
            b.setParent(None)
            b.deleteLater()
        self.buttons = {}
        for i, (label, key) in enumerate(pages):
            b = QPushButton(label)
            b.setCheckable(True)
            b.setProperty("strip", True)
            b.setFocusPolicy(Qt.TabFocus)
            b.setAutoDefault(False)
            b.setCursor(Qt.PointingHandCursor)
            b.setChecked(key == current)
            b.clicked.connect(lambda _c=False, k=key: self.pageChosen.emit(k))
            self.group.addButton(b)
            self.buttons[key] = b
            self.lay.insertWidget(i, b)
        self.setVisible(len(pages) > 1)

    def labels(self):
        return [b.text() for b in self.buttons.values()]
