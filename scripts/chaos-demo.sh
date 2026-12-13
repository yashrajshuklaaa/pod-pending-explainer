#!/usr/bin/env bash
# Floods the cluster with GPU jobs + creates a taint case and a missing-PVC case
set -euo pipefail
kubectl taint node pending-lab-worker3 team=batch:NoSchedule --overwrite

kubectl apply -f - <<EOF
apiVersion: apps/v1
kind: Deployment
metadata: {name: gpu-flood, namespace: workloads}
spec:
  replicas: 6
  selector: {matchLabels: {app: gpu-flood}}
  template:
    metadata: {labels: {app: gpu-flood}}
    spec:
      nodeSelector: {accelerator: nvidia-fake}
      containers:
      - name: job
        image: nginx:1.27-alpine
        resources:
          requests: {cpu: 10m, memory: 16Mi}
          limits: {nvidia.com/gpu: 1}
---
apiVersion: v1
kind: Pod
metadata: {name: needs-reserved-node, namespace: workloads}
spec:
  nodeSelector: {kubernetes.io/hostname: pending-lab-worker3}
  containers:
  - name: c
    image: nginx:1.27-alpine
    resources: {requests: {cpu: 10m, memory: 16Mi}}
---
apiVersion: v1
kind: Pod
metadata: {name: ghost-storage, namespace: workloads}
spec:
  containers:
  - name: c
    image: nginx:1.27-alpine
    resources: {requests: {cpu: 10m, memory: 16Mi}}
    volumeMounts: [{name: d, mountPath: /data}]
  volumes:
  - name: d
    persistentVolumeClaim: {claimName: ghost-claim}
EOF
echo "Chaos started. Watch: kubectl -n workloads get pods"
