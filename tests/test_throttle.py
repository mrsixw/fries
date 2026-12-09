"""Tests for fries.osm.throttle."""

import threading

import pytest

INTERVAL_SECONDS = 1.0
THREAD_COUNT = 8


def test_first_call_does_not_wait(fake_clock, make_throttle):
    make_throttle(INTERVAL_SECONDS).wait()
    assert fake_clock.sleeps == []


def test_second_call_waits_for_the_remainder_of_the_interval(fake_clock, make_throttle):
    throttle = make_throttle(INTERVAL_SECONDS)
    throttle.wait()
    fake_clock.now += INTERVAL_SECONDS / 2
    throttle.wait()
    assert fake_clock.sleeps == [pytest.approx(INTERVAL_SECONDS / 2)]


def test_threads_start_at_least_one_interval_apart(fake_clock, make_throttle):
    throttle = make_throttle(INTERVAL_SECONDS)
    starts: list[float] = []
    starts_lock = threading.Lock()
    barrier = threading.Barrier(THREAD_COUNT)

    def request() -> None:
        barrier.wait()  # release every thread at once
        throttle.wait()
        with starts_lock:
            starts.append(fake_clock.clock())

    threads = [threading.Thread(target=request) for _ in range(THREAD_COUNT)]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join()

    ordered = sorted(starts)
    assert len(ordered) == THREAD_COUNT
    gaps = [
        later - earlier for earlier, later in zip(ordered, ordered[1:], strict=False)
    ]
    assert all(gap >= INTERVAL_SECONDS - 1e-9 for gap in gaps)
