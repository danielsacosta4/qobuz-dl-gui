"""A queue of qobuz-dl runs, one subprocess at a time."""

import codecs
import html
import itertools
import os
import re
import signal
import sys
import time
from dataclasses import dataclass, field

from PySide6.QtCore import QObject, QProcess, QProcessEnvironment, QTimer, Signal

from . import theme
from .logparse import OutputParser
from .qobuz_guard import guard, looks_blocked

PACKAGE_PARENT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))

_ids = itertools.count(1)


@dataclass
class Job:
    title: str
    args: list
    env: dict = field(default_factory=dict)
    # Some CLI commands report success through sys.exit("message"), which exits with 1.
    success_text: str = ""
    # Run this command instead of qobuz-dl (e.g. the pip update); first item is the program.
    program: list = field(default_factory=list)
    id: int = field(default_factory=lambda: next(_ids))
    status: str = "queued"  # queued, running, done, failed, stopped
    saw_success: bool = False
    started: float = 0.0    # when it started running (time.monotonic)
    seconds: float = 0.0    # how long it ran, once it has ended
    percent: int = 0        # the last progress it reported
    label: str = ""         # what that progress was about (usually the track)


_ALBUM_LINK = re.compile(r"/album/(?:[^/?#]+/)*?([^/?#]+)/?(?:[?#]|$)")


def album_id(link):
    """The Qobuz album id in an album link ("https://play.qobuz.com/album/123" -> "123"), or ""."""
    m = _ALBUM_LINK.search(str(link or ""))
    return m.group(1) if m else ""


def job_state(job):
    """(text, dot colour) of an album that is in the download queue: "Waiting", "Downloading 36%" …"""
    if job is None:
        return "", None
    if job.status == "running":
        return f"Downloading {job.percent}%" if job.percent else "Downloading", "info"
    if job.status == "queued":
        return "Waiting", "text3"
    if job.status == "done":
        return "Downloaded", "ok"
    if job.status == "failed":
        return "Download failed", "bad"
    return "Stopped", "text3"


def album_jobs(jobs):
    """The queue by album: ({Qobuz album id: job}, {"artist — title" in lower case: job}). A later job for the
    same album (a retry) wins."""
    by_id, by_title = {}, {}
    for j in jobs:
        if j.program:
            continue
        for arg in j.args[1:2]:
            if album_id(arg):
                by_id[album_id(arg)] = j
        by_title[j.title.casefold()] = j
    return by_id, by_title


class JobRunner(QObject):
    jobAdded = Signal(object)
    jobChanged = Signal(object)
    line = Signal(str, str)            # html, plain
    progress = Signal(int, str)        # percent, label
    progressIdle = Signal()
    prompt = Signal(object, str)       # job, prompt text
    authProblem = Signal(str)
    blocked = Signal(str)              # Qobuz says the account is blocked: everything is stopped
    queueChanged = Signal()            # the order of the waiting jobs, the pause, or what is listed changed
    promptClosed = Signal()            # the question the process asked was answered, or the process ended

    def __init__(self, parent=None):
        super().__init__(parent)
        self.jobs = []
        self.current = None
        self.proc = None
        self.parser = None
        self.decoder = None
        self.paused = False            # when set, no new job starts (the running one finishes)
        self.asking = ""               # the question the running process is waiting on, if any
        self._kill_timer = QTimer(self)
        self._kill_timer.setSingleShot(True)
        self._kill_timer.setInterval(5000)
        self._kill_timer.timeout.connect(self._force_kill)

    # ---- queue ---------------------------------------------------------------
    def enqueue(self, job):
        self.jobs.append(job)
        self.jobAdded.emit(job)
        self._start_next()
        return job

    def retry(self, job):
        """Queues a fresh copy of a failed or stopped download. Returns the new job, or None when it can't be."""
        if job.status not in ("failed", "stopped") or job.program:
            return None
        return self.enqueue(Job(job.title, list(job.args), env=dict(job.env), success_text=job.success_text))

    def move(self, job, delta):
        """Moves a waiting job one place up (-1) or down (+1) among the waiting jobs. True when it moved."""
        waiting = self.pending()
        if job not in waiting:
            return False
        k = waiting.index(job) + delta
        if not 0 <= k < len(waiting):
            return False
        a, b = self.jobs.index(job), self.jobs.index(waiting[k])
        self.jobs[a], self.jobs[b] = self.jobs[b], self.jobs[a]
        self.queueChanged.emit()
        return True

    def set_paused(self, on):
        """Paused: the running job finishes, and nothing else starts until you resume."""
        self.paused = bool(on)
        self.queueChanged.emit()
        if not self.paused:
            self._start_next()

    def remove(self, job):
        if job.status == "queued":
            job.status = "stopped"
            self.jobChanged.emit(job)

    def forget(self, job):
        """Takes a job off the list: a waiting one is cancelled, an ended one is just dropped. Never the running one."""
        if job.status == "running" or job not in self.jobs:
            return False
        if job.status == "queued":
            self.remove(job)
        self.jobs.remove(job)
        self.queueChanged.emit()
        return True

    def clear_finished(self):
        self.jobs = [j for j in self.jobs if j.status in ("queued", "running")]
        self.queueChanged.emit()

    def busy(self):
        return self.current is not None

    def unfinished(self):
        """Queued and running jobs, as plain dicts (for remembering the queue between launches)."""
        return [dict(title=j.title, args=j.args, env=j.env, success_text=j.success_text)
                for j in self.jobs if j.status in ("queued", "running") and not j.program]

    def pending(self):
        return [j for j in self.jobs if j.status == "queued"]

    def _start_next(self):
        if self.current is not None or self.paused:
            return
        nxt = next((j for j in self.jobs if j.status == "queued"), None)
        if nxt is None:
            return
        self.current = nxt
        nxt.status = "running"
        nxt.started = time.monotonic()
        self.jobChanged.emit(nxt)

        self.parser = OutputParser()
        self.decoder = codecs.getincrementaldecoder("utf-8")(errors="replace")
        self.proc = QProcess(self)
        self.proc.setProcessChannelMode(QProcess.MergedChannels)

        env = QProcessEnvironment.systemEnvironment()
        env.insert("PYTHONUNBUFFERED", "1")
        env.insert("PYTHONIOENCODING", "utf-8")
        env.insert("COLUMNS", "100")
        path = env.value("PYTHONPATH", "")
        env.insert("PYTHONPATH", PACKAGE_PARENT + (os.pathsep + path if path else ""))
        for k, v in nxt.env.items():
            env.insert(k, str(v))
        self.proc.setProcessEnvironment(env)
        self.proc.setWorkingDirectory(os.path.expanduser("~"))

        self.proc.readyReadStandardOutput.connect(self._read)
        self.proc.finished.connect(self._finished)
        self.proc.errorOccurred.connect(self._error)

        self.line.emit(f'<b>▶ {html.escape(nxt.title)}</b>', f"▶ {nxt.title}")
        if nxt.program:
            self.proc.start(nxt.program[0], nxt.program[1:])
        else:
            self.proc.start(sys.executable, ["-u", "-m", "qobuz_gui.run", *nxt.args])

    # ---- process I/O ---------------------------------------------------------
    def _read(self):
        data = self.decoder.decode(bytes(self.proc.readAllStandardOutput()))
        self._handle(self.parser.feed(data))

    def _handle(self, events):
        for ev in events:
            if ev[0] == "line":
                _, html_text, text = ev
                if self.current and self.current.success_text and self.current.success_text in text:
                    self.current.saw_success = True
                if "401 Unauthorized" in text or "Auth Token missing" in text:
                    self.authProblem.emit(text.strip())
                if looks_blocked(text):
                    guard.trip("Qobuz says this account is blocked (USER_BLOCKED).")
                    self.stop_all()
                    self.blocked.emit(text.strip())
                self.line.emit(html_text, text)
            elif ev[0] == "progress":
                if self.current:
                    self.current.percent, self.current.label = ev[1], ev[2] or ""
                self.progress.emit(ev[1], ev[2])
            elif ev[0] == "prompt":
                self.asking = ev[1]
                self.prompt.emit(self.current, ev[1])

    def send(self, text):
        """Writes an answer to the running process (it is waiting on input())."""
        if self.proc and self.proc.state() == QProcess.Running:
            self._handle(self.parser.answered())
            self.line.emit(f'<i>&gt; {html.escape(text)}</i>', f"> {text}")
            self.proc.write((text + "\n").encode("utf-8"))
            self._close_prompt()

    def _close_prompt(self):
        if self.asking:
            self.asking = ""
            self.promptClosed.emit()

    def stop(self):
        if not self.proc or self.proc.state() != QProcess.Running:
            return
        self.current.status = "stopped"
        try:
            # SIGINT runs qobuz-dl's own handler, which removes partial files.
            os.kill(int(self.proc.processId()), signal.SIGINT)
        except (OSError, ValueError):
            self.proc.terminate()
        self._kill_timer.start()

    def stop_all(self):
        for j in self.jobs:
            if j.status == "queued":
                j.status = "stopped"
                self.jobChanged.emit(j)
        self.stop()

    def _force_kill(self):
        if self.proc and self.proc.state() == QProcess.Running:
            self.proc.kill()

    def _error(self, err):
        if err == QProcess.FailedToStart and self.current:
            self.line.emit(f'<span style="color:{theme.ERROR}">Could not start Python to run qobuz-dl.</span>',
                           "Could not start Python to run qobuz-dl.")

    def _finished(self, code, _status):
        self._kill_timer.stop()
        self._read()
        self._handle(self.parser.flush())
        job = self.current
        job.seconds = time.monotonic() - job.started if job.started else 0.0
        self._close_prompt()
        if job.status != "stopped":
            ok = code == 0 or (job.success_text and job.saw_success)
            job.status = "done" if ok else "failed"
        mark = {"done": "✔ Finished", "failed": f"✖ Failed (exit code {code})", "stopped": "■ Stopped"}[job.status]
        colour = {"done": theme.OK, "failed": theme.ERROR, "stopped": theme.WARN}[job.status]
        self.line.emit(f'<b style="color:{colour}">{mark}: {html.escape(job.title)}</b>', f"{mark}: {job.title}")
        self.line.emit("", "")
        self.progressIdle.emit()
        self.proc.deleteLater()
        self.proc = None
        self.current = None
        self.jobChanged.emit(job)
        self._start_next()
