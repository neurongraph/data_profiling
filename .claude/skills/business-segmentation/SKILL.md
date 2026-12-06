---
name: business-segmentation
description: Explain the business segmentation of the savings scenario - customer, account and relationship grains, tenure / balance / rate / activity bands, cross-dimensions, the baseline segment summary and hypotheses H1-H6 - with small-cell suppression and the no-re-summing rule. Use when asked about segments, bands, cross-tabs, joint accounts, balance totals or the hypotheses.
---
# Business segmentation

1. Run `python -m smig.workflow segment` (after `generate`), then `python -m smig.workflow hypotheses`.
   - The derived tables are built by the SQL in `smig/sql/` (account, customer and relationship profiles, cross-dimension, segment summary) into `out/business_data_profiling.db`.
   - The input and derived checks are written to `out/segmentation_checks.json`.
2. Check the grains before quoting any figure. `segmentation_checks.json` must show customers 1,000, accounts 1,600, relationships 1,800 and monthly balance history 11,520, with every check `pass`; a `note` carries its reason. If a check fails, stop and report it.
3. Answer from these tables:
   - `customer_segmentation_scenario`: customer bands for tenure, balance, rate and activity;
   - `account_segmentation_profile_scenario`: one row per account;
   - `cross_dimension_profile_scenario`: combinations of bands;
   - `customer_segment_summary`: baseline segments, with suppressed cells.
4. Hypotheses come from `out/hypotheses.json` (H1–H6). Each has a `status_label`; say it every time:
   - *Scenario tested · source open*: proven on the scenario; the VM source has no field to test it on.
   - *Fixture tested*: proven on a controlled fixture only.
   - *Observed risk*: seen in the profiled source.
5. Rules that always apply:
   - **Suppression**: show any count under 10 as `<10`, in tables and in prose. Never derive a suppressed cell from totals.
   - **No re-summing**: balances held at relationship grain are never summed into account or customer totals. A joint account appears once per holder (H1 and H4 show the over-count).
   - **Attribution**: account totals come from the account grain; a customer view attributes each account once.
   - Aggregates only: no party, account or relationship IDs.
6. Everything here is the simulated scenario: never describe it as real customer behaviour.
