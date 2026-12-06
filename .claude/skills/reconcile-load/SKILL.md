---
name: reconcile-load
description: Load the steward-approved mappings into customer_savings_l2 (BA000, BA001, BC001) and reconcile - every source row loaded, collapsed, held or rejected, every NULLed value explained, section 11 balance checks, and a parallel run against the CIS baseline. Use when the steward has signed off, or to prove the effect of a mapping change.
---
# Reconcile load

1. Run `python -m smig.workflow load`. If it stops at the steward gate (exit 3), hand back to the steward-review skill; do not edit decisions to get past it.
2. Run `python -m smig.workflow reconcile`, then `python -m smig.workflow report`. Outputs:
   - `out/load_result.json`;
   - `out/reconciliation.json`, which has:
     - `summary`: controls, pass, explained, fail, unexplained;
     - `controls`;
     - `row_buckets`: rows per source table with reasons;
     - `value_outcomes`: per target field, loaded / transformed / nullified / unmapped / no source row, with NULL reasons;
     - `parallel_run`: agreement with the CIS baseline;
     - `target_rows`.
   - `out/report.md`.
3. Report these rules:
   - **Row identity**, per source table: source = loaded + collapsed + held + rejected. *Collapsed* means exact repeats; *held* means keys with conflicting versions (with all their child rows); *rejected* means orphans or missing keys.
   - **Value outcomes**, per target field: the outcomes add up to the target rows, and every NULL has an exception-queue reason.
   - **Balances (§11)**: relationship-level sums are not re-summed into account totals; joint accounts would double count.
   - **Parallel run**: every disagreement with the baseline needs a known cause.
4. Status: *pass*, *explained* (a known, stated cause) or *fail*. Any **unexplained** count is a mapping or load defect: find the rule responsible before anything else. Explained is not pass: name the cause.
5. Exception counts are in the `exception_queue` table of `out/business_data_profiling.db`. Never read out keys from `exception_detail`: it is internal and never exported.
6. To publish the run, hand over to the refresh-report skill.
