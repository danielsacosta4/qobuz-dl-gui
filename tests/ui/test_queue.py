import sys

from qobuz_gui import prefs
from qobuz_gui.jobs import Job

from .conftest import settle, wait_for


def titles(win, status=None):
    return win.activity.queue.titles(status)


def headings(win):
    return [label for label, _count in win.activity.queue.headings()]


def quick(title):
    """A job that runs a do-nothing command instead of qobuz-dl."""
    return Job(title, [], program=[sys.executable, "-c", "pass"])


def download(title):
    return Job(title, ["dl", f"https://play.qobuz.com/album/{title}", "-q", "27"])


def test_pause_holds_the_queue_and_resume_runs_it(make_window):
    win, _q = make_window()
    panel, runner = win.activity, win.runner
    panel.btn_pause.setChecked(True)
    assert runner.paused
    for name in ("one", "two"):
        runner.enqueue(quick(name))
    settle(0.3)
    assert not runner.busy() and len(runner.pending()) == 2          # nothing started
    assert panel.summary.text() == "Paused, 2 waiting" and headings(win) == ["Waiting, paused"]
    assert win.mini.btn_pause.isChecked() and win.mini.btn_pause.text() == "Resume"   # the short list agrees
    panel.btn_pause.setChecked(False)
    assert wait_for(lambda: not runner.busy() and not runner.pending(), 15)
    assert [j.status for j in runner.jobs] == ["done", "done"] and headings(win) == ["Finished"]
    assert panel.summary.text() == "" and not win.mini.btn_pause.isChecked()


def test_the_list_is_grouped_by_what_happened(make_window):
    win, _q = make_window()
    panel, runner = win.activity, win.runner
    runner.set_paused(True)
    a, b, c, d = [runner.enqueue(download(n)) for n in ("Band — Broken", "Band — Waiting", "Band — Done", "Stopped")]
    a.status, c.status, d.status = "failed", "done", "stopped"
    c.seconds = 75
    for job in (a, c, d):
        runner.jobChanged.emit(job)
    assert panel.queue.headings() == [("Failed", 1), ("Waiting, paused", 1), ("Stopped", 1), ("Finished", 1)]
    assert titles(win) == ["Band — Broken", "Band — Waiting", "Stopped", "Band — Done"]
    assert win.mini.queue.titles() == titles(win)                     # the short list beside Find shows the same

    assert panel.btn_clear.isEnabled() and not panel.btn_remove.isEnabled()   # nothing is selected yet
    panel.queue.select(b)
    assert panel.btn_remove.isEnabled() and not panel.btn_retry.isEnabled()
    panel.btn_remove.click()                                          # a waiting download is cancelled and gone
    assert b not in runner.jobs and runner.pending() == [] and prefs.get_json(prefs.SAVED_QUEUE) == []
    panel.btn_clear.click()
    assert runner.jobs == [] and titles(win) == [] and not panel.btn_clear.isEnabled()


def test_waiting_jobs_can_be_reordered_and_the_saved_queue_follows(make_window):
    win, _q = make_window()
    panel, runner = win.activity, win.runner
    runner.set_paused(True)
    jobs = [runner.enqueue(download(n)) for n in ("a", "b", "c")]
    assert titles(win) == ["a", "b", "c"]

    panel.queue.select(jobs[2])
    assert panel.btn_up.isEnabled() and not panel.btn_down.isEnabled()
    panel.btn_up.click()
    assert titles(win) == ["a", "c", "b"] and [j.title for j in runner.pending()] == ["a", "c", "b"]
    assert panel.queue.current_job() is jobs[2]                       # the selection follows the job
    panel.btn_up.click()
    assert titles(win) == ["c", "a", "b"] and not panel.btn_up.isEnabled()
    assert [j["title"] for j in prefs.get_json(prefs.SAVED_QUEUE)] == ["c", "a", "b"]   # survives a restart
    assert runner.move(jobs[2], -1) is False and runner.move(jobs[1], 1) is False        # already at the ends


def test_retry_queues_a_failed_download_again(make_window):
    win, _q = make_window()
    panel, runner = win.activity, win.runner
    runner.set_paused(True)
    failed = runner.enqueue(download("broken"))
    failed.status = "failed"
    runner.jobChanged.emit(failed)
    panel.queue.select(failed)
    assert panel.btn_retry.isEnabled() and not panel.btn_up.isEnabled()
    panel.btn_retry.click()
    assert [j.status for j in runner.jobs] == ["failed", "queued"]
    again = runner.jobs[1]
    assert again is not failed and again.title == "broken" and again.args == failed.args
    assert panel.queue.current_job() is again and titles(win, "queued") == ["broken"]

    assert runner.retry(again) is None                                # only failed or stopped jobs
    update = runner.enqueue(quick("an update"))
    update.status = "failed"
    assert runner.retry(update) is None                               # not downloads: never retried from here


def test_a_question_from_the_downloader_is_answered_under_the_log(make_window):
    win, _q = make_window()
    panel, runner = win.activity, win.runner
    panel.set_log_hidden(True)
    code = "a = input('Track 4 already exists. Download it again? [y/N] '); print('answer was', a)"
    job = runner.enqueue(Job("Band — Album", [], program=[sys.executable, "-u", "-c", code]))
    assert wait_for(lambda: bool(runner.asking), 15)
    settle(0.1)
    assert win.current_page() == "download"                           # wherever you were, the question is in front
    assert panel.btn_yes.isVisible() and panel.btn_no.isVisible() and not panel.log_hidden()
    assert "waiting for your answer" in panel.ask_label.text() and "Download it again?" in panel.ask_label.text()
    panel.btn_yes.click()
    assert wait_for(lambda: job.status == "done", 15)
    settle(0.1)
    assert "answer was y" in panel.log.toPlainText()
    assert runner.asking == "" and not panel.ask.isVisible() and job.seconds > 0


def test_a_job_started_from_a_form_shows_the_downloads_list(make_window):
    win, _q = make_window()
    win.runner.set_paused(True)
    win.go_page("sync")
    win.runner.enqueue(download("Sync playlist"))
    settle(0.1)
    assert win.current_page() == "download"
    win.go_page("library")                                            # but a download queued elsewhere leaves you there
    win.runner.enqueue(download("another"))
    settle(0.1)
    assert win.current_page() == "library"


def test_the_short_queue_sits_beside_find_while_something_is_listed(make_window):
    win, _q = make_window()
    win.resize(1900, 900)
    settle(0.1)
    assert win.current_page() == "search" and not win.mini.isVisible()     # nothing queued: no panel
    win.runner.set_paused(True)
    win.runner.enqueue(download("Band — Album"))
    settle(0.1)
    assert win.mini.isVisible() and win.mini.queue.titles() == ["Band — Album"]
    win.mini.btn_open.click()
    settle(0.1)
    assert win.current_page() == "download" and not win.mini.isVisible()
    win.go_page("search")
    win.resize(win.minimumSizeHint().width(), 900)                    # a window with no room keeps the results whole
    settle(0.1)
    assert not win.mini.isVisible()


def test_hiding_the_log_is_remembered(make_window):
    win, _q = make_window()
    win.go_page("download")
    panel = win.activity
    assert not panel.log_hidden() and panel.btn_hide_log.text() == "Hide log"
    panel.btn_hide_log.click()
    assert panel.log_hidden() and panel.btn_hide_log.text() == "Show log" and not panel.btn_copy.isVisible()
    win2, _q2 = make_window()
    assert win2.activity.log_hidden()


def test_the_add_links_panel_says_which_options_are_on(make_window):
    win, _q = make_window()
    panel = win.download
    win.go_page("download")
    assert not panel.more.isVisible() and panel.btn_more.text() == "More…"
    assert "1 track at once (Safe mode)" in panel.options_note.text()        # Safe mode is on by default
    panel.btn_more.click()
    assert panel.more.isVisible() and panel.btn_more.text() == "Fewer" and not panel.options_note.isVisible()
    panel.no_lyrics.setChecked(True)
    panel.types["live"].setChecked(False)
    panel.btn_more.click()
    note = panel.options_note.text()
    assert panel.options_note.isVisible() and "no lyrics" in note and "from artist links, no live" in note
    assert "--no-lyrics" in panel.build_args()
