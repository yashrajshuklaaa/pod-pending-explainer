#!/usr/bin/env python3
"""why-pending: explain why a pod is stuck Pending. Read-only; needs only get/list on
pods, nodes, persistentvolumeclaims and storageclasses."""
import argparse
import json
import sys

from kubernetes import client, config
from kubernetes.client.exceptions import ApiException

from contract import render_contract
from diagnose import diagnose, render_text
from explainer import parse  # scheduler-message parser, used only as the cross-check


def load(context):
    try:
        config.load_kube_config(context=context)
    except Exception:
        config.load_incluster_config()


def storage_info(api_storage):
    """Return the set of WaitForFirstConsumer StorageClass names (None = the default class)."""
    wffc = set()
    try:
        for sc in api_storage.list_storage_class().items:
            if sc.volume_binding_mode == "WaitForFirstConsumer":
                wffc.add(sc.metadata.name)
                if (sc.metadata.annotations or {}).get("storageclass.kubernetes.io/is-default-class") == "true":
                    wffc.add(None)
    except ApiException:
        pass  # no permission: treat every Pending PVC as a blocker
    return wffc


def main(argv=None):
    ap = argparse.ArgumentParser(prog="why-pending", description="Explain why a pod is stuck Pending.")
    ap.add_argument("pod")
    ap.add_argument("-n", "--namespace", default="default")
    ap.add_argument("--context", default=None, help="kubeconfig context")
    ap.add_argument("--json", action="store_true", help="machine-readable output")
    ap.add_argument("--verbose", action="store_true", help="add per-node detail")
    a = ap.parse_args(argv)

    try:
        load(a.context)
        v1 = client.CoreV1Api()
        pod = v1.read_namespaced_pod(a.pod, a.namespace)
        if pod.status.phase != "Pending":
            print(f"{a.namespace}/{a.pod} is {pod.status.phase}, not Pending.")
            return 0
        nodes = v1.list_node().items
        pods = v1.list_pod_for_all_namespaces().items
        pvcs = {p.metadata.name: p for p in v1.list_namespaced_persistent_volume_claim(a.namespace).items}
        wffc = storage_info(client.StorageV1Api())
    except ApiException as e:
        print(f"Kubernetes API error {e.status}: {e.reason}", file=sys.stderr)
        return 2

    msg = next((c.message for c in (pod.status.conditions or [])
                if c.type == "PodScheduled" and c.status == "False" and c.message), None)
    sched = {k for _, k, _ in parse(msg)} if msg else None
    d = diagnose(pod, nodes, pods, pvcs=pvcs, wffc_classes=wffc, scheduler_kinds=sched)

    if a.json:
        print(json.dumps(d.to_dict(), indent=2, default=str))
    elif a.verbose:
        print(render_contract(d))
        print()
        print(render_text(d))
        if msg:
            print(f"\nScheduler said: {msg}")
    else:
        print(render_contract(d))
    return 0


if __name__ == "__main__":
    sys.exit(main())
