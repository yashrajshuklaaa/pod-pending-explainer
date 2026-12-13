"""The user-facing output contract. See docs/output-contract.md.

However complex the engine gets, users see exactly four lines:
  Pod <ns>/<name>: STUCK (<reason>)
  Why:  <one cause>
  Fix:  <one action>
  Confidence: <high|medium|low> (<why>)
Per-node detail stays behind --verbose.
"""

NO_BLOCKER_WHY = "every node passes the checks I run (taints, selectors, resource requests, storage)"
NO_BLOCKER_FIX = ("wait a few seconds and retry; if it stays Pending, run with --verbose "
                  "and check quota, topology spread and scheduling gates")


def _confidence(d):
    if d.agrees is True:
        return "high (matches scheduler)"
    if d.agrees is False:
        return "low (scheduler reports a reason I could not reproduce; use --verbose)"
    return "medium (no scheduler message to compare against)"


def contract_fields(d):
    if d.primary is None:
        reason = "no_blocker_found"
        if d.nodes:
            why, fix = NO_BLOCKER_WHY, NO_BLOCKER_FIX
        else:
            why, fix = "no nodes visible to this account", "check your kubeconfig and RBAC (list nodes)"
    else:
        reason = d.primary
        why, _, fix = d.lines[0].partition(" Fix: ")
        fix = fix.strip() or "run with --verbose for per-node detail"
    return {"reason": reason, "why": why.strip(), "fix": fix, "confidence": _confidence(d)}


def render_contract(d):
    f = contract_fields(d)
    return "\n".join([
        f"Pod {d.pod}: STUCK ({f['reason']})",
        f"Why:  {f['why']}",
        f"Fix:  {f['fix']}",
        f"Confidence: {f['confidence']}",
    ])
