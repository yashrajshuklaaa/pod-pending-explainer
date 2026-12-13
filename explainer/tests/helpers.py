"""Tiny builders so tests don't need a cluster or the kubernetes client models."""
from types import SimpleNamespace as NS


def mk_pod(name="p", ns="workloads", node_name=None, phase="Pending", requests=None, limits=None,
           node_selector=None, tolerations=None, affinity=None, volumes=None, init=None):
    c = NS(name="c", resources=NS(requests=requests, limits=limits))
    inits = [NS(name="i", resources=NS(requests=r, limits=None)) for r in init] if init else None
    return NS(metadata=NS(name=name, namespace=ns, uid=f"{ns}/{name}"),
              spec=NS(containers=[c], init_containers=inits, node_name=node_name,
                      node_selector=node_selector, tolerations=tolerations,
                      affinity=affinity, volumes=volumes),
              status=NS(phase=phase))


def running(name, node, **kw):
    return mk_pod(name, node_name=node, phase="Running", **kw)


def mk_node(name, labels=None, taints=None, cpu="4", memory="8Gi", gpu=None, unschedulable=False):
    alloc = {"cpu": cpu, "memory": memory, "pods": "110"}
    if gpu is not None:
        alloc["nvidia.com/gpu"] = str(gpu)
    return NS(metadata=NS(name=name, labels=labels or {}),
              spec=NS(unschedulable=unschedulable, taints=taints),
              status=NS(allocatable=alloc))


def mk_taint(key, value=None, effect="NoSchedule"):
    return NS(key=key, value=value, effect=effect)


def mk_tol(key=None, operator=None, value=None, effect=None):
    return NS(key=key, operator=operator, value=value, effect=effect)


def mk_affinity_in(key, values):
    term = NS(match_expressions=[NS(key=key, operator="In", values=values)], match_fields=None)
    return NS(node_affinity=NS(required_during_scheduling_ignored_during_execution=NS(node_selector_terms=[term])))


def mk_vol(claim):
    return NS(persistent_volume_claim=NS(claim_name=claim))


def mk_pvc(name, phase, sc=None):
    return NS(metadata=NS(name=name), spec=NS(storage_class_name=sc), status=NS(phase=phase))
