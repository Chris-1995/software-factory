import io
import threading

from software_factory.config import Config
from software_factory.slots import SlotLimiter


def test_third_run_waits_and_reports_busy_slots(tmp_path):
    out = io.StringIO()
    first = SlotLimiter(tmp_path, "run-1", limit=2, poll_seconds=0.02, stream=out)
    second = SlotLimiter(tmp_path, "run-2", limit=2, poll_seconds=0.02, stream=out)
    first.__enter__()
    second.__enter__()
    acquired = threading.Event()

    def third():
        with SlotLimiter(tmp_path, "run-3", limit=2, poll_seconds=0.02, stream=out):
            acquired.set()

    thread = threading.Thread(target=third)
    thread.start()
    try:
        assert not acquired.wait(0.2)
        text = out.getvalue()
        assert "waiting for a free factory slot (2/2 busy)" in text
        assert "run-1" in text and "run-2" in text
        assert "run-3 waits here" in text

        first.__exit__(None, None, None)
        assert acquired.wait(2)
        thread.join(2)
        assert not thread.is_alive()
        assert "slot 1 free; starting run-3" in out.getvalue()
    finally:
        if thread.is_alive():
            first.__exit__(None, None, None)
            thread.join(2)
        second.__exit__(None, None, None)
        if first.slot is not None:
            first.__exit__(None, None, None)


def test_free_slot_starts_without_waiting_message(tmp_path):
    out = io.StringIO()
    with SlotLimiter(tmp_path, "run-1", limit=2, stream=out) as limiter:
        assert limiter.slot == 1
    assert out.getvalue() == ""


def test_released_slot_can_be_reused(tmp_path):
    with SlotLimiter(tmp_path, "run-1", limit=1, poll_seconds=0.02) as first:
        assert first.slot == 1
    with SlotLimiter(tmp_path, "run-2", limit=1, poll_seconds=0.02) as second:
        assert second.slot == 1


def test_max_parallel_defaults_to_two():
    assert Config(raw={"run": {}}).max_parallel == 2
    assert Config(raw={"run": {"max_parallel": 3}}).max_parallel == 3


def test_second_process_for_the_same_thread_waits(tmp_path):
    out = io.StringIO()
    first = SlotLimiter(tmp_path, "run-1", limit=2, poll_seconds=0.02, stream=out)
    first.__enter__()
    acquired = threading.Event()

    def second():
        with SlotLimiter(tmp_path, "run-1", limit=2, poll_seconds=0.02, stream=out):
            acquired.set()

    thread = threading.Thread(target=second)
    thread.start()
    try:
        assert not acquired.wait(0.2)
        assert "run-1 is already running" in out.getvalue()
        first.__exit__(None, None, None)
        assert acquired.wait(2)
        thread.join(2)
        assert not thread.is_alive()
    finally:
        if thread.is_alive():
            first.__exit__(None, None, None)
            thread.join(2)
        if first.slot is not None:
            first.__exit__(None, None, None)
