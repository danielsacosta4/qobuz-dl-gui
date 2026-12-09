"""The window's frame: the bar at the top (search field, the places, Settings) and the strip of pages under it."""

from PySide6.QtCore import QSize, Qt, Signal
from PySide6.QtGui import QIcon
from PySide6.QtWidgets import QButtonGroup, QHBoxLayout, QSizePolicy, QStackedWidget, QWidget

from . import theme
from .rows import TabButton

# place id, label, and the pages inside it as (label, key). The window maps each key to a widget.
PLACES = [
    ("find", "Find", [("Search", "search"), ("Discover", "discover")]),
    ("downloads", "Downloads", [("Downloads", "download"), ("Playlist sync", "sync")]),
    ("library", "Library", [("Ready to send", "library"), ("Missing albums", "missing"), ("Problems", "problems"),
                            ("History", "history")]),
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
            b = TabButton(label)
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
    """The pages of the current place, as underlined labels with a count, and on the right the buttons of the page
    that is showing. Hidden when the place has a single page and that page has no buttons here."""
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
        self.actions = QStackedWidget()
        self.actions.addWidget(QWidget())                 # the empty one, for pages without buttons here
        self.actions.setSizePolicy(QSizePolicy.Maximum, QSizePolicy.Preferred)
        self.lay.addWidget(self.actions)
        self.group = QButtonGroup(self)
        self.group.setExclusive(True)
        self.buttons = {}
        self._labels = {}
        self._counts = {}
        self._bars = {}

    def add_actions(self, key, widget):
        """The buttons a page shows on the right of the strip while it is the current page."""
        self._bars[key] = widget
        self.actions.addWidget(widget)

    def set_pages(self, pages, current):
        """pages: [(label, key)] that are available now."""
        for b in self.buttons.values():
            self.group.removeButton(b)
            b.setParent(None)
            b.deleteLater()
        self.buttons = {}
        self._labels = {}
        for i, (label, key) in enumerate(pages):
            b = TabButton()
            b.setCheckable(True)
            b.setProperty("strip", True)
            b.setFocusPolicy(Qt.TabFocus)
            b.setAutoDefault(False)
            b.setCursor(Qt.PointingHandCursor)
            b.setChecked(key == current)
            b.clicked.connect(lambda _c=False, k=key: self.pageChosen.emit(k))
            self.group.addButton(b)
            self.buttons[key] = b
            self._labels[key] = label
            self._show_label(key)
            self.lay.insertWidget(i, b)
        bar = self._bars.get(current)
        self.actions.setCurrentWidget(bar if bar is not None else self.actions.widget(0))
        self.setVisible(len(pages) > 1 or bar is not None)

    def set_count(self, key, n):
        """A number beside a page's name (nothing for 0 or None)."""
        self._counts[key] = n
        if key in self.buttons:
            self._show_label(key)

    def _show_label(self, key):
        n = self._counts.get(key)
        label = self._labels[key]
        self.buttons[key].setText(f"{label}  {n:,}" if n else label)

    def labels(self):
        return [self._labels[k] for k in self.buttons]
