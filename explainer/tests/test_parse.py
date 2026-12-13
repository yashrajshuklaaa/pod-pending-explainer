from explainer import parse, classify

GPU_MIXED = (
    "0/4 nodes are available: 2 Insufficient nvidia.com/gpu, "
    "1 node(s) had untolerated taint {node-role.kubernetes.io/control-plane: }, "
    "1 node(s) didn't match Pod's node affinity/selector. "
    "preemption: 0/4 nodes are available: 2 No preemption victims found for "
    "incoming pod, 2 Preemption is not helpful for scheduling."
)


def kinds(msg):
    return {k for _, k, _ in parse(msg)}


def test_mixed_gpu_taint_selector():
    assert kinds(GPU_MIXED) == {"insufficient_gpu", "untolerated_taint", "node_selector_mismatch"}


def test_counts_are_preserved():
    counts = {k: n for n, k, _ in parse(GPU_MIXED)}
    assert counts["insufficient_gpu"] == 2


def test_taint_detail_extracted():
    d = [d for _, k, d in parse(GPU_MIXED) if k == "untolerated_taint"][0]
    assert d.startswith("node-role.kubernetes.io/control-plane")


def test_insufficient_cpu_simple():
    assert parse("0/3 nodes are available: 3 Insufficient cpu.")[0][1] == "insufficient_cpu"


def test_insufficient_memory():
    assert parse("0/3 nodes are available: 3 Insufficient memory.")[0][1] == "insufficient_memory"


def test_missing_pvc_named():
    msg = ('0/4 nodes are available: persistentvolumeclaim "ghost-claim" not found. '
           'preemption: 0/4 nodes are available: 4 Preemption is not helpful for scheduling.')
    assert parse(msg) == [(1, "unbound_pvc", "ghost-claim")]


def test_unbound_immediate_pvc_legacy_message():
    msg = "0/3 nodes are available: pod has unbound immediate PersistentVolumeClaims."
    assert parse(msg)[0][1] == "unbound_pvc"


def test_unknown_message_falls_back_to_other():
    assert parse("something the scheduler invented later")[0][1] == "other"


def test_classify_other_resource():
    assert classify("Insufficient example.com/fpga")[0] == "insufficient_other"
