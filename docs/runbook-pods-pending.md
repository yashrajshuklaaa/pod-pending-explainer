# Runbook: Pods stuck Pending / Scheduling SLO burn

**SLO:** 99% of pods scheduled within 60s. Alerts: `PodsStuckPending` (warning), `SchedulingSLOFastBurn` (page).

1. See the explanation the explainer wrote:
   `kubectl get pods -A -o jsonpath='{range .items[*]}{.metadata.name}{": "}{.metadata.annotations.explainer\.platform/why-pending}{"\n"}{end}'`
2. Open the Grafana dashboard "Pending Pods & Scheduling SLO" and check which `reason` dominates.
3. By reason:
   - `insufficient_gpu`: capacity problem. Check `kubectl describe nodes | grep -A8 Allocated`. Find big consumers, ask owners to release, or add nodes.
   - `untolerated_taint` / `node_selector_mismatch`: user config error. Point the team to the golden path chart.
   - `unbound_pvc`: `kubectl get pvc -A`, fix the claim or StorageClass.
   - `insufficient_cpu|memory`: lower requests, or add capacity.
4. If many pods are affected at once, check node health: `kubectl get nodes`.
5. After resolving, confirm `pending_pods_over_slo` returns to 0.
