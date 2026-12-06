# Implementation plan (from docs/SPEC.md)

Each phase ends with a runnable state and a check. Phases run in order; files are new unless marked (rewrite).

| # | Phase | Files | Done when |
|---|---|---|---|
| 0 ✅ | **Scenario framework (SPEC §3):** TOML schema, loader + `check`; injector library with manifest; starter catalogue S01–S15 | `scenarios/*.toml`, `smig/scenarios.py`, `smig/injectors.py` | `scenario check` passes for all 15; 19 unit tests (`tests/test_scenarios.py`) |
| 1 ✅ | **Source data:** VM source tables (1,000 parties, clean base; defects come only from scenario injectors) and baseline snapshots `baseline_ba000/ba001/bc001`, written into three attached schemas; empty `customer_savings_l2` targets | `smig/gen.py` (rewrite, from the parked draft) | Row counts printed; spot check of the planted defect rates. S16 (baseline repeats) and S17 (address standardisation) added so no defect is planted outside a scenario |
| 2 ✅ | **Segmentation scenario:** the four scenario inputs at runbook grains plus the H2 fixture | `smig/segmentation.py` | Grains are exactly 1,000 / 1,600 / 1,800 / 11,520; 200 joint accounts; 960 savings. `python -m smig.segmentation` runs 21 input checks; `tests/test_segmentation.py` |
| 3 ✅ | **Derived profiles:** SQLite port of runbook §6–§9; baseline segmentation into `customer_segment_summary` | `smig/sql/account_profile.sql`, `customer_profile.sql`, `relationship_profile.sql`, `cross_dimension.sql`, `segment_summary.sql` | Tables built; §11 verify queries pass; attribution totals equal the account totals. 38 checks in `out/segmentation_checks.json` (37 pass, 1 explained note: the runbook's §11 cross-dimension key is not unique) |
| 4 ✅ | **Profiling:** column profile (NULL vs blank, validity, patterns, PII masking); grain, duplicates and conflicts; join fan-out; freshness; §10 baseline checks; cross-table rules | `smig/profiling.py` (rewrite), `smig/reference.py` | `profile.json`, `checks.json` and `signals.json`; 17/17 scenarios detected from the data alone with insight text fully filled; `tests/test_profiling.py` |
| 5 ✅ | **Mapping:** 41 (about 40) BA000/BA001/BC001 targets with taxonomy, data-dictionary text, Python and Databricks SQL rules, crosswalks; engine tie-breaks, ambiguity and key-review detection; date-format and value-set fixtures | `smig/rules.py` (rewrite) | ETS/CDM ties settled by evidence; ADRDCT ambiguous; consent fields unmapped. All 41 categories match the delivery lineage table; every scenario's category is raised on its targets; `out/mapping_proposed.json`, `out/mapping_spec.csv`; `tests/test_rules.py` |
| 6 ✅ | **Hypotheses:** H1–H6 computed with honest status labels | `smig/hypotheses.py` | Figures written to `hypotheses.json`; figures reuse the profiler detectors so H1/H4 equal S14; tagged scenarios share the status label; H3 cross-tab suppresses n < 10; `tests/test_hypotheses.py` |
| 7 ✅ | **Workflow:** steward gate; load with collapse / hold / reject; reconciliation (control identity, §11 checks, parallel run vs baseline); export with PII scan and suppression; markdown report | `smig/workflow.py` (rewrite) | `run-all --accept-all` finishes with 0 unexplained (51 controls: 49 pass, 2 explained); plain `run-all` stops at the gate (exit 3); the PII scan passes against every identifier value in the databases; `tests/test_workflow.py` |
| 8 | **UI:** six Carbon-styled tabs rendering `report_data.js`; client-side decisions with CSV and `decisions.json` export; cross-dimension explorer | `index.html` (rewrite), `report_data.js` (generated) | Renders with no console errors |
| 9 | **Validation:** automated runbook §14 checks plus a no-identifier scan of the rendered page | `tests/validate_ui.js` | All checks pass at 1440px and 375px |
| 10 | **Skills and docs:** update 4 skills; add `business-segmentation`, `refresh-report` and `design-scenario`; README and runbook mapping | `.claude/skills/*`, `README.md` | Skills reference real commands and outputs |
| 9b | **Scenario verify:** planted → detected → reconciled per scenario; detection rate | `smig/scenarios.py` | every scenario verified (17 today) |
| 10b | **Demo script:** `demo_script.md` rendered from scenario files (`demo.order`, prompts, filled insight text); the UI check asserts every tab and control the script names exists | `docs/demo_script.template.md`, `demo_script.md` (generated) | No unfilled placeholders; figures match `report_data.js` |
| 11 | **Ship:** commit and push; republish the artifact (`index.html` + `report_data.js`) | n/a | Branch pushed; artifact link updated |

**Risks and mitigations**
- *Scope size:* phases 1–7 are standard-library Python; the UI only renders exported JSON, so no logic is duplicated.
- *Leaking identifiers:* the export allow-lists fields, and the scan fails the build if any value looks like a party ID, NIN, postcode or DOB.
- *Runbook drift:* the SQL files keep the runbook's column names and band labels, so they can be diffed against §6–§9.
