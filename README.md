# Business data profiling: customer savings migration (simulated)

A demo of business data profiling for a source-to-target mapping, for migration leads and business stewards. A VM-aligned
source (`customer_savings_source`) is profiled against a CIS-aligned target (`customer_savings_l2`: BA000, BA001, BC001),
mappings are proposed from the evidence, a steward decides each one, and the load is reconciled row by row and value by value.

**All data is synthetic**, seeded and reproducible. Every output is aggregate-only: no party, account or relationship
identifiers, and counts under 10 are shown as `<10`. Python 3.11+ ([uv](https://docs.astral.sh/uv/) managed), standard library only (Node and Playwright for the browser checks).

## Setup
```bash
uv sync
```

Common commands are in the `justfile`: `just serve`, `just run-all`, `just test`, `just pipeline` (reference), or plain `just` to list them all.

## Demo
```bash
uv run python -m smig.serve --reset
```
Open http://127.0.0.1:8765/. The page opens on **Setup** with nothing connected:

1. **Connect:** press **Connect & read metadata**. It connects the source (4 VM-aligned tables), the CIS baseline snapshots and the empty target.
2. **Metadata:** the same button then reads what the profiler is given before it reads any data: source and target dictionaries, key roles, lineage scope, code crosswalks and value sets, validity and business rules, privacy classes and segmentation bands. Each set is a YAML file under `metadata/` (see [Metadata](#metadata)).
3. **Run:** press **Run profiling**, or copy the agent prompt into Claude Code, which uses the skills below.

Then:
- **Profile:** grain, completeness, validity and join fan-out, with the findings and their decision asks.
- **Mapping & review:** the steward accepts, rejects or defers each proposal. The load stays blocked until every proposal with a source is decided.
- **Load & reconcile** and **Readout:** the outcome for every source row and value, and the headline for the room.
- **Segmentation** and **Hypotheses** hold the business view (bands, cross-dimensions, H1–H6 with honest status labels).

Opened without the server (as a file or a published artifact), the same page replays the recorded run in `report_data.js`.
The gear icon (top right) holds presenter settings: presenter mode adds the **Scenario coverage** tab and scenario IDs, skip-to-results and reset.

**Presenter script:** [`demo_script.md`](demo_script.md) walks the demo step by step with every finding, deep link and figure. It is generated
from `docs/demo_script.template.md`, the scenario files and the export; edit the template, not the script.

## Run the pipeline
```bash
uv run python -m smig.workflow run-all --accept-all
```
Runs the whole pipeline and writes the recorded run to `report_data.js`. Exit 0 means 0 unexplained controls and every scenario verified.

```bash
uv run python -m smig.workflow run-all
```
Stops at the steward gate (exit 3). Decide with `review --accept/--reject/--defer TARGET --by NAME --comment TEXT`, then run `load`, `reconcile`, `verify`, `export` and `report`.

| Step | What it does | Writes to `out/` |
|---|---|---|
| `generate` | Clean base data, then the scenarios' injectors | the three databases, `scenario_manifest.json` |
| `connect` | Connects the source, baseline and target schemas: tables, row counts, columns | `connection.json` |
| `metadata` | Reads the dictionaries, key roles, reference data and rules, checked against the connected schemas | `metadata.json` |
| `segment` | Segmentation inputs at the runbook grains and the derived profiles | `segmentation_checks.json` |
| `profile` | Column profile, grain, join fan-out, business-rule checks C01–C18, findings | `profile.json`, `checks.json`, `signals.json` |
| `propose` | Mapping proposals with category, confidence, rule and value outcomes | `mapping_proposed.json`, `mapping_spec.csv` |
| `hypotheses` | H1–H6 | `hypotheses.json` |
| `review` | Steward gate: lists and records decisions | `decisions.json`, `audit.jsonl` |
| `load` | Loads approved mappings: every row loaded, collapsed, held or rejected | `load_result.json` |
| `reconcile` | Row identity, value outcomes, §11 balance checks, parallel run against the baseline | `reconciliation.json` |
| `verify` | Presenter check: each scenario injected → detected → mapped → reconciled | `scenario_verify.json` |
| `export` | Aggregate-only report, refused on any PII scan hit; regenerates the demo script after a reconciled run | `report_data.js`, `demo_script.md` (repo root) |
| `report` | Markdown readout | `report.md` |

## Agent skills (`.claude/skills/`)
| Skill | Use it to |
|---|---|
| `profile-source` | Profile the source and baseline, and report findings with decision asks |
| `propose-mapping` | Propose and explain mappings, then stop at the steward gate |
| `steward-review` | Walk the steward through pending decisions and record them |
| `reconcile-load` | Load and reconcile, explaining every row and NULL |
| `business-segmentation` | Explain segments, bands, cross-dimensions and hypotheses, with suppression and no re-summing |
| `refresh-report` | Rerun, export, and run the validation checklist before publishing |
| `design-scenario` | Add a demo scenario: interview, write the TOML, check, run and verify |

## Scenarios (presenter material)
`scenarios/*.toml` define the data issues the demo injects: the story, injector, expected signal, mapping category and reconcile outcome.
The profiler, mapper and loader never read them: findings come from the data. Only `smig/verify.py` compares what was injected
with what the pipeline found.
```bash
uv run python -m smig.scenarios list
```
The `scenarios` module also takes `check`, `verify`, `injectors` and `signals`.

## Metadata
Everything the profiler is given before it reads any data is one YAML file per set under `metadata/`. Each file opens with a comment
that explains its fields. Edit the file, not the code.

| File | Holds |
|---|---|
| `source_dictionary.yaml` | Business description of each source column; the mapping scores target fields against these words |
| `target_dictionary.yaml` | BA000 / BA001 / BC001 fields: description, type, kind, transformation rule, crosswalk |
| `key_roles.yaml` | Tables with more than one candidate party key |
| `lineage_scope.yaml` | Agreed source tables and the anchor table for each target table |
| `crosswalks.yaml` | Agreed code crosswalks, source value to target code |
| `value_sets.yaml` | ISO country codes, declared date masks, sentinel dates, NIN screening |
| `validity.yaml` | Validity screening rule per column, declared as one check |
| `business_rules.yaml` | Business-rule checks C01–C18: wording, table, column, severity, review |
| `privacy.yaml` | Columns classed as personal data, by class |
| `segmentation.yaml` | Segmentation dimensions and the band threshold ladders |

`python -m smig.metadata` checks every file: types, quoting (`'NO'`, `'1'`, `'Y'` must be quoted or YAML reads them as booleans or
numbers) and cross-references (a validity rule's crosswalk or date mask, a target field's transform). Code still holds what is
logic rather than data: each business rule's check (`smig/profiling.py`), the transformation rules and their SQL (`smig/rules.py`),
and the bands computed in `smig/sql/`. A business rule listed in YAML with no check in code, or the reverse, stops the profile.
The live server reads the files when it starts; restart it after editing them.

## Code
| Part | Where |
|---|---|
| Metadata loader and checks | `smig/metadata.py`, `metadata/` |
| Base data and databases | `smig/gen.py` |
| Scenario framework and injectors | `smig/scenarios.py`, `smig/injectors.py`, `scenarios/` |
| Segmentation inputs and derived profiles (SQLite port of runbook §6–§9) | `smig/segmentation.py`, `smig/sql/` |
| Profiling and business-rule checks | `smig/profiling.py`, `smig/reference.py` |
| Target model and mapping engine | `smig/rules.py` |
| Hypotheses | `smig/hypotheses.py` |
| Workflow: steward gate, load, reconciliation, export, report, audit | `smig/workflow.py` |
| Scenario verify | `smig/verify.py` |
| Live demo server | `smig/serve.py` |
| Demo script generator | `smig/demo_script.py`, `docs/demo_script.template.md` |
| UI | `index.html` + `report_data.js` |
| Design and plan, including the runbook coverage table (SPEC §2.12) | `docs/SPEC.md`, `docs/PLAN.md` |

## Test
```bash
uv run python -m unittest discover -s tests
```
Covers the pipeline, scenarios, verify, export, live server, skills and the demo script.

```bash
node tests/validate_ui.js
```
Browser checks (runbook §14 plus the demo flow) in replay and live modes, at 1440px and 375px, then a walk through `demo_script.md` that presses each button it names.
