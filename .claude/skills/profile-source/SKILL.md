---
name: profile-source
description: Profile the customer savings migration source (customer_savings_source - personalcustdetails, prep_cust_details, ets_idv_sample_file, paf_address_cleansed - plus the CIS baseline snapshots) against the CIS-aligned target customer_savings_l2 (BA000, BA001, BC001). Reports grain, completeness, validity, join fan-out and business-rule checks. Use when asked to profile the source, assess data quality, or find migration blockers.
---
# Profile source

Everything here is simulated data. Report counts and shares only: never quote a party ID, NIN, name, date of birth or full postcode, even from a sample.

1. If `out/customer_savings_source.db` is missing, run `python -m smig.workflow generate`. If `out/connection.json` or `out/metadata.json`
   is missing, run `python -m smig.workflow connect`, then `python -m smig.workflow metadata`: they list the connected tables with row
   counts and the metadata sets with their gaps. If the user only asked to connect and read the metadata, report those and stop here.
   Then run `python -m smig.workflow segment`.
2. Run `python -m smig.workflow profile`. It writes:
   - `out/profile.json`: per table, `rows`, `grain` (distinct keys, exact repeat rows, conflicting keys) and `freshness`; per column, NULL vs blank, validity, distinct count, patterns, suppressed top values;
   - `out/checks.json`: business-rule checks C01–C18 (`rule`, `table`, `column`, `severity`, `count` of `denominator`, `status` pass | fail | review);
   - `out/signals.json`: one finding per scenario signal, with the filled `insight`, `decision_ask`, `owner`, `status_label` and the target fields it affects.
3. Read the metadata the profiler was given before judging a column, one YAML file per set under `metadata/`: `source_dictionary.yaml`, `key_roles.yaml`, `validity.yaml` and `privacy.yaml` first. `python -m smig.metadata` checks every file.
4. Report to the user in this order:
   1. **Grain per table**: rows vs distinct keys, exact repeats vs conflicting versions. Matching key counts do not prove equal grain.
   2. **Join fan-out**: raw join pairs vs the parent rows (repeats multiply through joins).
   3. **Findings** from `signals.json`, in `order`: the insight, who owns it, and the decision ask.
   4. **Failing and review checks** from `checks.json`, high severity first.
   5. Which target fields each finding touches (`mapping.targets`).
5. Separate what a transformation rule can fix (date masks, code variants, spacing, type casts) from what needs a business decision (record grain, conflicting versions, orphan rows, key role, unmapped reference labels). Never fix data silently: a fix is a mapping rule the steward approves.
6. Status labels mean what they say: *Observed risk* is seen in the source; *Scenario tested · source open* and *Fixture tested* are proven only on the scenario or fixture. Never present the last two as findings in the source.
7. Next step: the propose-mapping skill.

Scenario IDs (S01–S17) are presenter material: cite them only if the user asks about scenarios or coverage.
