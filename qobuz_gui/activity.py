"""The Downloads list and what goes with it: the queue in groups, the live log and the answer bar.

MiniQueue is the short version of the same list that sits beside Search while something is queued.
"""

from PySide6.QtCore import Qt
from PySide6.QtGui import QFontDatabase, QKeySequence, QShortcut, QTextCursor
from PySide6.QtWidgets import (
    QCheckBox, QHBoxLayout, QLabel, QLineEdit, QMenu, QMessageBox, QPushButton, QSizePolicy, QSplitter, QTextEdit,
    QVBoxLayout, QWidget,
)

from . import prefs, theme
from .queue_view import QueueView

FINISHED = ("done", "failed", "stopped")
LOG_HIDDEN = "log_hidden"


def _about(seconds):
    if seconds < 90:
        return "about a minute"
    if seconds < 3600:
        return f"about {round(seconds / 60)} min"
    return f"about {seconds / 3600:.1f} h"


def _quiet(text, tip=""):
    b = QPushButton(text)
    b.setProperty("quiet", True)
    b.setAutoDefault(False)
    if tip:
        b.setToolTip(tip)
    return b


def _bar(name, height):
    w = QWidget()
    w.setObjectName(name)
    w.setAttribute(Qt.WA_StyledBackground, True)
    w.setFixedHeight(height)
    lay = QHBoxLayout(w)
    lay.setContentsMargins(16, 0, 12, 0)
    lay.setSpacing(4)
    return w, lay


class ActivityPanel(QWidget):
    def __init__(self, runner, parent=None):
        super().__init__(parent)
        self.runner = runner
        self.batch = []            # the jobs added since the queue was last empty
        self._sizes = None         # list and log heights from before the log was hidden

        # Above the list: pause, where the queue stands, and what can be done with the selected row
        self.btn_pause = QCheckBox("Pause after this download")
        self.btn_pause.setToolTip("The running download finishes; nothing else starts until you untick this")
        self.summary = QLabel("")
        self.summary.setProperty("muted", True)
        self.btn_retry = _quiet("Retry", "Queue the selected failed or stopped download again")
        self.btn_up = _quiet("Move up", "Move the selected waiting download up")
        self.btn_down = _quiet("Move down", "Move the selected waiting download down")
        self.btn_remove = _quiet("Remove", "Take the selected download off the list")
        self.btn_clear = _quiet("Clear finished", "Take everything that has ended off the list")
        self.btn_stop = _quiet("Stop", "Stop the running download (partial files are cleaned up)")
        self.btn_stop_all = QPushButton("Stop all")
        self.btn_stop_all.setAutoDefault(False)
        self.btn_stop_all.setToolTip("Stop the running download and cancel everything waiting")
        top, t_lay = _bar("panelbar", 44)
        t_lay.addWidget(self.btn_pause)
        t_lay.addSpacing(12)
        t_lay.addWidget(self.summary)
        t_lay.addStretch(1)
        for b in (self.btn_retry, self.btn_up, self.btn_down, self.btn_remove, self.btn_clear, self.btn_stop):
            t_lay.addWidget(b)
        t_lay.addSpacing(6)
        t_lay.addWidget(self.btn_stop_all)

        self.queue = QueueView(runner)
        self.queue.setContextMenuPolicy(Qt.CustomContextMenu)
        q_box = QVBoxLayout()
        q_box.setContentsMargins(0, 0, 0, 0)
        q_box.setSpacing(0)
        q_box.addWidget(top)
        q_box.addWidget(self.queue, 1)
        q_widget = QWidget()
        q_widget.setLayout(q_box)

        # Log
        self.log = QTextEdit()
        self.log.setReadOnly(True)
        self.log.setObjectName("log")
        self.log.document().setMaximumBlockCount(6000)
        self.log.document().setDocumentMargin(12)
        self.log.setFont(QFontDatabase.systemFont(QFontDatabase.FixedFont))
        self.log.setLineWrapMode(QTextEdit.NoWrap)
        self.log.setAccessibleName("Log")
        self.btn_copy = _quiet("Copy", "Copy the whole log")
        self.btn_clear_log = _quiet("Clear")
        self.btn_hide_log = _quiet("Hide log")
        head, h_lay = _bar("loghead", 36)
        title = QLabel("Log")
        title.setStyleSheet("font-weight: 600;")
        h_lay.addWidget(title)
        h_lay.addStretch(1)
        for b in (self.btn_copy, self.btn_clear_log, self.btn_hide_log):
            h_lay.addWidget(b)

        # Answers for the downloader: always there while something runs, with Yes and No when it asks
        self.ask_label = QLabel("")
        self.ask_label.setSizePolicy(QSizePolicy.Ignored, QSizePolicy.Preferred)   # a long question is cut, not the layout
        self.btn_no = QPushButton("No")
        self.btn_yes = QPushButton("Yes")
        self.answer = QLineEdit()
        self.answer.setPlaceholderText("Another answer")
        self.answer.setFixedWidth(170)
        self.btn_send = QPushButton("Send")
        for b in (self.btn_no, self.btn_yes, self.btn_send):
            b.setAutoDefault(False)
        self.ask, a_lay = _bar("askbar", 44)
        a_lay.setSpacing(8)
        a_lay.addWidget(self.ask_label, 1)
        for w in (self.btn_no, self.btn_yes, self.answer, self.btn_send):
            a_lay.addWidget(w)

        l_box = QVBoxLayout()
        l_box.setContentsMargins(0, 0, 0, 0)
        l_box.setSpacing(0)
        l_box.addWidget(head)
        l_box.addWidget(self.log, 1)
        l_box.addWidget(self.ask)
        l_widget = QWidget()
        l_widget.setLayout(l_box)
        self._log_block = l_widget

        self.split = QSplitter(Qt.Vertical)
        self.split.setHandleWidth(1)
        self.split.setChildrenCollapsible(False)
        self.split.addWidget(q_widget)
        self.split.addWidget(l_widget)
        self.split.setStretchFactor(0, 3)
        self.split.setStretchFactor(1, 2)
        self.split.setSizes([420, 260])

        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(0)
        layout.addWidget(self.split)

        runner.jobAdded.connect(self._job_added)
        runner.jobChanged.connect(self._job_changed)
        runner.line.connect(self._line)
        runner.progress.connect(lambda *_: self._render_summary())
        runner.prompt.connect(self._prompt)
        runner.promptClosed.connect(self._render_ask)
        runner.queueChanged.connect(self._queue_changed)

        self.btn_stop.clicked.connect(runner.stop)
        self.btn_stop_all.clicked.connect(self._stop_all)
        self.btn_remove.clicked.connect(self._remove_selected)
        self.btn_clear.clicked.connect(self._clear_finished)
        self.btn_retry.clicked.connect(self._retry_selected)
        self.btn_up.clicked.connect(lambda: self._move_selected(-1))
        self.btn_down.clicked.connect(lambda: self._move_selected(1))
        self.btn_pause.toggled.connect(runner.set_paused)
        self.queue.selectionMoved.connect(self._update_buttons)
        self.queue.customContextMenuRequested.connect(self._queue_menu)
        self.answer.returnPressed.connect(self._send_answer)
        self.btn_send.clicked.connect(self._send_answer)
        self.btn_yes.clicked.connect(lambda: self.runner.send("y"))
        self.btn_no.clicked.connect(lambda: self.runner.send("n"))
        self.btn_copy.clicked.connect(self._copy_log)
        self.btn_clear_log.clicked.connect(self.log.clear)
        self.btn_hide_log.clicked.connect(lambda: self.set_log_hidden(not self.log_hidden()))
        stop_key = QShortcut(QKeySequence(Qt.Key_Escape), self)
        stop_key.setContext(Qt.WidgetWithChildrenShortcut)
        stop_key.activated.connect(runner.stop)
        self.set_log_hidden(prefs.get_bool(LOG_HIDDEN, False), remember=False)
        self._update_buttons()
        self._render_summary()
        self._render_ask()

    # ---- queue ---------------------------------------------------------------
    def _job_added(self, job):
        if all(j.status in FINISHED for j in self.batch):
            self.batch = []
        self.batch.append(job)
        self._render_summary()
        self._update_buttons()

    def _job_changed(self, _job):
        self._render_summary()
        self._update_buttons()
        self._render_ask()

    def _queue_changed(self):
        """The runner's order, pause or list changed."""
        if self.btn_pause.isChecked() != self.runner.paused:
            self.btn_pause.blockSignals(True)
            self.btn_pause.setChecked(self.runner.paused)
            self.btn_pause.blockSignals(False)
        self.batch = [j for j in self.batch if j in self.runner.jobs]
        self._render_summary()
        self._update_buttons()

    def summary_text(self):
        """Where the queue stands, in a few words: "2 of 5, about 6 min left", "Paused, 3 waiting" or ""."""
        waiting = len(self.runner.pending())
        if not self.runner.busy():
            if waiting and self.runner.paused:
                return f"Paused, {waiting} waiting"
            return ""
        jobs = self.batch
        n = len(jobs)
        finished = sum(1 for j in jobs if j.status in FINISHED)
        if n < 2 or finished == n:
            return "Finishing this one, then paused" if self.runner.paused and waiting else ""
        text = f"{min(finished + 1, n)} of {n}"
        current = self.runner.current
        part = (current.percent / 100) if current is not None else 0
        times = [j.seconds for j in jobs if j.status == "done" and j.seconds]
        if times:
            left = (sum(times) / len(times)) * (n - finished - part)
            text += f", {_about(left)} left"
        if self.runner.paused:
            text += ", then paused"
        return text

    def _render_summary(self):
        self.summary.setText(self.summary_text())

    # ---- retry, order and pause -------------------------------------------------
    def _update_buttons(self):
        job = self.queue.current_job()
        waiting = self.runner.pending()
        running = self.runner.busy()
        states = {
            self.btn_retry: bool(job and job.status in ("failed", "stopped") and not job.program),
            self.btn_up: bool(job in waiting and waiting.index(job) > 0),
            self.btn_down: bool(job in waiting and waiting.index(job) < len(waiting) - 1),
            self.btn_remove: bool(job and job.status != "running"),
            self.btn_clear: any(j.status in FINISHED for j in self.runner.jobs),
            self.btn_stop: running,
        }
        for button, on in states.items():
            button.setEnabled(on)
            button.setVisible(on)
        self.btn_stop_all.setEnabled(running or bool(waiting))

    def _retry_selected(self):
        job = self.queue.current_job()
        new = self.runner.retry(job) if job else None
        if new is not None:
            self.queue.select(new)

    def _move_selected(self, delta):
        job = self.queue.current_job()
        if job:
            self.runner.move(job, delta)

    def _queue_menu(self, pos):
        job = self.queue.job_at(pos)
        if job is None:
            return
        self.queue.select(job)
        menu = QMenu(self)
        for label, button, slot in (("Retry", self.btn_retry, self._retry_selected),
                                    ("Move up", self.btn_up, lambda: self._move_selected(-1)),
                                    ("Move down", self.btn_down, lambda: self._move_selected(1)),
                                    ("Remove", self.btn_remove, self._remove_selected),
                                    ("Stop", self.btn_stop if job.status == "running" else None, self.runner.stop)):
            if button is not None and button.isEnabled():
                menu.addAction(label, slot)
        if not menu.isEmpty():
            menu.exec(self.queue.viewport().mapToGlobal(pos))

    def _remove_selected(self):
        job = self.queue.current_job()
        if job is not None:
            self.runner.forget(job)

    def _clear_finished(self):
        self.runner.clear_finished()

    def _stop_all(self):
        if QMessageBox.question(self, "Stop all", "Stop the running download and cancel everything waiting?") \
                == QMessageBox.Yes:
            self.runner.stop_all()

    # ---- log -----------------------------------------------------------------
    def _line(self, html_text, _plain):
        bar = self.log.verticalScrollBar()
        at_bottom = bar.value() >= bar.maximum() - 4
        self.log.append(html_text or "")   # "" = an empty line ("&nbsp;" alone was shown literally)
        if at_bottom:
            self.log.moveCursor(QTextCursor.End)
            bar.setValue(bar.maximum())

    def _copy_log(self):
        from PySide6.QtWidgets import QApplication
        QApplication.clipboard().setText(self.log.toPlainText())

    def log_hidden(self):
        return self.log.isHidden()

    def set_log_hidden(self, hidden, remember=True):
        self.log.setVisible(not hidden)
        self.btn_copy.setVisible(not hidden)
        self.btn_clear_log.setVisible(not hidden)
        self.btn_hide_log.setText("Show log" if hidden else "Hide log")
        block = self._log_block
        if hidden and block.maximumHeight() > 1000:
            self._sizes = self.split.sizes()
        folded = 36 + (44 if not self.ask.isHidden() else 0)
        block.setMinimumHeight(folded if hidden else 150)
        block.setMaximumHeight(folded if hidden else 16777215)
        if not hidden and self._sizes and sum(self._sizes) > 0:
            self.split.setSizes(self._sizes)
            self._sizes = None
        if remember:
            prefs.set_value(LOG_HIDDEN, bool(hidden))

    # ---- answers ---------------------------------------------------------------
    def _send_answer(self):
        text = self.answer.text()
        self.answer.clear()
        self.runner.send(text)

    def _prompt(self, _job, _text):
        """The downloader asked something: show the log (the details are there) and the Yes and No buttons."""
        if self.log_hidden():
            self.set_log_hidden(False, remember=False)
        self._render_ask()
        self.btn_no.setFocus()

    def restyle(self):
        """The theme changed: the answer bar carries colours of its own."""
        self._render_ask()

    def _render_ask(self):
        running = self.runner.busy()
        asking = (self.runner.asking or "").strip()
        self.ask.setVisible(running)
        self.btn_yes.setVisible(bool(asking))
        self.btn_no.setVisible(bool(asking))
        if asking:
            question = asking.replace("[y/N]", "").replace("[y/n]", "").replace("[Y/n]", "").strip().rstrip(":")
            self.ask_label.setText(f"<span style='color:{theme.T['warn']}'>●</span>&nbsp; "
                                   f"<b>The downloader is waiting for your answer.</b> {_escape(question)}")
            self.ask_label.setToolTip(question)
        else:
            self.ask_label.setText(f"<span style='color:{theme.T['text3']}'>If the downloader asks something, "
                                   "answer it here.</span>")
            self.ask_label.setToolTip("")
        if self.log_hidden():
            self.set_log_hidden(True, remember=False)       # the bar's height is part of the folded block


def _escape(text):
    import html
    return html.escape(text)


class MiniQueue(QWidget):
    """The queue in brief, beside Search: what is downloading, what waits, what has ended."""

    def __init__(self, runner, parent=None):
        super().__init__(parent)
        self.runner = runner
        self.setObjectName("side")
        self.setAttribute(Qt.WA_StyledBackground, True)
        self.setMinimumWidth(220)
        self.setMaximumWidth(360)
        title = QLabel("Downloads")
        title.setStyleSheet("font-weight: 600;")
        self.btn_pause = _quiet("Pause", "The running download finishes; nothing else starts until you resume")
        self.btn_pause.setCheckable(True)
        self.btn_open = _quiet("Open", "Go to Downloads: the full list, the log and the buttons")
        head = QHBoxLayout()
        head.setContentsMargins(16, 8, 8, 4)
        head.setSpacing(2)
        head.addWidget(title)
        head.addStretch(1)
        head.addWidget(self.btn_pause)
        head.addWidget(self.btn_open)
        self.queue = QueueView(runner, compact=True)
        lay = QVBoxLayout(self)
        lay.setContentsMargins(1, 0, 0, 0)
        lay.setSpacing(0)
        lay.addLayout(head)
        lay.addWidget(self.queue, 1)
        self.btn_pause.toggled.connect(runner.set_paused)
        runner.queueChanged.connect(self._sync)
        self._sync()

    def _sync(self):
        if self.btn_pause.isChecked() != self.runner.paused:
            self.btn_pause.blockSignals(True)
            self.btn_pause.setChecked(self.runner.paused)
            self.btn_pause.blockSignals(False)
        self.btn_pause.setText("Resume" if self.runner.paused else "Pause")
