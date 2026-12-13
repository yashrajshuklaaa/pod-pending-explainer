"""Why Is My Pod Pending? - translates scheduler failures into plain English."""
import os, re, json, time, logging, urllib.request
from collections import Counter
from datetime import datetime, timezone
from kubernetes import client, config
from prometheus_client import Gauge, Histogram, start_http_server

PENDING_AFTER = int(os.getenv("PENDING_AFTER_SECONDS", "20"))
SLO_SECONDS = int(os.getenv("SLO_SECONDS", "60"))
POLL = int(os.getenv("POLL_SECONDS", "5"))
WEBHOOK = os.getenv("WEBHOOK_URL", "")  # Slack or Discord incoming webhook
ANNOTATION = "explainer.platform/why-pending"

KINDS = ["insufficient_gpu", "insufficient_cpu", "insufficient_memory", "insufficient_other",
         "untolerated_taint", "node_selector_mismatch", "unbound_pvc", "other"]
PRIORITY = ["unbound_pvc", "insufficient_gpu", "insufficient_other", "untolerated_taint",
            "insufficient_cpu", "insufficient_memory", "node_selector_mismatch", "other"]

PENDING = Gauge("pending_pods_by_reason", "Pending pods by root reason", ["reason"])
OVER_SLO = Gauge("pending_pods_over_slo", "Pods pending longer than the scheduling SLO")
TTS = Histogram("time_to_schedule_seconds", "Pod creation to scheduled",
                buckets=(1, 5, 10, 30, 60, 120, 300, 600, 1800))
logging.basicConfig(level=logging.INFO, format="%(asctime)s %(message)s")
log = logging.getLogger("explainer")


def classify(text):
    m = re.match(r"Insufficient (\S+)", text)
    if m:
        res = m.group(1)
        if "gpu" in res: return "insufficient_gpu", res
        if res == "cpu": return "insufficient_cpu", res
        if res == "memory": return "insufficient_memory", res
        return "insufficient_other", res
    if "untolerated taint" in text:
        m = re.search(r"\{(.*?)\}", text)
        return "untolerated_taint", m.group(1) if m else ""
    if "node affinity" in text or "node selector" in text:
        return "node_selector_mismatch", ""
    return "other", text


def parse(msg):
    """'0/4 nodes are available: 2 Insufficient x, 1 node(s) had ...' -> [(count, kind, detail)]"""
    if re.search(r"persistentvolumeclaim|unbound immediate|persistent volumes? to bind", msg, re.I):
        m = re.search(r'persistentvolumeclaim "([^"]+)"', msg)
        return [(1, "unbound_pvc", m.group(1) if m else "")]
    if "available:" not in msg:
        return [(1, "other", msg)]
    body = re.split(r"\.\s*preemption:", msg.split("available:", 1)[1])[0].strip(" .")
    out = []
    for seg in re.split(r",\s*(?=\d+\s)", body):
        m = re.match(r"(\d+)\s+(.*)", seg.strip())
        if m:
            out.append((int(m.group(1)),) + classify(m.group(2)))
    return out or [(1, "other", msg)]


def pod_wants(pod, res):
    total = 0
    for c in pod.spec.containers:
        r = c.resources
        if r:
            total += int((r.limits or {}).get(res) or (r.requests or {}).get(res) or 0)
    return total


def node_free(v1, res):
    cap = {n.metadata.name: int((n.status.allocatable or {}).get(res, 0)) for n in v1.list_node().items}
    cap = {k: v for k, v in cap.items() if v > 0}
    free = dict(cap)
    for p in v1.list_pod_for_all_namespaces().items:
        if p.spec.node_name in free and p.status.phase in ("Pending", "Running"):
            free[p.spec.node_name] -= pod_wants(p, res)
    return cap, free


def describe(v1, pod, segs):
    lines = []
    for n, kind, d in sorted(segs, key=lambda s: PRIORITY.index(s[1])):
        if kind in ("insufficient_gpu", "insufficient_other"):
            cap, free = node_free(v1, d)
            if not cap:
                lines.append(f"No node in the cluster offers {d}. Is the device plugin installed?")
                continue
            want, tot = pod_wants(pod, d), sum(free.values())
            best, maxcap = max(free.values()), max(cap.values())
            s = (f"Your pod needs {want} x {d}. Cluster has {tot} free of {sum(cap.values())}; "
                 f"best single node has {best} free (pods can't span nodes).")
            if want > maxcap:
                s += f" No node can EVER fit this. Fix: request {maxcap} or fewer."
            elif best > 0:
                s += f" Fix: wait for running jobs to finish, or reduce the request to {best}."
            else:
                s += " Fix: wait for running jobs to free capacity."
            lines.append(s)
        elif kind in ("insufficient_cpu", "insufficient_memory"):
            lines.append(f"{n} node(s) lack free {d}. Fix: lower the {d} request or wait for capacity.")
        elif kind == "untolerated_taint":
            lines.append(f"{n} node(s) are reserved by taint {{{d}}}. Fix: add a matching toleration or target other nodes.")
        elif kind == "node_selector_mismatch":
            lines.append(f"{n} node(s) don't match your nodeSelector/affinity. Fix: check labels with `kubectl get nodes --show-labels`.")
        elif kind == "unbound_pvc":
            lines.append(f"Storage isn't ready (PVC {d or 'unbound'}). Fix: `kubectl get pvc -n {pod.metadata.namespace}` and create/bind it.")
        else:
            lines.append(f"Scheduler said: {d}")
    primary = sorted({s[1] for s in segs}, key=PRIORITY.index)[0]
    return primary, " | ".join(lines)


def notify(text):
    if not WEBHOOK:
        return
    data = json.dumps({"text": text, "content": text}).encode()
    req = urllib.request.Request(WEBHOOK, data=data, headers={"Content-Type": "application/json"})
    try:
        urllib.request.urlopen(req, timeout=5)
    except Exception as e:
        log.warning("webhook failed: %s", e)


def tick(v1, started, seen, notified):
    now, counts, over = datetime.now(timezone.utc), Counter(), 0
    for p in v1.list_pod_for_all_namespaces().items:
        uid = p.metadata.uid
        conds = {c.type: c for c in (p.status.conditions or [])}
        sched = conds.get("PodScheduled")
        if sched and sched.status == "True" and uid not in seen:
            seen.add(uid)
            t = sched.last_transition_time
            if t and t.timestamp() > started:
                TTS.observe(max((t - p.metadata.creation_timestamp).total_seconds(), 0))
            continue
        if p.status.phase != "Pending" or p.spec.node_name:
            continue
        age = (now - p.metadata.creation_timestamp).total_seconds()
        if age < PENDING_AFTER or not sched or sched.status != "False":
            continue
        kind, text = describe(v1, p, parse(sched.message or ""))
        counts[kind] += 1
        if age > SLO_SECONDS:
            over += 1
        if notified.get(uid) != kind:
            notified[uid] = kind
            ref = f"{p.metadata.namespace}/{p.metadata.name}"
            log.info("PENDING %s [%s] %s", ref, kind, text)
            try:
                v1.patch_namespaced_pod(p.metadata.name, p.metadata.namespace,
                                        {"metadata": {"annotations": {ANNOTATION: text}}})
            except Exception as e:
                log.warning("annotate failed: %s", e)
            notify(f":hourglass: {ref} pending ({kind}): {text}")
    for k in KINDS:
        PENDING.labels(k).set(counts.get(k, 0))
    OVER_SLO.set(over)


def main():
    try:
        config.load_incluster_config()
    except config.ConfigException:
        config.load_kube_config()
    v1 = client.CoreV1Api()
    start_http_server(8000)
    log.info("explainer started: pending_after=%ss slo=%ss", PENDING_AFTER, SLO_SECONDS)
    started, seen, notified = time.time(), set(), {}
    while True:
        try:
            tick(v1, started, seen, notified)
        except Exception:
            log.exception("tick failed")
        time.sleep(POLL)


if __name__ == "__main__":
    main()
