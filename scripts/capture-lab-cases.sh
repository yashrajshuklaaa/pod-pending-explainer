#!/usr/bin/env bash
# Creates the 3 chaos situations in the live lab cluster and captures them as REAL cases.
set -euo pipefail
cd "$(git rev-parse --show-toplevel)"
kubectl get nodes >/dev/null || { echo "no cluster reachable"; exit 1; }
kubectl create ns workloads --dry-run=client -o yaml | kubectl apply -f - >/dev/null
./scripts/fake-gpus.sh
./scripts/chaos-cleanup.sh >/dev/null 2>&1 || true
./scripts/chaos-demo.sh >/dev/null
echo "waiting for the scheduler's verdicts (up to 2 min)..."
for i in $(seq 1 24); do
  n=$(kubectl -n workloads get pods -o json | python -c "import json,sys; print(sum(1 for p in json.load(sys.stdin)['items'] if any(c['type']=='PodScheduled' and c['status']=='False' for c in p.get('status',{}).get('conditions',[]))))")
  [ "$n" -ge 3 ] && break; sleep 5
done
GPU_POD=$(kubectl -n workloads get pods -l app=gpu-flood --field-selector=status.phase=Pending -o jsonpath='{.items[0].metadata.name}')
python explainer/capture.py "$GPU_POD" -n workloads lab-gpu-shortage-001
echo; python explainer/capture.py needs-reserved-node -n workloads lab-taint-001
echo; python explainer/capture.py ghost-storage -n workloads lab-missing-pvc-001
./scripts/chaos-cleanup.sh >/dev/null 2>&1 || true
echo; echo "Now REVIEW the three expected.json files, then: cd explainer && python -m pytest -q"
