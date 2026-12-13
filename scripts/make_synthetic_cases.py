#!/usr/bin/env python3
"""Writes the hand-built `synthetic-*` cases. They use the lab's cluster shape and the
scheduler's real message format, but they are NOT captured from a live cluster.
Real captures are named lab-* / real-* (see scripts/capture-lab-cases.sh)."""
import json
import pathlib

ROOT = pathlib.Path(__file__).resolve().parents[1] / "explainer" / "tests" / "cases"
GPU = "nvidia.com/gpu"
CP_TAINT = {"key": "node-role.kubernetes.io/control-plane", "effect": "NoSchedule"}
TEAM_TAINT = {"key": "team", "value": "batch", "effect": "NoSchedule"}


def node(name, labels=None, taints=None, cpu="4", memory="8Gi", gpu=None):
    alloc = {"cpu": cpu, "memory": memory, "pods": "110"}
    if gpu is not None:
        alloc[GPU] = str(gpu)
    lab = {"kubernetes.io/hostname": name}
    lab.update(labels or {})
    return {"metadata": {"name": name, "labels": lab}, "spec": {"taints": taints or []},
            "status": {"allocatable": alloc}}


def pod(name, node_name=None, phase="Pending", requests=None, limits=None, node_selector=None,
        tolerations=None, claim=None, ns="workloads"):
    res = {}
    if requests:
        res["requests"] = requests
    if limits:
        res["limits"] = limits
    spec = {"containers": [{"name": "c", "resources": res}]}
    if node_name:
        spec["nodeName"] = node_name
    if node_selector:
        spec["nodeSelector"] = node_selector
    if tolerations:
        spec["tolerations"] = tolerations
    if claim:
        spec["volumes"] = [{"name": "d", "persistentVolumeClaim": {"claimName": claim}}]
    return {"metadata": {"name": name, "namespace": ns, "uid": f"{ns}-{name}"}, "spec": spec,
            "status": {"phase": phase}}


def lab_nodes(cp_cpu="2"):
    return [node("pending-lab-control-plane", cpu=cp_cpu, taints=[CP_TAINT]),
            node("pending-lab-worker", labels={"accelerator": "nvidia-fake"}, gpu=2),
            node("pending-lab-worker2", labels={"accelerator": "nvidia-fake"}, gpu=2),
            node("pending-lab-worker3", taints=[TEAM_TAINT])]


def write(name, p, nodes, event, expected, others=(), pvcs=()):
    d = ROOT / name
    d.mkdir(parents=True, exist_ok=True)
    (d / "snapshot.json").write_text(json.dumps(
        {"pod": p, "nodes": nodes, "pods": list(others), "pvcs": list(pvcs), "wffc_classes": []}, indent=2) + "\n")
    (d / "event.txt").write_text(event + "\n")
    (d / "expected.json").write_text(json.dumps(expected, indent=2) + "\n")
    (d / "k8s_version").write_text("synthetic\n")


PREEMPT = (" preemption: 0/4 nodes are available: 4 Preemption is not helpful for scheduling.")
CPT = "1 node(s) had untolerated taint {node-role.kubernetes.io/control-plane: }"

write("synthetic-gpu-shortage",
      pod("job", limits={GPU: "2"}, node_selector={"accelerator": "nvidia-fake"}), lab_nodes(),
      f"0/4 nodes are available: {CPT}, 1 node(s) had untolerated taint {{team: batch}}, "
      "2 Insufficient nvidia.com/gpu, 2 node(s) didn't match Pod's node affinity/selector." + PREEMPT,
      {"reason": "insufficient_gpu", "fix_contains": "reduce the request to 1", "agrees": True, "confidence": "high"},
      others=[pod("a", "pending-lab-worker", "Running", limits={GPU: "2"}),
              pod("b", "pending-lab-worker2", "Running", limits={GPU: "1"})])

write("synthetic-gpu-too-big", pod("job", limits={GPU: "4"}), lab_nodes(),
      "0/4 nodes are available: 4 Insufficient nvidia.com/gpu." + PREEMPT,
      {"reason": "insufficient_gpu", "fix_contains": "bigger nodes", "agrees": True, "confidence": "high"})

write("synthetic-taint",
      pod("reserved", requests={"cpu": "10m", "memory": "16Mi"},
          node_selector={"kubernetes.io/hostname": "pending-lab-worker3"}), lab_nodes(),
      f"0/4 nodes are available: {CPT}, 1 node(s) had untolerated taint {{team: batch}}, "
      "2 node(s) didn't match Pod's node affinity/selector." + PREEMPT,
      {"reason": "untolerated_taint", "fix_contains": "toleration", "agrees": True, "confidence": "high"})

write("synthetic-missing-pvc",
      pod("ghost", requests={"cpu": "10m", "memory": "16Mi"}, claim="ghost-claim"), lab_nodes(),
      '0/4 nodes are available: persistentvolumeclaim "ghost-claim" not found.' + PREEMPT,
      {"reason": "pvc_not_found", "fix_contains": "create it", "agrees": True, "confidence": "high"})

write("synthetic-cpu-shortage",
      pod("big", requests={"cpu": "3"}, tolerations=[{"operator": "Exists"}]), lab_nodes(),
      "0/4 nodes are available: 4 Insufficient cpu." + PREEMPT,
      {"reason": "insufficient_cpu", "fix_contains": "reduce the request", "agrees": True, "confidence": "high"},
      others=[pod("r1", "pending-lab-worker", "Running", requests={"cpu": "2"}),
              pod("r2", "pending-lab-worker2", "Running", requests={"cpu": "2"}),
              pod("r3", "pending-lab-worker3", "Running", requests={"cpu": "2"})])

write("synthetic-crosscheck-mismatch",
      pod("odd", requests={"cpu": "100m"}), [node("w1")],
      "0/1 nodes are available: 1 node(s) had untolerated taint {dedicated: gpu}.",
      {"reason": "no_blocker_found", "fix_contains": "--verbose", "agrees": False, "confidence": "low"})
print("wrote synthetic cases to", ROOT)
