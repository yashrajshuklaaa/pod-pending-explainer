from diagnose import diagnose
from contract import render_contract, contract_fields
from .helpers import mk_pod, running, mk_node, mk_taint

GPU = "nvidia.com/gpu"


def gpu_case(sched=None):
    nodes = [mk_node("g1", gpu=2), mk_node("g2", gpu=2)]
    pods = [running("a", "g1", limits={GPU: "2"}), running("b", "g2", limits={GPU: "1"})]
    return diagnose(mk_pod(limits={GPU: "2"}), nodes, pods, scheduler_kinds=sched)


def test_exactly_four_lines_with_fixed_prefixes():
    lines = render_contract(gpu_case()).splitlines()
    assert len(lines) == 4
    assert lines[0].startswith("Pod workloads/p: STUCK (")
    assert lines[1].startswith("Why:  ")
    assert lines[2].startswith("Fix:  ")
    assert lines[3].startswith("Confidence: ")


def test_reason_and_fix_for_gpu_shortage():
    f = contract_fields(gpu_case())
    assert f["reason"] == "insufficient_gpu"
    assert "reduce the request to 1" in f["fix"]
    assert "Fix:" not in f["why"]


def test_confidence_levels():
    assert contract_fields(gpu_case({"insufficient_gpu"}))["confidence"].startswith("high")
    assert contract_fields(gpu_case({"untolerated_taint"}))["confidence"].startswith("low")
    assert contract_fields(gpu_case(None))["confidence"].startswith("medium")


def test_no_blocker_points_to_verbose():
    d = diagnose(mk_pod(), [mk_node("n1")], [])
    f = contract_fields(d)
    assert f["reason"] == "no_blocker_found" and "--verbose" in f["fix"]


def test_many_blockers_still_four_lines():
    p = mk_pod(limits={GPU: "9"}, node_selector={"x": "y"})
    d = diagnose(p, [mk_node("n1", gpu=1, taints=[mk_taint("t", "v")])], [])
    assert len(render_contract(d).splitlines()) == 4
