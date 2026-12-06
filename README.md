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
| Interactive UI (standalone, runs in the browser) | `index.html` |

## Run
```bash
python3 -m smig.workflow run-all --accept-all   # whole pipeline; --accept-all skips the steward for the demo
python3 -m smig.workflow run-all                # stops at the steward gate (12 mappings need a decision)
```
Stepwise: `generate | profile | propose | review [--approve-auto] | load | reconcile | report`. Outputs land in `out/`
(`migration.db`, `profile.json`, `checks.json`, `mapping_proposed.json`, `decisions.json`, `reconciliation.json`, `report.md`, `audit.jsonl`).
Python 3.9+, standard library only.

## Note on the UI
`index.html` generates its own seeded synthetic data in the browser (same schema, same defect types) and re-implements the profiling and
mapping logic in JavaScript, so counts differ slightly from the Python pipeline. Wiring it to `out/*.json` is the natural next step.
