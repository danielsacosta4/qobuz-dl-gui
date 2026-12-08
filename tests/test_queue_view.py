import pytest

pytest.importorskip("PySide6")

from qobuz_gui.jobs import Job                                       # noqa: E402
from qobuz_gui.queue_view import clock, grouped, quality_of, split_title   # noqa: E402


def test_titles_split_into_album_and_artist():
    assert split_title("Massive Attack — Mezzanine") == ("Mezzanine", "Massive Attack")
    assert split_title("Album 0060254734657") == ("Album 0060254734657", "")
    assert split_title("A — B — C") == ("B — C", "A")
    assert split_title(" — Untitled") == (" — Untitled", "")


def test_quality_is_read_from_what_the_download_asked_for():
    assert quality_of(Job("x", ["dl", "url", "-q", "27", "-d", "/music"])) == "24-bit, highest"
    assert quality_of(Job("x", ["dl", "url", "-q", "6"])) == "16-bit CD"
    assert quality_of(Job("x", ["lyrics", "/music"])) == ""
    assert quality_of(Job("x", ["dl", "url", "-q"])) == ""                     # a cut-off command: no guess
    assert quality_of(Job("update", ["-q", "27"], program=["pip", "install"])) == ""


def test_groups_come_in_a_fixed_order_and_skip_the_empty_ones():
    jobs = [Job(str(n), []) for n in range(5)]
    for job, status in zip(jobs, ("done", "queued", "failed", "queued", "running")):
        job.status = status
    out = grouped(jobs)
    assert [(label, [j.title for j in members]) for _key, label, members in out] == [
        ("Failed", ["2"]), ("Downloading", ["4"]), ("Waiting", ["1", "3"]), ("Finished", ["0"])]
    assert grouped([]) == []


def test_clock():
    assert clock(75) == "1:15" and clock(3725) == "1:02:05" and clock(0) == "0:00"
