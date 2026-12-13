<p align="center">
  <img src="docs/assets/logo.png" alt="Why Is My Pod Pending?" width="440">
</p>

<p align="center">
  <a href="https://github.com/yashrajshuklaaa/pod-pending-explainer/actions/workflows/test.yml">
    <img src="https://github.com/yashrajshuklaaa/pod-pending-explainer/actions/workflows/test.yml/badge.svg" alt="tests">
  </a>
</p>

<p align="center"><b><code>bjobs -p</code> for Kubernetes.</b><br>
Plain-English answers when a pod is stuck in <code>Pending</code>, computed from the cluster's own data.</p>

---

## The 2 a.m. message

> **"my job has been pending for 40 minutes, can you check?"**

Every platform team knows this message. You open the pod and Kubernetes tells you:

```text
0/4 nodes are available: 2 Insufficient nvidia.com/gpu, 1 node(s) had untolerated taint
{node-role.kubernetes.io/control-plane: }, 1 node(s) didn't match Pod's node affinity/selector.
preemption: 0/4 nodes are available: 2 No preemption victims found for incoming pod, ...
```

That is accurate and almost useless. It doesn't say *which* of those reasons matters, *how many GPUs are free*, or *what to change*. So the engineer asks the platform team, the platform team spends ten minutes decoding it, and the same question comes back tomorrow.

## The memory that started this

In HPC and chip-design clusters, people used to schedulers like IBM LSF never had this problem. They typed one command:

```text
bjobs -p
```

and got a pending reason that a human could act on. Then those same engineers moved to Kubernetes, and the answer got harder to find.

This project brings that experience to Kubernetes.

## The idea: don't trust the sentence, recompute the answer

The first version of this tool parsed the scheduler's message text. It worked, and then it started to feel fragile, because **scheduler messages are not a stable API.** Wording changes between versions, and a regex that works today can quietly mislead tomorrow.

So the engine works differently:

1. **Recompute the verdict yourself, per node**, from structured API objects: taints vs tolerations, `nodeSelector` and affinity vs labels, requests vs allocatable minus what is already running, cordons, and PVC state.
2. **Use the scheduler's message only as a cross-check.** If the scheduler reports a reason the engine cannot reproduce, the output says so, and a metric counts it (`diagnosis_crosscheck_mismatch_total`).

When this tool is unsure, it says that out loud instead of guessing confidently.

The core, `explainer/diagnose.py`, is a **pure function** with no cluster calls, which is why it has real unit tests and can be reviewed in one sitting.

## What you get

Illustrative output (abridged):

```text
Pod workloads/ghost-storage: pvc_not_found

PVC 'ghost-claim' does not exist in namespace workloads.
Fix: create it, or correct claimName in the pod spec.

Per node:
  pending-lab-worker: OK
  ...
```

For GPU shortages it explains how many GPUs the pod needs, how many are free on the best node and across the cluster, and whether the request can ever fit. It suggests either reducing the request or waiting.

## Try it in 30 seconds (no install in your cluster)

```bash
pip install -r explainer/requirements.txt
python explainer/cli.py <pod> -n <namespace>

# or as a kubectl plugin: put bin/ on your PATH, then
kubectl why-pending <pod> -n <namespace>
```

The CLI is **read-only**. It needs `get/list` on pods, nodes, persistentvolumeclaims and storageclasses, and changes nothing.

## Run it as a controller

The same engine runs in-cluster. It:

- finds pods that have been Pending too long and writes the explanation to the pod annotation `explainer.platform/why-pending`
- optionally posts to a Slack or Discord webhook (`WEBHOOK_URL`)
- exports Prometheus metrics: `pending_pods_by_reason`, `pending_pods_over_slo`, `time_to_schedule_seconds`, `diagnosis_crosscheck_mismatch_total`
- measures scheduling time from the pod's own timestamps, so a controller restart doesn't lose observations (see `explainer/lifecycle.py`)

**Scheduling SLO:** 99% of pods scheduled within 60 seconds, with a burn-rate alert and a runbook in [`docs/runbook-pods-pending.md`](docs/runbook-pods-pending.md).

## The lab around it

Everything runs on a laptop, with open-source tools only.

| Piece | What it does |
|---|---|
| `terraform/` | Builds a 4-node `kind` cluster and installs Argo CD |
| `gitops/` | Argo CD apps for kube-prometheus-stack, Loki, Kyverno and the controller |
| `scripts/fake-gpus.sh` | Advertises fake `nvidia.com/gpu` capacity, so no real GPUs are needed (a simulation only) |
| `scripts/chaos-demo.sh` | Floods the cluster with GPU jobs, plus a taint case and a missing-PVC case |
| `charts/gpu-model-serving` | A small Helm "golden path" for deploying a GPU model with sane defaults |
| Kyverno policy | Rejects pods without resource requests |

```bash
cd terraform && terraform init && terraform apply && cd ..
./scripts/fake-gpus.sh
./scripts/chaos-demo.sh        # create pending pods
python explainer/cli.py <pod> -n workloads
./scripts/chaos-cleanup.sh
```

## Tested

```bash
cd explainer && python -m pytest -q     # no cluster needed
```

Coverage includes message parsing, per-node verdicts (resources, taints, selectors, affinity, cordon), storage claims, the scheduler cross-check, and the restart-safe metric tracker. CI runs the suite on every push.

## Honest limitations

I would rather you hear these from me:

- **Not modelled yet:** pod (anti-)affinity, topology spread, scheduling gates, ResourceQuota, DRA devices, and preferred (soft) rules.
- **Storage:** only claim existence and binding are checked. Provisioner and attach failures are not diagnosed yet.
- **GPUs in the lab are simulated.** Real device-plugin testing is on the roadmap.
- **Polling, not watching.** The controller lists pods every few seconds. That is fine for a lab and wrong for a very large cluster.
- **Lab defaults are not production defaults.** The demo uses a simple Grafana password and unpinned chart versions; hardening is planned.

## Roadmap

- [x] Tests for scheduler message parsing
- [x] Pure per-node diagnosis engine with scheduler cross-check
- [x] `why-pending` CLI and kubectl plugin
- [x] Restart-safe scheduling metrics
- [ ] Storage diagnosis from PVC and provisioner events
- [ ] Real GPU device-plugin guide and optional CI job
- [ ] Pinned chart versions, Secret-based credentials, RBAC review
- [ ] Watch/informer instead of polling

## Layout

```text
explainer/   diagnose.py (engine) · cli.py · controller.py · lifecycle.py · tests/
bin/         kubectl-why_pending plugin wrapper
terraform/   kind cluster + Argo CD
gitops/      Argo CD apps and platform config
charts/      gpu-model-serving golden-path chart
scripts/     fake GPUs, chaos demo
docs/        runbook, logo
```

## Contributing

The most useful contribution is a **real `FailedScheduling` message the tool gets wrong**. Open an issue with the message, your Kubernetes version, and what you expected. It becomes a test fixture and a fix.

---

<p align="center"><i>Understand · Troubleshoot · Resolve</i></p>

## Output contract
Every answer has the same four lines (cause, fix, confidence), however many cases the engine learns.
See [`docs/output-contract.md`](docs/output-contract.md). Per-node detail: `--verbose`.
