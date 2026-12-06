---
name: reconcile-load
description: Execute the approved savings migration load into the target schema and reconcile control totals (rows, balances) against the source. Use after steward sign-off, or to prove a mapping change.
---
# Reconcile load

1. Run `python -m smig.workflow load`. If it stops at the STEWARD GATE, hand back to the steward-review skill; do not edit decisions to get past it.
2. Run `python -m smig.workflow reconcile`, then `report`.
3. Rule: **source = loaded + rejected** for every control (rows, balances per currency). Any non-zero *unexplained* is a mapping defect - find the rule responsible before anything else.
4. WARN is not PASS: report the count of loaded accounts whose balance differs from the transaction ledger, plus exception-queue reasons (`EXCEPTION_QUEUE` table), and point to `out/report.md`.
