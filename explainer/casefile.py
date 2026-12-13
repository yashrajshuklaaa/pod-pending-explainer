"""Load a case folder and run the engine on it.

  cases/<name>/snapshot.json   {"pod": {...}, "nodes": [...], "pods": [...], "pvcs": [...], "wffc_classes": [...]}
                               (plain `kubectl get -o json` shapes, camelCase)
  cases/<name>/event.txt       the scheduler's FailedScheduling message (optional)
  cases/<name>/expected.json   {"reason": ..., "fix_contains": ..., "agrees": ..., "confidence": "high"}
"""
import json
import pathlib
import re
import sys
from types import SimpleNamespace

from contract import contract_fields, render_contract
from diagnose import diagnose, render_text
from explainer import parse

# Fields whose value is a free-form map: keep as a plain dict, don't rename keys.
MAP_FIELDS = {"labels", "annotations", "requests", "limits", "allocatable", "capacity", "node_selector"}


class Obj:
    """Attribute access like the kubernetes client models; missing attributes are None."""
    def __init__(self, d):
        self.__dict__.update(d)

    def __getattr__(self, name):
        if name.startswith("__"):
            raise AttributeError(name)
        return None


def snake(k):
    return re.sub(r"(?<!^)(?=[A-Z])", "_", k).lower()


def to_obj(v, key=None):
    if isinstance(v, dict):
        if key in MAP_FIELDS:
            return v
        return Obj({snake(k): to_obj(x, snake(k)) for k, x in v.items()})
    if isinstance(v, list):
        return [to_obj(i, key) for i in v]
    return v


def run_case(path):
    path = pathlib.Path(path)
    snap = json.loads((path / "snapshot.json").read_text())
    pod = to_obj(snap["pod"])
    nodes = [to_obj(n) for n in snap["nodes"]]
    pods = [to_obj(p) for p in snap.get("pods", [])]
    ns = pod.metadata.namespace
    pvcs = {p["metadata"]["name"]: to_obj(p) for p in snap.get("pvcs", [])
            if p["metadata"].get("namespace", ns) == ns}
    wffc = set(snap.get("wffc_classes", []))
    ev = path / "event.txt"
    msg = ev.read_text().strip() if ev.exists() else ""
    sched = {k for _, k, _ in parse(msg)} if msg else None
    d = diagnose(pod, nodes, pods, pvcs=pvcs, wffc_classes=wffc, scheduler_kinds=sched)
    exp_file = path / "expected.json"
    exp = json.loads(exp_file.read_text()) if exp_file.exists() else {}
    return SimpleNamespace(diagnosis=d, contract=render_contract(d), expected=exp, message=msg,
                           **contract_fields(d))


if __name__ == "__main__":
    r = run_case(sys.argv[1])
    print(r.contract)
    if "--verbose" in sys.argv:
        print()
        print(render_text(r.diagnosis))
