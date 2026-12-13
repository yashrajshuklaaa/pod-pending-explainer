# Why Is My Pod Pending?
Self-service scheduling explainer for Kubernetes (LSF `bjobs -p`, for k8s).

Terraform -> kind + Argo CD -> (GitOps) kube-prometheus-stack, Loki, Kyverno, explainer.
The explainer turns `FailedScheduling` into plain English, annotates the pod, optionally posts to Slack/Discord,
and exports `pending_pods_by_reason` + `time_to_schedule_seconds` for an SLO (99% scheduled < 60s).

Run `scripts/chaos-demo.sh` to see the dashboard and alerts react. Runbook: `docs/runbook-pods-pending.md`.
Golden path: `helm install my-model charts/gpu-model-serving -n workloads --set gpus=1`.
