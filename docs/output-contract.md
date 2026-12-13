# Output contract

Users always see this shape, from the CLI, the pod annotation and the webhook:

    Pod workloads/gpu-job: STUCK (insufficient_gpu)
    Why:  2/4 node(s) lack free nvidia.com/gpu: pod needs 2, best node has 1 free (1 free across the cluster, largest node offers 2).
    Fix:  reduce the request to 1 or wait for running pods to finish.
    Confidence: high (matches scheduler)

Rules:

1. Exactly four lines. One command, one cause, one fix, one confidence line.
2. `reason` is a stable code (see `PRIORITY` in `explainer/diagnose.py`, plus `no_blocker_found`).
3. Confidence is honest:
   - **high**: the scheduler's reasons are all reproduced from API objects.
   - **medium**: there is no scheduler message to compare against.
   - **low**: the scheduler reports a reason the engine could not reproduce.
4. Per-node detail is available with `--verbose`, and never in the default output.
5. Every case under `explainer/tests/cases/` is checked against this shape.
