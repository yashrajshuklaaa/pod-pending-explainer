"""Pure diagnosis engine for Pending pods. No cluster calls, no I/O.

It recomputes, per node, why a pod cannot be placed (taints, selectors/affinity,
resource requests vs allocatable, cordon) plus storage problems, from API objects.
The scheduler's message is only used as a CROSS-CHECK, never as the source of truth.
Works on kubernetes-client objects or anything with the same attributes.
"""
import re
from collections import Counter, defaultdict
from dataclasses import dataclass, field, asdict
from typing import Optional

_SUFFIX = {"n": 1e-9, "u": 1e-6, "m": 1e-3, "k": 1e3, "K": 1e3, "M": 1e6, "G": 1e9, "T": 1e12,
           "P": 1e15, "E": 1e18, "Ki": 2**10, "Mi": 2**20, "Gi": 2**30, "Ti": 2**40,
           "Pi": 2**50, "Ei": 2**60}

PRIORITY = ["pvc_not_found", "pvc_unbound", "insufficient_gpu", "insufficient_other",
            "untolerated_taint", "insufficient_cpu", "insufficient_memory",
            "node_selector_mismatch", "node_unschedulable"]
# the older explainer.parse() uses one storage kind; map it to ours for the cross-check
SCHED_TO_OWN = {"unbound_pvc": {"pvc_not_found", "pvc_unbound"}}
TERMINAL = ("Succeeded", "Failed")
EPS = 1e-9


def qty(v):
    """Kubernetes quantity ('500m', '1Gi', '2', '1e3') -> float."""
    if v is None:
        return 0.0
    s = str(v).strip()
    try:
        return float(s)
    except ValueError:
        pass
    m = re.fullmatch(r"([0-9.]+)([A-Za-z]+)", s)
    if not m or m.group(2) not in _SUFFIX:
        raise ValueError(f"unparseable quantity: {v!r}")
    return float(m.group(1)) * _SUFFIX[m.group(2)]


def _fmt(res, v):
    if res == "cpu":
        return f"{v * 1000:.0f}m"
    if res in ("memory", "ephemeral-storage"):
        return f"{v / 2**20:.0f}Mi"
    return f"{v:g}"


def _kind_for_resource(res):
    if res == "cpu":
        return "insufficient_cpu"
    if res == "memory":
        return "insufficient_memory"
    if "gpu" in res:
        return "insufficient_gpu"
    return "insufficient_other"


# ---------- pod requests ----------
def pod_request(pod, res):
    """Effective request: max(sum(containers), max(initContainers)); requests default to limits."""
    def one(c):
        r = c.resources
        if not r:
            return 0.0
        v = (r.requests or {}).get(res)
        if v is None:
            v = (r.limits or {}).get(res)
        return qty(v)
    main = sum(one(c) for c in (pod.spec.containers or []))
    init = max([one(c) for c in (pod.spec.init_containers or [])] or [0.0])
    return max(main, init)


def requested_resources(pod):
    names = set()
    for c in (pod.spec.containers or []) + (pod.spec.init_containers or []):
        r = c.resources
        if r:
            names |= set(r.requests or {}) | set(r.limits or {})
    return {n for n in names if pod_request(pod, n) > 0}


# ---------- taints / tolerations ----------
def tolerates(tol, taint):
    if tol.effect and tol.effect != taint.effect:
        return False
    op = tol.operator or "Equal"
    if not tol.key:
        return op == "Exists"
    if tol.key != taint.key:
        return False
    if op == "Exists":
        return True
    return (tol.value or "") == (taint.value or "")


def untolerated_taints(pod, node):
    tols = pod.spec.tolerations or []
    return [t for t in (node.spec.taints or [])
            if t.effect in ("NoSchedule", "NoExecute") and not any(tolerates(x, t) for x in tols)]


# ---------- selectors / affinity ----------
def _expr_ok(labels, key, op, values):
    values = values or []
    if op == "In":
        return key in labels and labels[key] in values
    if op == "NotIn":
        return key not in labels or labels[key] not in values
    if op == "Exists":
        return key in labels
    if op == "DoesNotExist":
        return key not in labels
    if op in ("Gt", "Lt"):
        try:
            a, b = int(labels[key]), int(values[0])
        except (KeyError, ValueError, IndexError):
            return False
        return a > b if op == "Gt" else a < b
    return False


def selector_mismatch(pod, node):
    """Return a short description of what doesn't match, or None."""
    labels = node.metadata.labels or {}
    for k, v in (pod.spec.node_selector or {}).items():
        if labels.get(k) != v:
            return f"nodeSelector {k}={v}"
    aff = pod.spec.affinity.node_affinity if pod.spec.affinity else None
    req = aff.required_during_scheduling_ignored_during_execution if aff else None
    if req and req.node_selector_terms:
        def term_ok(t):
            if not (t.match_expressions or t.match_fields):
                return False  # an empty term matches nothing
            for e in t.match_expressions or []:
                if not _expr_ok(labels, e.key, e.operator, e.values):
                    return False
            for f in t.match_fields or []:
                if f.key != "metadata.name" or not _expr_ok(
                        {"metadata.name": node.metadata.name}, f.key, f.operator, f.values):
                    return False
            return True
        if not any(term_ok(t) for t in req.node_selector_terms):
            return "required nodeAffinity"
    return None


def node_free(node, pods_on_node, res):
    alloc = qty((node.status.allocatable or {}).get(res))
    return alloc - sum(pod_request(p, res) for p in pods_on_node)


# ---------- result types ----------
@dataclass
class NodeVerdict:
    node: str
    blockers: list = field(default_factory=list)  # [(kind, detail)]

    @property
    def fits(self):
        return not self.blockers


@dataclass
class Diagnosis:
    pod: str
    primary: Optional[str] = None
    kinds: dict = field(default_factory=dict)       # kind -> number of nodes (storage: 1 per claim)
    nodes: list = field(default_factory=list)       # [NodeVerdict]
    storage: list = field(default_factory=list)     # [(kind, claim)]
    feasible: list = field(default_factory=list)    # node names that pass every check
    lines: list = field(default_factory=list)
    scheduler_kinds: Optional[list] = None
    agrees: Optional[bool] = None                   # None = no cross-check possible

    @property
    def explanation(self):
        return "\n".join(self.lines)

    def to_dict(self):
        x = asdict(self)
        x["explanation"] = self.explanation
        for out, v in zip(x["nodes"], self.nodes):
            out["fits"] = v.fits
        return x


# ---------- the engine ----------
def diagnose(pod, nodes, pods, pvcs=None, wffc_classes=(), scheduler_kinds=None):
    """pvcs: {claim_name: PVC} in the pod's namespace.
    wffc_classes: StorageClass names with WaitForFirstConsumer (None = default class);
                  a Pending PVC on those is normal, not a blocker.
    scheduler_kinds: kinds parsed from the scheduler message, for the cross-check."""
    pvcs = pvcs or {}
    ns = pod.metadata.namespace
    d = Diagnosis(pod=f"{ns}/{pod.metadata.name}")

    by_node = defaultdict(list)
    for p in pods:
        if p.spec.node_name and p.status.phase not in TERMINAL and p.metadata.uid != pod.metadata.uid:
            by_node[p.spec.node_name].append(p)

    wanted = sorted(requested_resources(pod))
    free = {r: {n.metadata.name: node_free(n, by_node.get(n.metadata.name, []), r) for n in nodes} for r in wanted}
    alloc = {r: [qty((n.status.allocatable or {}).get(r)) for n in nodes] for r in wanted}
    stats = {r: {"need": pod_request(pod, r),
                 "best_free": max([max(f, 0) for f in free[r].values()] or [0]),
                 "total_free": sum(max(f, 0) for f in free[r].values()),
                 "max_alloc": max(alloc[r] or [0])} for r in wanted}

    details = defaultdict(set)
    short = Counter()
    for n in nodes:
        name, bl = n.metadata.name, []
        if n.spec.unschedulable:
            bl.append(("node_unschedulable", "cordoned"))
        sel = selector_mismatch(pod, n)
        if sel:
            bl.append(("node_selector_mismatch", sel))
        for t in untolerated_taints(pod, n):
            bl.append(("untolerated_taint", f"{t.key}={t.value or ''}:{t.effect}"))
        for r in wanted:
            if free[r][name] < stats[r]["need"] - EPS:
                bl.append((_kind_for_resource(r), r))
                short[r] += 1
        for k, x in bl:
            details[k].add(x)
        d.nodes.append(NodeVerdict(name, bl))
        if not bl:
            d.feasible.append(name)

    for v in pod.spec.volumes or []:
        c = v.persistent_volume_claim
        if not c:
            continue
        pvc = pvcs.get(c.claim_name)
        if pvc is None:
            d.storage.append(("pvc_not_found", c.claim_name))
        elif (pvc.status.phase or "") != "Bound" and pvc.spec.storage_class_name not in wffc_classes:
            d.storage.append(("pvc_unbound", c.claim_name))

    kinds = Counter()
    for v in d.nodes:
        for k in {b[0] for b in v.blockers}:
            kinds[k] += 1
    for k, _ in d.storage:
        kinds[k] += 1
    d.kinds = dict(kinds)
    d.primary = next((k for k in PRIORITY if k in kinds), None)

    total = len(nodes)
    for kind in PRIORITY:
        if kind not in kinds:
            continue
        if kind == "pvc_not_found":
            for k, c in d.storage:
                if k == kind:
                    d.lines.append(f"PVC '{c}' does not exist in namespace {ns}. Fix: create it, or correct claimName in the pod spec.")
        elif kind == "pvc_unbound":
            for k, c in d.storage:
                if k == kind:
                    d.lines.append(f"PVC '{c}' exists but is not Bound. Fix: run `kubectl describe pvc {c} -n {ns}` and check the StorageClass and available PersistentVolumes.")
        elif kind.startswith("insufficient_"):
            for r in sorted(short):
                if _kind_for_resource(r) != kind:
                    continue
                st = stats[r]
                s = (f"{short[r]}/{total} node(s) lack free {r}: pod needs {_fmt(r, st['need'])}, "
                     f"best node has {_fmt(r, st['best_free'])} free "
                     f"({_fmt(r, st['total_free'])} free across the cluster, largest node offers {_fmt(r, st['max_alloc'])}).")
                if st["need"] > st["max_alloc"] + EPS:
                    s += " No node can ever fit this request. Fix: reduce it or add bigger nodes."
                elif st["best_free"] > 0:
                    s += f" Fix: reduce the request to {_fmt(r, st['best_free'])} or wait for running pods to finish."
                else:
                    s += " Fix: wait for running pods to finish or add capacity."
                d.lines.append(s)
        elif kind == "untolerated_taint":
            d.lines.append(f"{kinds[kind]} node(s) are reserved by taint(s) {', '.join(sorted(details[kind]))}. "
                           "Fix: add a matching toleration to the pod, or target other nodes.")
        elif kind == "node_selector_mismatch":
            d.lines.append(f"{kinds[kind]} node(s) don't match the pod's {', '.join(sorted(details[kind]))}. "
                           "Fix: compare with `kubectl get nodes --show-labels`.")
        elif kind == "node_unschedulable":
            d.lines.append(f"{kinds[kind]} node(s) are cordoned. Fix: `kubectl uncordon <node>` if maintenance is over.")

    if not nodes:
        d.lines.append("No nodes visible to this account.")
    elif d.feasible and (d.primary is None or d.primary.startswith("pvc_")):
        if d.primary is None:
            d.lines.append(f"{len(d.feasible)} node(s) pass every check I run (taints, selectors, requests). "
                           "If the pod is still Pending, the scheduler may not have run yet, or something I don't model "
                           "blocks it (scheduling gates, quota, topology spread, inter-pod affinity).")
        else:
            d.lines.append(f"{len(d.feasible)} node(s) pass the node-level checks, so storage is what blocks this pod.")

    if scheduler_kinds is not None:
        d.scheduler_kinds = sorted(scheduler_kinds)
        sk = set(scheduler_kinds) - {"other"}
        if sk:
            own = set(kinds)
            missing = sorted(k for k in sk if not (SCHED_TO_OWN.get(k, {k}) & own))
            d.agrees = not missing
            if missing:
                d.lines.append(f"CROSS-CHECK MISMATCH: the scheduler reports {', '.join(missing)} that I could not reproduce "
                               "from API objects (possible: other schedulers, device plugins/DRA, nominated pods). Treat this verdict with care.")
            else:
                d.lines.append("Cross-check: the scheduler's reasons match this analysis.")
    return d


def render_text(d):
    out = [f"Pod {d.pod}: {d.primary or 'no node-level blocker found'}", ""]
    out += [f"  - {l}" for l in d.lines]
    if d.nodes:
        out += ["", "Per node:"]
        out += [f"  {v.node}: " + ("OK" if v.fits else "; ".join(f"{k} ({x})" for k, x in v.blockers)) for v in d.nodes]
    return "\n".join(out)
