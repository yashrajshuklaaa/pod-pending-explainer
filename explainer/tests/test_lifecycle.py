from datetime import datetime, timedelta, timezone
from types import SimpleNamespace as NS
from lifecycle import SchedulingTracker, summarize

T0 = datetime(2026, 1, 1, 12, 0, 0, tzinfo=timezone.utc)


def pod(uid, created, scheduled=None, status="True"):
    conds = []
    if scheduled is not None or status == "False":
        conds = [NS(type="PodScheduled", status=status, last_transition_time=scheduled)]
    return NS(metadata=NS(uid=uid, creation_timestamp=created), status=NS(conditions=conds))


def test_duration_is_scheduled_minus_created():
    tr = SchedulingTracker(started_at=T0.timestamp())
    assert tr.observe([pod("a", T0, T0 + timedelta(seconds=7))]) == [7.0]


def test_each_pod_counted_once():
    tr = SchedulingTracker(started_at=T0.timestamp())
    p = pod("a", T0, T0 + timedelta(seconds=7))
    assert tr.observe([p]) == [7.0]
    assert tr.observe([p]) == []


def test_unscheduled_pod_not_counted_yet():
    tr = SchedulingTracker(started_at=T0.timestamp())
    assert tr.observe([pod("a", T0, None, status="False")]) == []
    # and is counted later, once it schedules
    assert tr.observe([pod("a", T0, T0 + timedelta(seconds=90))]) == [90.0]


def test_pods_scheduled_long_before_start_are_ignored():
    tr = SchedulingTracker(started_at=(T0 + timedelta(hours=1)).timestamp())
    assert tr.observe([pod("old", T0, T0 + timedelta(seconds=10))]) == []
    assert "old" in tr.seen          # remembered, so never counted later either


def test_pod_scheduled_while_controller_was_down_is_recovered():
    # controller (re)starts 100s after the pod was scheduled: inside the 600s lookback
    tr = SchedulingTracker(started_at=(T0 + timedelta(seconds=150)).timestamp())
    assert tr.observe([pod("a", T0 + timedelta(seconds=40), T0 + timedelta(seconds=50))]) == [10.0]


def test_clock_skew_never_gives_negative_duration():
    tr = SchedulingTracker(started_at=T0.timestamp())
    assert tr.observe([pod("a", T0 + timedelta(seconds=5), T0)]) == [0.0]


def test_forget_drops_deleted_pods():
    tr = SchedulingTracker(started_at=T0.timestamp())
    tr.observe([pod("a", T0, T0), pod("b", T0, T0)])
    tr.forget({"a"})
    assert tr.seen == {"a"}


def test_summarize_counts_and_slo():
    counts, over = summarize([("insufficient_gpu", 100), ("insufficient_gpu", 10), ("pvc_not_found", 70)], 60)
    assert counts == {"insufficient_gpu": 2, "pvc_not_found": 1}
    assert over == 2
