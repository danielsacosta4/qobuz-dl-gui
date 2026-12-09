"""The look of the app: colours for the light and the dark theme, and the style sheet built from them.

Status colours are read as theme.OK etc. at the moment you need them (not copied at import time):
the values change when init() or apply() picks the other theme.
"""

import os

# One set of names, two themes. bg0 is the window, bg1 bars and headers, bg2 buttons, bg3 the selected row.
DARK = {
    "bg0": "#12100E", "bg1": "#191613", "bg2": "#211D19", "bg3": "#2C2721", "field": "#211D19", "console": "#0C0B0A",
    "line": "#2A2520", "line2": "#423A31", "line3": "#7C7165", "focus": "#F2EDE7",
    "text": "#F2EDE7", "text2": "#BCB1A4", "text3": "#9D9285",
    "acc": "#E8A33D", "acch": "#F0B35A", "accp": "#CF8C27", "onacc": "#1B1408",
    "ok": "#7CCB9B", "info": "#8DB4F0", "warn": "#E8A33D", "bad": "#FF9B8E", "badbg": "#3A1D18", "badline": "#7A3329",
    "sel": "#3A4C66", "fill": "#33465F",
}
LIGHT = {
    "bg0": "#F4F2EE", "bg1": "#FBFAF8", "bg2": "#FFFFFF", "bg3": "#ECE9E3", "field": "#FFFFFF", "console": "#FBFAF8",
    "line": "#E5E1DB", "line2": "#D3CEC6", "line3": "#8C857C", "focus": "#1C1917",
    "text": "#1C1917", "text2": "#55504A", "text3": "#6A645D",
    "acc": "#E8A33D", "acch": "#F0B35A", "accp": "#C98722", "onacc": "#1C1917",
    "ok": "#1F7A45", "info": "#2456C4", "warn": "#B36B00", "bad": "#B42318", "badbg": "#FCEBE8", "badline": "#EDB3AB",
    "sel": "#C9D8F5", "fill": "#C9D8F5",
}

MODES = ("system", "light", "dark")
PREF = "theme"                 # prefs key: "system" (default), "light" or "dark"

T = dict(LIGHT)                # the tokens in use
dark = False
OK, WARN, ERROR, MUTED, ACCENT = T["ok"], T["warn"], T["bad"], T["text3"], T["info"]
_system_dark = None            # what the desktop asked for, read before our own palette replaces it


def _detect_system_dark(app):
    try:
        from PySide6.QtCore import Qt
        scheme = app.styleHints().colorScheme()
        if scheme == Qt.ColorScheme.Dark:
            return True
        if scheme == Qt.ColorScheme.Light:
            return False
    except Exception:
        pass
    return app.palette().window().color().lightness() < 128


def init(app):
    """Picks the theme from the setting (or the desktop) and styles the whole application."""
    global _system_dark
    from . import prefs
    if _system_dark is None:
        _system_dark = _detect_system_dark(app)
        try:
            app.styleHints().colorSchemeChanged.connect(lambda _s: _system_changed(app))
        except Exception:
            pass
    apply(app, prefs.get_str(PREF, "system"))


def _system_changed(app):
    global _system_dark
    from PySide6.QtCore import Qt
    from . import prefs
    _system_dark = app.styleHints().colorScheme() == Qt.ColorScheme.Dark
    if prefs.get_str(PREF, "system") not in ("light", "dark"):
        apply(app, "system")


def apply(app, mode="system"):
    """mode: "system", "light" or "dark"."""
    global T, dark, OK, WARN, ERROR, MUTED, ACCENT, _system_dark
    if _system_dark is None:
        _system_dark = _detect_system_dark(app)
    dark = _system_dark if mode not in ("light", "dark") else mode == "dark"
    T = dict(DARK if dark else LIGHT)
    OK, WARN, ERROR, MUTED, ACCENT = T["ok"], T["warn"], T["bad"], T["text3"], T["info"]
    app.setStyle("Fusion")
    app.setPalette(_palette())
    app.setStyleSheet(_qss(_assets()))
    _install_polish(app)


class _Polish:
    """Things a style sheet cannot say: tables without grid lines, plain left-aligned column headers."""
    filter = None


def _install_polish(app):
    if _Polish.filter is not None:
        return
    from PySide6.QtCore import QEvent, QObject, Qt
    from PySide6.QtWidgets import QTableView

    class Filter(QObject):
        def eventFilter(self, obj, event):
            if event.type() == QEvent.Polish and isinstance(obj, QTableView):
                obj.setShowGrid(False)
                header = obj.horizontalHeader()
                header.setHighlightSections(False)
                header.setDefaultAlignment(Qt.AlignLeft | Qt.AlignVCenter)
            return False

    _Polish.filter = Filter(app)
    app.installEventFilter(_Polish.filter)


def _palette():
    from PySide6.QtGui import QColor, QPalette
    p = QPalette()
    c = lambda k: QColor(T[k])                                       # noqa: E731
    for role, key in ((QPalette.Window, "bg0"), (QPalette.WindowText, "text"), (QPalette.Base, "field"),
                      (QPalette.AlternateBase, "bg1"), (QPalette.Text, "text"), (QPalette.Button, "bg2"),
                      (QPalette.ButtonText, "text"), (QPalette.BrightText, "text"), (QPalette.Highlight, "sel"),
                      (QPalette.HighlightedText, "text"), (QPalette.ToolTipBase, "bg3"), (QPalette.ToolTipText, "text"),
                      (QPalette.PlaceholderText, "text3"), (QPalette.Link, "info"), (QPalette.LinkVisited, "info"),
                      (QPalette.Light, "line2"), (QPalette.Midlight, "line"), (QPalette.Mid, "line2"),
                      (QPalette.Dark, "line2"), (QPalette.Shadow, "line")):
        p.setColor(role, c(key))
    for role in (QPalette.WindowText, QPalette.Text, QPalette.ButtonText):
        p.setColor(QPalette.Disabled, role, c("text3"))
    return p


# ---- small drawings the style sheet points at (arrows, the tick, the Settings icon) ---------------------------
def _svg(body, size=16, view=16):
    return (f'<svg xmlns="http://www.w3.org/2000/svg" width="{size}" height="{size}" viewBox="0 0 {view} {view}" '
            f'fill="none" stroke-linecap="round" stroke-linejoin="round">{body}</svg>')


def _drawings():
    t = T
    return {
        "down": _svg(f'<path d="M4 6l4 4 4-4" stroke="{t["text2"]}" stroke-width="1.6"/>'),
        "down-off": _svg(f'<path d="M4 6l4 4 4-4" stroke="{t["line3"]}" stroke-width="1.6"/>'),
        "up": _svg(f'<path d="M4 10l4-4 4 4" stroke="{t["text2"]}" stroke-width="1.6"/>'),
        "right": _svg(f'<path d="M6 4l4 4-4 4" stroke="{t["text2"]}" stroke-width="1.6"/>'),
        "tick": _svg(f'<path d="M3.5 8.5l3 3 6-7" stroke="{t["bg0"]}" stroke-width="2"/>'),
        "tick-off": _svg(f'<path d="M3.5 8.5l3 3 6-7" stroke="{t["bg1"]}" stroke-width="2"/>'),
        "dash": _svg(f'<path d="M4 8h8" stroke="{t["bg0"]}" stroke-width="2"/>'),
        "settings": _svg(f'<g stroke="{t["text2"]}" stroke-width="1.5"><path d="M2.5 5h6M12 5h1.5M2.5 11H4M7.5 11h6"/>'
                         f'<circle cx="10.2" cy="5" r="1.7"/><circle cx="5.8" cy="11" r="1.7"/></g>'),
        "settings-on": _svg(f'<g stroke="{t["text"]}" stroke-width="1.5"><path d="M2.5 5h6M12 5h1.5M2.5 11H4M7.5 11h6"/>'
                            f'<circle cx="10.2" cy="5" r="1.7"/><circle cx="5.8" cy="11" r="1.7"/></g>'),
        "search": _svg(f'<g stroke="{t["text3"]}" stroke-width="1.5"><circle cx="7" cy="7" r="4.2"/>'
                       f'<path d="M10.2 10.2l3.3 3.3"/></g>'),
    }


def _assets():
    """Writes the drawings for the current theme into the cache folder; returns name -> path (with / only)."""
    from . import cache
    folder = os.path.join(os.path.dirname(cache.PATH), "theme", "dark" if dark else "light")
    paths = {}
    try:
        os.makedirs(folder, exist_ok=True)
        for name, text in _drawings().items():
            path = os.path.join(folder, name + ".svg")
            try:
                with open(path, encoding="utf-8") as fh:
                    same = fh.read() == text
            except OSError:
                same = False
            if not same:
                with open(path, "w", encoding="utf-8") as fh:
                    fh.write(text)
            paths[name] = path.replace("\\", "/")
    except OSError:
        pass                      # no cache folder: the controls fall back to the style's own arrows
    return paths


def asset(name):
    """Path of one drawing for the current theme ("" when it could not be written)."""
    return _assets().get(name, "")


def _qss(a):
    t = dict(T)
    img = lambda name: f"image: url({a[name]});" if name in a else ""            # noqa: E731
    t.update(down=img("down"), down_off=img("down-off"), up=img("up"), tick=img("tick"), tick_off=img("tick-off"),
             dash=img("dash"), right=img("right"))
    return """
QWidget {{ color: {text}; }}
QMainWindow, QDialog {{ background: {bg0}; }}
QLabel {{ background: transparent; }}
QToolTip {{ background: {bg3}; color: {text}; border: 1px solid {line2}; padding: 4px 6px; }}

#topbar {{ background: {bg1}; border-bottom: 1px solid {line}; }}
#strip {{ background: {bg1}; border-bottom: 1px solid {line}; }}
#side {{ background: {bg1}; border-left: 1px solid {line}; }}
#panelbar {{ background: {bg0}; border-bottom: 1px solid {line}; }}
#loghead {{ background: {bg0}; border-top: 1px solid {line}; }}
#askbar {{ background: {bg1}; border-top: 1px solid {line}; }}
#banner {{ background: {badbg}; border-bottom: 1px solid {badline}; }}
#queue {{ border: 0; }}
#queue QHeaderView::section:first {{ padding-left: 16px; }}
#miniqueue {{ border: 0; background: {bg1}; }}
#rows, #history {{ border: 0; }}
#notebar {{ background: {bg1}; border-bottom: 1px solid {line}; padding: 8px 16px; color: {text}; }}
#scanbar {{ background: {bg1}; border-bottom: 1px solid {line}; }}
#planscroll {{ background: {bg2}; border: 1px solid {line2}; border-radius: 6px; }}
#planlist {{ background: {bg2}; }}
QFrame#planentry {{ border: 0; border-bottom: 1px solid {line}; }}
QFrame#planentry[last="true"] {{ border-bottom: 0; }}
QTreeView::branch {{ background: transparent; }}
QTreeView::branch:has-children:closed {{ {right} }}
QTreeView::branch:has-children:open {{ {down} }}
QLabel[muted="true"] {{ color: {text3}; }}
#subbar {{ background: {bg0}; border-bottom: 1px solid {line}; }}
#foot {{ background: {bg0}; border-top: 1px solid {line}; }}
#results {{ border: 0; border-top: 1px solid {line}; }}
#empty {{ background: {bg0}; border-top: 1px solid {line}; padding: 40px; }}
#details {{ background: transparent; border: 0; padding: 0; }}
#detailsscroll, #detailsbody {{ background: transparent; border: 0; }}
#detailsline {{ background: {line}; border: 0; }}
QLabel#detailstitle, QLabel#detailsname {{ font-size: 14px; font-weight: 600; }}
QLabel#detailsartist {{ color: {text2}; }}
QLabel[note="true"] {{ color: {text2}; font-size: 12px; }}
#segmented {{ background: {bg2}; border: 1px solid {line2}; border-radius: 7px; }}
QPushButton[seg="true"] {{ background: transparent; border: 1px solid transparent; border-radius: 5px; padding: 0 10px;
               min-height: 22px; color: {text2}; }}
QPushButton[seg="true"]:hover {{ color: {text}; }}
QPushButton[seg="true"]:checked {{ background: {bg3}; border-color: {line3}; color: {text}; font-weight: 600; }}
#setnav {{ background: {bg0}; border-right: 1px solid {line}; }}
#setnav QPushButton[nav="true"] {{ text-align: left; min-height: 26px; padding: 0 10px; font-weight: 400; }}
#setnav QPushButton[nav="true"]:checked {{ font-weight: 600; }}
#navline {{ background: {line}; }}
#setpage {{ background: {bg0}; }}
#savebar {{ background: {bg1}; border-top: 1px solid {line}; }}
#savenote {{ color: {text2}; }}
#savenote[bad="true"] {{ color: {bad}; }}
#tablehead {{ background: {bg1}; border-top: 1px solid {line}; border-bottom: 1px solid {line}; }}
#tablerow {{ border-bottom: 1px solid {line}; }}
QLabel[h1="true"] {{ font-size: 18px; font-weight: 600; }}
QLabel[h2="true"] {{ font-weight: 600; }}
QLabel[hint="true"] {{ color: {text2}; font-size: 12px; }}
QLabel[hint="true"][bad="true"] {{ color: {bad}; }}
QLabel[mono="true"] {{ font-family: monospace; }}
QLabel[dim="true"] {{ color: {text2}; }}
QLabel[colhead="true"] {{ color: {text2}; font-size: 12px; font-weight: 500; }}
QLabel[cur="true"] {{ color: {text}; font-weight: 500; }}
QLabel[cur="false"] {{ color: {text2}; }}
QPushButton[chip="true"] {{ background: transparent; border: 1px solid {line2}; border-radius: 6px; padding: 0 10px;
               color: {text2}; }}
QPushButton[chip="true"]:hover {{ color: {text}; background: {bg2}; }}
QPushButton[chip="true"]:checked {{ background: {bg3}; border-color: {line3}; color: {text}; }}
QPushButton[chip="true"]:focus {{ border-color: {focus}; }}
QPushButton::menu-indicator {{ {down} subcontrol-position: right center; subcontrol-origin: padding; width: 10px;
               height: 10px; right: 8px; }}
QPushButton[menu="true"] {{ padding-right: 26px; }}
QLabel[heading="true"] {{ font-weight: 600; }}
QStatusBar {{ background: {bg1}; border-top: 1px solid {line}; color: {text2}; }}
QStatusBar::item {{ border: 0; }}
QStatusBar QLabel {{ color: {text2}; padding: 0 6px; }}

QPushButton {{ background: {bg2}; border: 1px solid {line2}; border-radius: 6px; padding: 0 12px; min-height: 26px;
               color: {text}; }}
QPushButton:hover {{ background: {bg3}; }}
QPushButton:pressed, QPushButton:checked {{ background: {bg3}; border-color: {line3}; }}
QPushButton:focus {{ border-color: {focus}; }}
QPushButton:disabled {{ background: transparent; border-color: {line}; color: {text3}; }}
QPushButton[primary="true"] {{ background: {acc}; border-color: {accp}; color: {onacc}; font-weight: 600; }}
QPushButton[primary="true"]:hover {{ background: {acch}; }}
QPushButton[primary="true"]:pressed {{ background: {accp}; }}
QPushButton[primary="true"]:focus {{ border-color: {focus}; }}
QPushButton[primary="true"]:disabled {{ background: {bg3}; border-color: {line2}; color: {text3}; font-weight: 400; }}
QPushButton[nav="true"] {{ background: transparent; border: 1px solid transparent; color: {text2}; padding: 0 10px; }}
QPushButton[nav="true"]:hover {{ color: {text}; background: {bg3}; }}
QPushButton[nav="true"]:checked {{ background: {bg3}; color: {text}; font-weight: 600; }}
QPushButton[nav="true"]:focus {{ border-color: {focus}; }}
QPushButton[small="true"] {{ padding: 0 8px; }}
QPushButton[small="true"][menu="true"] {{ padding: 0 26px 0 8px; border-color: {line3}; }}
QPushButton[quiet="true"] {{ background: transparent; border: 1px solid transparent; color: {text2}; padding: 0 8px; }}
QPushButton[quiet="true"]:hover {{ color: {text}; background: {bg3}; }}
QPushButton[quiet="true"]:pressed, QPushButton[quiet="true"]:checked {{ color: {text}; background: {bg3};
               border-color: transparent; }}
QPushButton[quiet="true"]:focus {{ border-color: {focus}; }}
QPushButton[quiet="true"]:disabled {{ color: {text3}; background: transparent; border-color: transparent; }}
QPushButton[strip="true"] {{ background: transparent; border: 0; border-bottom: 2px solid transparent; border-radius: 0;
               color: {text2}; padding: 0 2px; margin-right: 14px; min-height: 37px; }}
QPushButton[strip="true"]:hover {{ color: {text}; background: transparent; }}
QPushButton[strip="true"]:checked {{ color: {text}; font-weight: 600; border-bottom-color: {text}; background: transparent; }}
QPushButton[strip="true"]:focus {{ border-bottom-color: {line3}; }}

QLineEdit, QSpinBox, QDoubleSpinBox, QComboBox, QPlainTextEdit {{ background: {field}; border: 1px solid {line3};
               border-radius: 6px; padding: 0 8px; min-height: 26px; selection-background-color: {sel};
               selection-color: {text}; }}
QLineEdit:focus, QSpinBox:focus, QComboBox:focus, QPlainTextEdit:focus {{ border-color: {focus}; }}
QLineEdit:disabled, QSpinBox:disabled, QComboBox:disabled {{ background: {bg1}; border-color: {line2}; color: {text3}; }}
QLineEdit:read-only {{ background: {bg1}; }}
QPlainTextEdit {{ padding: 6px 8px; }}
QAbstractSpinBox QLineEdit, QComboBox QLineEdit {{ border: 0; padding: 0; min-height: 0; background: transparent; }}
QComboBox::drop-down {{ border: 0; width: 24px; }}
QComboBox::down-arrow {{ {down} width: 12px; height: 12px; }}
QComboBox::down-arrow:disabled {{ {down_off} }}
QComboBox QAbstractItemView {{ background: {bg2}; border: 1px solid {line2}; outline: 0; padding: 4px;
               selection-background-color: {bg3}; selection-color: {text}; }}
QSpinBox {{ max-width: 110px; }}
QSpinBox::up-button, QSpinBox::down-button {{ border: 0; background: transparent; width: 18px; }}
QSpinBox::up-arrow {{ {up} width: 10px; height: 10px; }}
QSpinBox::down-arrow {{ {down} width: 10px; height: 10px; }}

QCheckBox, QRadioButton {{ spacing: 8px; background: transparent; }}
QCheckBox:disabled {{ color: {text3}; }}
QCheckBox::indicator, QTableView::indicator, QTreeView::indicator, QListView::indicator {{ width: 14px; height: 14px;
               border: 1px solid {line3}; border-radius: 3px; background: {field}; }}
QCheckBox::indicator:checked, QTableView::indicator:checked, QTreeView::indicator:checked,
QListView::indicator:checked {{ background: {text}; border-color: {text}; {tick} }}
QCheckBox::indicator:indeterminate, QTableView::indicator:indeterminate, QTreeView::indicator:indeterminate
               {{ background: {text}; border-color: {text}; {dash} }}
QCheckBox::indicator:disabled {{ border-color: {line2}; background: {bg1}; }}
QCheckBox::indicator:checked:disabled {{ background: {text3}; border-color: {text3}; {tick_off} }}
QCheckBox::indicator:focus {{ border-color: {focus}; }}

QGroupBox {{ border: 0; border-top: 1px solid {line}; margin-top: 26px; padding-top: 6px; font-weight: 600; }}
QGroupBox::title {{ subcontrol-origin: margin; subcontrol-position: top left; left: 0; top: 4px; color: {text}; }}

QTableView, QTreeView, QListView {{ background: {bg0}; alternate-background-color: {bg0}; border: 1px solid {line};
               gridline-color: transparent; selection-background-color: {bg3}; selection-color: {text}; outline: 0; }}
QTableView::item, QTreeView::item {{ border: 0; border-bottom: 1px solid {line}; padding: 0 6px; }}
QListView::item {{ padding: 4px 6px; border-bottom: 1px solid {line}; }}
QTableView::item:hover, QTreeView::item:hover, QListView::item:hover {{ background: {bg1}; }}
QTableView::item:selected, QTreeView::item:selected, QListView::item:selected {{ background: {bg3}; }}
QHeaderView {{ background: {bg1}; }}
QHeaderView::section {{ background: {bg1}; color: {text2}; border: 0; border-bottom: 1px solid {line};
               padding: 0 8px; min-height: 27px; }}
QTableCornerButton::section {{ background: {bg1}; border: 0; border-bottom: 1px solid {line}; }}

QTextEdit, QTextBrowser {{ background: {bg1}; border: 1px solid {line}; selection-background-color: {sel};
               selection-color: {text}; }}
#log {{ background: {console}; border: 0; border-top: 1px solid {line}; }}

QProgressBar {{ background: {bg2}; border: 1px solid {line2}; border-radius: 6px; min-height: 22px; text-align: center;
               color: {text}; }}
QProgressBar::chunk {{ background: {fill}; border-radius: 5px; }}

QSplitter::handle {{ background: transparent; }}
QSplitter::handle:horizontal {{ width: 7px; }}
QSplitter::handle:vertical {{ height: 7px; }}

QScrollArea {{ border: 0; background: transparent; }}
QScrollBar:vertical {{ background: transparent; width: 12px; margin: 0; }}
QScrollBar:horizontal {{ background: transparent; height: 12px; margin: 0; }}
QScrollBar::handle {{ background: {line2}; border-radius: 4px; margin: 2px; }}
QScrollBar::handle:vertical {{ min-height: 28px; }}
QScrollBar::handle:horizontal {{ min-width: 28px; }}
QScrollBar::handle:hover {{ background: {line3}; }}
QScrollBar::add-line, QScrollBar::sub-line {{ width: 0; height: 0; }}
QScrollBar::add-page, QScrollBar::sub-page {{ background: transparent; }}

QMenu {{ background: {bg2}; border: 1px solid {line2}; padding: 4px; }}
QMenu::item {{ padding: 5px 24px 5px 12px; border-radius: 4px; }}
QMenu::item:selected {{ background: {bg3}; }}
QMenu::item:disabled {{ color: {text3}; }}
QMenu::separator {{ height: 1px; background: {line}; margin: 4px 8px; }}

QTabWidget::pane {{ border: 0; }}
QTabBar {{ background: transparent; }}
QTabBar::tab {{ background: transparent; border: 0; border-bottom: 2px solid transparent; padding: 8px 4px;
               margin-right: 14px; color: {text2}; }}
QTabBar::tab:hover {{ color: {text}; }}
QTabBar::tab:selected {{ color: {text}; border-bottom-color: {text}; }}
""".format(**t)


def primary(button, on=True):
    """Marks the one main action of a screen (the amber button)."""
    button.setProperty("primary", bool(on))
    button.style().unpolish(button)
    button.style().polish(button)


def quiet(button, on=True):
    """A button without a frame, for the small actions beside a heading or above a list."""
    button.setProperty("quiet", bool(on))
    button.style().unpolish(button)
    button.style().polish(button)


def qcolor(hex_value):
    from PySide6.QtGui import QColor
    return QColor(hex_value)


def span(text, hex_value, bold=False):
    tag = "b" if bold else "span"
    return f"<{tag} style='color:{hex_value}'>{text}</{tag}>"
