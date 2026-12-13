"""Pure, testable pieces of the controller's metric logic.

SLO definition (documented, so it can be challenged):
  start = pod.metadata.creationTimestamp
  end   = PodScheduled condition lastTransitionTime (status True)
  excluded: pods deleted before scheduling, pods scheduled longer ago than the lookback at startup.
Because both timestamps live on the Pod, a restart loses nothing inside the lookback window.
"""
from collections import Counter

LOOKBACK_SECONDS = 600


class SchedulingTracker:
    def __init__(self, started_at, lookback=LOOKBACK_SECONDS):
        self.started_at = started_at      # epoch seconds when the controller started
        self.lookback = lookback
        self.seen = set()

    def observe(self, pods):
        """Return scheduling durations (seconds) for pods not yet counted."""
        out = []
        for p in pods:
            uid = p.metadata.uid
            if uid in self.seen:
                continue
            cond = next((c for c in (p.status.conditions or []) if c.type == "PodScheduled"), None)
            if not cond or cond.status != "True" or not cond.last_transition_time:
                continue
            self.seen.add(uid)
            t = cond.last_transition_time.timestamp()
            if t < self.started_at - self.lookback:
                continue                  # scheduled long before we started: not ours to count
            out.append(max(t - p.metadata.creation_timestamp.timestamp(), 0.0))
        return out

    def forget(self, live_uids):
        self.seen &= set(live_uids)


def summarize(items, slo_seconds):
    """items: [(kind, age_seconds)] for pending pods -> (Counter by kind, number older than SLO)."""
    counts = Counter(k for k, _ in items)
    return counts, sum(1 for _, age in items if age > slo_seconds)
