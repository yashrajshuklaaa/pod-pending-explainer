#!/usr/bin/env bash
kubectl -n workloads delete deploy gpu-flood pod needs-reserved-node ghost-storage --ignore-not-found
kubectl taint node pending-lab-worker3 team=batch:NoSchedule- || true
