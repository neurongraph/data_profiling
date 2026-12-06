# Savings migration: data profiling & source-to-target mapping demo

Banking savings-customer domain. Legacy core-banking extract -> new savings platform.
**All data is synthetic**, seeded and reproducible.

| Part | Where |
|---|---|
| Data creation + legacy and target tables (SQLite) | `smig/gen.py` |
| Column profiling + cross-table business-rule checks | `smig/profiling.py` |
| Target model, transformation rules, mapping suggestion engine | `smig/rules.py` |
| Workflow with steward gate, load, reconciliation, report, audit log | `smig/workflow.py` |
| Agent skills (profile, propose, steward review, reconcile) | `.claude/skills/*/SKILL.md` |
| Live demo server (page buttons run the real workflow) | `smig/serve.py` |
| UI: Setup (connect, metadata, run) → profile → mapping & review → load & reconcile → readout | `index.html` + `report_data.js` |

## Demo
```bash
python3 -m smig.serve --reset          # live: open http://127.0.0.1:8765/ and press Run profiling
```
The page opens on **Setup**: the source and target databases, the metadata the profiler is given, then the run. Profiling and
mapping proposals run from the button (or from the copyable prompt in Claude Code), the steward decides in **Mapping & review**,
and the load stays blocked until every proposal is decided. Opened without the server (as a file or a published artifact) the same
page replays the recorded run in `report_data.js`. The gear icon (top right) holds presenter settings: presenter mode adds the
**Scenario coverage** tab and scenario IDs, plus skip-to-results and reset.

## Run the pipeline
```bash
python3 -m smig.workflow run-all --accept-all   # whole pipeline and the recorded run in report_data.js
python3 -m smig.workflow run-all                # stops at the steward gate (exit 3)
```
Stepwise: `generate | segment | profile | propose | hypotheses | review | load | reconcile | export | report`. Outputs land in `out/`.
Python 3.11+, standard library only.

## Test
```bash
python3 -m unittest discover -s tests   # pipeline, scenarios, export and live server
node tests/validate_ui.js               # browser checks (runbook §14 + demo flow), replay and live, 1440px and 375px
python3 -m smig.scenarios verify        # each scenario: injected -> detected -> mapped -> reconciled (after run-all)
```
