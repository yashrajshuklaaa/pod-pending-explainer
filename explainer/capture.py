#!/usr/bin/env python3
"""Capture a live Pending pod as a case folder.

  python explainer/capture.py <pod> -n <ns> <case-name>

Only whitelisted fields are kept (no env vars, commands, args, secrets, managedFields).
Names and labels are NOT anonymized yet: review the folder before sharing it.
expected.json is the engine's CURRENT answer. Check that it is correct before committing,
otherwise you freeze a bug as the truth."""
import argparse
import json
import pathlib
import subprocess
import sys


def _pick(d, keys):
    return {k: d[k] for k in keys if d.get(k) is not None}


def _containers(lst):
    return [{"name": c.get("name"), **({"resources": c["resources"]} if c.get("resources") else {})}
            for c in (lst or [])]


def reduce_pod(p):
    spec = p.get("spec", {})
    out_spec = _pick(spec, ["nodeName", "nodeSelector", "tolerations", "affinity"])
    out_spec["containers"] = _containers(spec.get("containers"))
    if spec.get("initContainers"):
        out_spec["initContainers"] = _containers(spec["initContainers"])
    vols = [{"name": v.get("name"), "persistentVolumeClaim": {"claimName": v["persistentVolumeClaim"]["claimName"]}}
            for v in spec.get("volumes", []) if v.get("persistentVolumeClaim")]
    if vols:
        out_spec["volumes"] = vols
    st = p.get("status", {})
    conds = [_pick(c, ["type", "status", "reason", "message"]) for c in st.get("conditions", [])]
    return {"metadata": _pick(p["metadata"], ["name", "namespace", "uid"]),
            "spec": out_spec,
            "status": {"phase": st.get("phase"), **({"conditions": conds} if conds else {})}}


def reduce_node(n):
    return {"metadata": _pick(n["metadata"], ["name", "labels"]),
            "spec": _pick(n.get("spec", {}), ["taints", "unschedulable"]),
            "status": {"allocatable": n.get("status", {}).get("allocatable", {})}}


def reduce_pvc(c):
    return {"metadata": _pick(c["metadata"], ["name", "namespace"]),
            "spec": _pick(c.get("spec", {}), ["storageClassName"]),
            "status": _pick(c.get("status", {}), ["phase"])}


def kubectl(*args, context=None):
    cmd = ["kubectl"] + (["--context", context] if context else []) + list(args)
    r = subprocess.run(cmd, check=True, capture_output=True, text=True)
    return json.loads(r.stdout)


def scheduler_message(pod_raw, ns, context):
    for c in pod_raw.get("status", {}).get("conditions", []):
        if c.get("type") == "PodScheduled" and c.get("status") == "False" and c.get("message"):
            return c["message"]
    ev = kubectl("get", "events", "-n", ns, "--field-selector",
                 f"involvedObject.name={pod_raw['metadata']['name']},reason=FailedScheduling", "-o", "json",
                 context=context)
    items = ev.get("items", [])
    return items[-1].get("message", "") if items else ""


def main(argv=None):
    ap = argparse.ArgumentParser(description="Capture a Pending pod as a test case folder.")
    ap.add_argument("pod")
    ap.add_argument("case_name")
    ap.add_argument("-n", "--namespace", default="default")
    ap.add_argument("--context", default=None)
    ap.add_argument("--out", default=str(pathlib.Path(__file__).parent / "tests" / "cases"))
    a = ap.parse_args(argv)

    pod_raw = kubectl("get", "pod", a.pod, "-n", a.namespace, "-o", "json", context=a.context)
    nodes = kubectl("get", "nodes", "-o", "json", context=a.context)["items"]
    pods = kubectl("get", "pods", "-A", "-o", "json", context=a.context)["items"]
    pvcs = kubectl("get", "pvc", "-n", a.namespace, "-o", "json", context=a.context)["items"]
    wffc = []
    try:
        for sc in kubectl("get", "storageclass", "-o", "json", context=a.context)["items"]:
            if sc.get("volumeBindingMode") == "WaitForFirstConsumer":
                wffc.append(sc["metadata"]["name"])
                if sc["metadata"].get("annotations", {}).get("storageclass.kubernetes.io/is-default-class") == "true":
                    wffc.append(None)
    except subprocess.CalledProcessError:
        pass
    version = nodes[0]["status"]["nodeInfo"]["kubeletVersion"] if nodes else "unknown"
    msg = scheduler_message(pod_raw, a.namespace, a.context)

    d = pathlib.Path(a.out) / a.case_name
    d.mkdir(parents=True, exist_ok=True)
    (d / "snapshot.json").write_text(json.dumps(
        {"pod": reduce_pod(pod_raw), "nodes": [reduce_node(n) for n in nodes],
         "pods": [reduce_pod(p) for p in pods], "pvcs": [reduce_pvc(c) for c in pvcs],
         "wffc_classes": wffc}, indent=2) + "\n")
    (d / "event.txt").write_text(msg + "\n")
    (d / "k8s_version").write_text(version + "\n")

    from casefile import run_case
    r = run_case(d)
    exp = {"reason": r.reason, "_note": "DRAFT = engine's current answer. Verify it is correct, add fix_contains, then remove this note."}
    if r.diagnosis.agrees is not None:
        exp["agrees"] = r.diagnosis.agrees
    (d / "expected.json").write_text(json.dumps(exp, indent=2) + "\n")
    print(r.contract)
    print(f"\nWrote {d}  (Kubernetes {version})")
    print("REVIEW expected.json before committing. Names/labels are not anonymized.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
