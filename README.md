# Why Is My Pod Pending?
Self-service scheduling explainer for Kubernetes (LSF `bjobs -p`, for k8s).

Terraform -> kind + Argo CD -> (GitOps) kube-prometheus-stack, Loki, Kyverno, explainer.
The explainer turns `FailedScheduling` into plain English, annotates the pod, optionally posts to Slack/Discord,
and exports `pending_pods_by_reason` + `time_to_schedule_seconds` for an SLO (99% scheduled < 60s).

Run `scripts/chaos-demo.sh` to see the dashboard and alerts react. Runbook: `docs/runbook-pods-pending.md`.
Golden path: `helm install my-model charts/gpu-model-serving -n workloads --set gpus=1`.

<!-- cli-section -->
## Try it without installing anything in your cluster

```bash
pip install -r explainer/requirements.txt
python explainer/cli.py <pod> -n <namespace>          # or: kubectl why-pending <pod> -n <ns>  (put bin/ on PATH)
```

Read-only: needs `get/list` on pods, nodes, persistentvolumeclaims and storageclasses.

### How it works
`explainer/diagnose.py` is a pure function. It recomputes, per node, why a pod can't be placed
(taints vs tolerations, nodeSelector/affinity vs labels, requests vs allocatable minus what is already
running, cordon) and checks storage claims. The scheduler's message is only a cross-check:
if the scheduler reports a reason that can't be reproduced from API objects, the output says so.

### Known limitations
- Not modelled yet: pod (anti-)affinity, topology spread, scheduling gates, ResourceQuota, DRA devices, preferred (soft) rules.
- Storage: only claim existence and binding are checked, not provisioner or attach failures.
- GPU capacity in the demo is simulated; see `scripts/fake-gpus.sh`.
- Metrics lifecycle (restart safety) is still being reworked.
