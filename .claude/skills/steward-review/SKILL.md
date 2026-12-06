---
name: steward-review
description: Walk a business steward through the mapping proposals into customer_savings_l2 that still need a decision, one at a time with the evidence, and record accept, reject or defer with a comment in the audit trail. Use when the user wants to review, approve, sign off or decide mappings, or asks why the load is blocked.
---
# Steward review

The load is gated: `python -m smig.workflow load` refuses to run (exit 3) while any proposal with a source has no valid decision. A decision is tied to the proposal's source and category and lapses if the proposal changes.

1. Run `python -m smig.workflow review` to list what is decided, pending and open (no source proposed).
2. Take pending items one at a time. For each, read the entry in `out/mapping_proposed.json` and show:
   - target field and its description; proposed source column; category and confidence;
   - the rule and the evidence lines;
   - the value outcomes: rows loaded, transformed and set to NULL, with reasons;
   - the risk if accepted and what happens if rejected (the field loads NULL with an exception).
   Then ask the **user** to decide. Record only a decision the user has stated, with their comment.
3. Record it:
   ```bash
   python -m smig.workflow review --accept BA001.DTEBIR --by "<steward name>" --comment "<their reason>"
   ```
   Use `--reject` or `--defer` the same way; several targets can follow one flag. Every decision is written to `out/decisions.json` and `out/audit.jsonl`.
4. `review --accept-all` (accept everything, defer Low confidence) is a demo shortcut: use it only when the user asks for it by name. `review --reset` clears every decision: confirm first.
5. Never edit `out/decisions.json` by hand, and never decide on the user's behalf to get past the gate.
6. When `review` shows 0 pending, hand over to the reconcile-load skill.

In the live page (`python -m smig.serve`) the same decisions are made in **Mapping & review**; they go through the same `record` call.
