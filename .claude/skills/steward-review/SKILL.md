---
name: steward-review
description: Walk a data steward through undecided mapping proposals and record accept/reject decisions with comments in the audit trail. Use when the user wants to review, approve, sign off, or decide mappings.
---
# Steward review

The load is gated: `python -m smig.workflow load` refuses to run while any mapping in `out/decisions.json` has `decision: null`.

1. Run `python -m smig.workflow review` to list undecided items.
2. Take items one at a time: show source column, rule, evidence, a before/after example, and the risk. Ask the **user** to decide. Only record a decision the user has stated.
3. Bulk-accepting auto-proposed items (`review --approve-auto`) is allowed only if the user says so.
4. Write the decision into `out/decisions.json` (`decision`: accepted|rejected, `by`: the user's name, `comment`), then re-run `review`. Rejected fields are left unloaded.
