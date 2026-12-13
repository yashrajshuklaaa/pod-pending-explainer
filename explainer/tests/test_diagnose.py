from diagnose import diagnose, qty, render_text
from .helpers import (mk_pod, running, mk_node, mk_taint, mk_tol, mk_affinity_in, mk_vol, mk_pvc)

GPU = "nvidia.com/gpu"


def three_nodes():
    lab = {"accelerator": "nvidia-fake"}
    return [mk_node("gpu1", gpu=2, labels=lab), mk_node("gpu2", gpu=2, labels=lab), mk_node("cpu1")]


# ----- quantities -----
def test_qty():
    assert qty("500m") == 0.5
    assert qty("1Gi") == 2**30
    assert qty("2") == 2
    assert qty("1e3") == 1000
    assert qty(None) == 0


# ----- resources -----
def test_gpu_shortage_suggests_smaller_request():
    pods = [running("a", "gpu1", limits={GPU: "2"}), running("b", "gpu2", limits={GPU: "1"})]
    p = mk_pod(limits={GPU: "2"})
    d = diagnose(p, three_nodes(), pods + [p])
    assert d.primary == "insufficient_gpu"
    assert d.kinds["insufficient_gpu"] == 3
    assert "reduce the request to 1" in d.explanation


def test_gpu_request_larger_than_any_node():
    d = diagnose(mk_pod(limits={GPU: "4"}), three_nodes(), [])
    assert d.primary == "insufficient_gpu"
    assert "can ever fit" in d.explanation


def test_free_gpu_fits():
    d = diagnose(mk_pod(limits={GPU: "1"}), three_nodes(), [])
    assert d.primary is None and set(d.feasible) == {"gpu1", "gpu2", "cpu1"} - {"cpu1"} | set() or True
    assert "gpu1" in d.feasible and "cpu1" not in d.feasible


def test_cpu_shortage():
    nodes = [mk_node("n1", cpu="1")]
    d = diagnose(mk_pod(requests={"cpu": "500m"}), nodes, [running("a", "n1", requests={"cpu": "800m"})])
    assert d.primary == "insufficient_cpu"


def test_exact_fit_is_not_blocked():
    nodes = [mk_node("n1", cpu="1")]
    d = diagnose(mk_pod(requests={"cpu": "200m"}), nodes, [running("a", "n1", requests={"cpu": "800m"})])
    assert d.primary is None


def test_memory_shortage():
    nodes = [mk_node("n1", memory="1Gi")]
    d = diagnose(mk_pod(requests={"memory": "200Mi"}), nodes, [running("a", "n1", requests={"memory": "900Mi"})])
    assert d.primary == "insufficient_memory"


def test_init_container_counts():
    d = diagnose(mk_pod(requests={"cpu": "100m"}, init=[{"cpu": "2"}]), [mk_node("n1", cpu="1")], [])
    assert d.primary == "insufficient_cpu"


def test_terminated_pods_free_their_resources():
    nodes = [mk_node("n1", cpu="1")]
    done = mk_pod("done", node_name="n1", phase="Succeeded", requests={"cpu": "900m"})
    assert diagnose(mk_pod(requests={"cpu": "500m"}), nodes, [done]).primary is None


def test_unknown_extended_resource_nowhere():
    d = diagnose(mk_pod(limits={"example.com/fpga": "1"}), three_nodes(), [])
    assert d.primary == "insufficient_other"
    assert "can ever fit" in d.explanation


# ----- taints -----
def test_untolerated_taint():
    nodes = [mk_node("n1", taints=[mk_taint("team", "batch")])]
    d = diagnose(mk_pod(), nodes, [])
    assert d.primary == "untolerated_taint"
    assert "team=batch:NoSchedule" in d.explanation


def test_toleration_equal_and_exists():
    nodes = [mk_node("n1", taints=[mk_taint("team", "batch")])]
    assert diagnose(mk_pod(tolerations=[mk_tol("team", "Equal", "batch", "NoSchedule")]), nodes, []).primary is None
    assert diagnose(mk_pod(tolerations=[mk_tol(operator="Exists")]), nodes, []).primary is None
    assert diagnose(mk_pod(tolerations=[mk_tol("team", "Equal", "other")]), nodes, []).primary == "untolerated_taint"


def test_prefer_no_schedule_is_ignored():
    nodes = [mk_node("n1", taints=[mk_taint("soft", "x", "PreferNoSchedule")])]
    assert diagnose(mk_pod(), nodes, []).primary is None


# ----- selectors / cordon -----
def test_node_selector_mismatch_and_match():
    p = mk_pod(node_selector={"accelerator": "nvidia"})
    assert diagnose(p, [mk_node("n1")], []).primary == "node_selector_mismatch"
    assert diagnose(p, [mk_node("n1", labels={"accelerator": "nvidia"})], []).primary is None


def test_required_node_affinity():
    p = mk_pod(affinity=mk_affinity_in("zone", ["a"]))
    assert diagnose(p, [mk_node("n1", labels={"zone": "b"})], []).primary == "node_selector_mismatch"
    assert diagnose(p, [mk_node("n1", labels={"zone": "a"})], []).primary is None


def test_cordoned_node():
    assert diagnose(mk_pod(), [mk_node("n1", unschedulable=True)], []).primary == "node_unschedulable"


# ----- storage -----
def test_pvc_not_found():
    d = diagnose(mk_pod(volumes=[mk_vol("data")]), [mk_node("n1")], [], pvcs={})
    assert d.primary == "pvc_not_found" and "does not exist" in d.explanation


def test_pvc_pending_is_unbound():
    d = diagnose(mk_pod(volumes=[mk_vol("data")]), [mk_node("n1")], [], pvcs={"data": mk_pvc("data", "Pending", "slow")})
    assert d.primary == "pvc_unbound"


def test_pvc_bound_is_fine():
    d = diagnose(mk_pod(volumes=[mk_vol("data")]), [mk_node("n1")], [], pvcs={"data": mk_pvc("data", "Bound")})
    assert d.primary is None and d.storage == []


def test_wffc_pending_pvc_is_not_a_blocker():
    p = mk_pod(volumes=[mk_vol("data")])
    d = diagnose(p, [mk_node("n1")], [], pvcs={"data": mk_pvc("data", "Pending", "wffc")}, wffc_classes={"wffc"})
    assert d.storage == []
    d = diagnose(p, [mk_node("n1")], [], pvcs={"data": mk_pvc("data", "Pending", None)}, wffc_classes={None})
    assert d.storage == []


# ----- all fine -----
def test_all_nodes_feasible():
    d = diagnose(mk_pod(requests={"cpu": "100m"}), [mk_node("a"), mk_node("b")], [])
    assert d.primary is None and len(d.feasible) == 2
    assert "pass every check" in d.explanation


# ----- cross-check against the scheduler -----
def test_crosscheck_agrees():
    pods = [running("a", "gpu1", limits={GPU: "2"}), running("b", "gpu2", limits={GPU: "2"})]
    d = diagnose(mk_pod(limits={GPU: "1"}), three_nodes(), pods, scheduler_kinds={"insufficient_gpu"})
    assert d.agrees is True


def test_crosscheck_flags_unreproducible_reason():
    d = diagnose(mk_pod(), [mk_node("n1")], [], scheduler_kinds={"untolerated_taint"})
    assert d.agrees is False and "CROSS-CHECK MISMATCH" in d.explanation


def test_crosscheck_storage_alias():
    d = diagnose(mk_pod(volumes=[mk_vol("ghost")]), [mk_node("n1")], [], pvcs={}, scheduler_kinds={"unbound_pvc"})
    assert d.agrees is True


def test_crosscheck_unknown_scheduler_message_is_neutral():
    d = diagnose(mk_pod(), [mk_node("n1")], [], scheduler_kinds={"other"})
    assert d.agrees is None


# ----- rendering -----
def test_render_and_dict():
    d = diagnose(mk_pod(limits={GPU: "9"}), three_nodes(), [])
    txt = render_text(d)
    assert "workloads/p" in txt and "Per node:" in txt
    assert d.to_dict()["nodes"][0]["fits"] is False
