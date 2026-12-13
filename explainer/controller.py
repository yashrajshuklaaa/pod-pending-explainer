"""In-cluster controller: finds Pending pods, diagnoses them with diagnose(),
annotates the pod, optionally posts to a webhook, and exports Prometheus metrics."""
import json
import logging
import os
import time
import urllib.request
from datetime import datetime, timezone

from kubernetes import client, config
from kubernetes.client.exceptions import ApiException
from prometheus_client import Counter, start_http_server

from cli import storage_info
from contract import render_contract
from diagnose import PRIORITY, diagnose
from explainer import OVER_SLO, PENDING, TTS, parse   # metric objects live in explainer.py
from lifecycle import SchedulingTracker, summarize

PENDING_AFTER = int(os.getenv("PENDING_AFTER_SECONDS", "20"))
SLO_SECONDS = int(os.getenv("SLO_SECONDS", "60"))
POLL = int(os.getenv("POLL_SECONDS", "5"))
WEBHOOK = os.getenv("WEBHOOK_URL", "")
ANNOTATION = "explainer.platform/why-pending"
ALL_KINDS = PRIORITY + ["no_blocker_found"]

MISMATCH = Counter("diagnosis_crosscheck_mismatch_total",
                   "Pods where the scheduler reported a reason the engine could not reproduce")
log = logging.getLogger("controller")


def notify(text):
    if not WEBHOOK:
        return
    data = json.dumps({"text": text, "content": text}).encode()
    req = urllib.request.Request(WEBHOOK, data=data, headers={"Content-Type": "application/json"})
    try:
        urllib.request.urlopen(req, timeout=5)
    except Exception as e:
        log.warning("webhook failed: %s", e)


class State:
    def __init__(self):
        self.tracker = SchedulingTracker(started_at=time.time())
        self.notified = {}   # pod uid -> last primary kind we announced


def tick(v1, storage, st):
    pods = v1.list_pod_for_all_namespaces().items
    now = datetime.now(timezone.utc)
    live = {p.metadata.uid for p in pods}

    for secs in st.tracker.observe(pods):
        TTS.observe(secs)
    st.tracker.forget(live)
    st.notified = {u: k for u, k in st.notified.items() if u in live}

    candidates = []
    for p in pods:
        if p.status.phase != "Pending" or p.spec.node_name:
            continue
        cond = next((c for c in (p.status.conditions or []) if c.type == "PodScheduled"), None)
        if not cond or cond.status != "False":
            continue
        age = (now - p.metadata.creation_timestamp).total_seconds()
        if age >= PENDING_AFTER:
            candidates.append((p, cond, age))

    items = []
    if candidates:
        nodes = v1.list_node().items
        wffc = storage_info(storage)
        pvc_cache = {}
        for p, cond, age in candidates:
            ns = p.metadata.namespace
            if ns not in pvc_cache:
                try:
                    pvc_cache[ns] = {c.metadata.name: c for c in v1.list_namespaced_persistent_volume_claim(ns).items}
                except ApiException as e:
                    log.warning("cannot list PVCs in %s (%s): skipping its pods", ns, e.status)
                    pvc_cache[ns] = None
            if pvc_cache[ns] is None:
                continue
            sched = {k for _, k, _ in parse(cond.message)} if cond.message else None
            d = diagnose(p, nodes, pods, pvcs=pvc_cache[ns], wffc_classes=wffc, scheduler_kinds=sched)
            kind = d.primary or "no_blocker_found"
            text = render_contract(d)
            items.append((kind, age))
            uid = p.metadata.uid
            if d.agrees is False and st.notified.get(uid) != kind:
                MISMATCH.inc()
            if st.notified.get(uid) != kind:
                st.notified[uid] = kind
                ref = f"{ns}/{p.metadata.name}"
                log.info("PENDING %s [%s] %s", ref, kind, d.explanation.replace("\n", " | "))
                notify(f":hourglass: {text}")
            if (p.metadata.annotations or {}).get(ANNOTATION) != text:
                try:
                    v1.patch_namespaced_pod(p.metadata.name, ns,
                                            {"metadata": {"annotations": {ANNOTATION: text}}})
                except ApiException as e:
                    log.warning("annotate %s/%s failed: %s", ns, p.metadata.name, e.status)

    counts, over = summarize(items, SLO_SECONDS)
    for k in ALL_KINDS:
        PENDING.labels(k).set(counts.get(k, 0))
    OVER_SLO.set(over)


def main():
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(message)s")
    try:
        config.load_incluster_config()
    except config.ConfigException:
        config.load_kube_config()
    v1, storage = client.CoreV1Api(), client.StorageV1Api()
    start_http_server(8000)
    st = State()
    log.info("controller started: pending_after=%ss slo=%ss lookback=%ss", PENDING_AFTER, SLO_SECONDS,
             st.tracker.lookback)
    while True:
        try:
            tick(v1, storage, st)
        except Exception:
            log.exception("tick failed")
        time.sleep(POLL)


if __name__ == "__main__":
    main()
