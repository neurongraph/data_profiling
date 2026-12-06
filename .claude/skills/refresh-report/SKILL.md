---
name: refresh-report
description: Refresh the business data profiling report end to end - rerun the pipeline, export the aggregate-only report_data.js through the PII scan, regenerate report.md, and run the validation checklist (unit tests, scenario verify, browser checks) before anything is shared or published. Use when asked to refresh, rebuild, re-export, validate or publish the report.
---
# Refresh report

The checklist follows runbook §12 (export), §14 (HTML validation) and §15 (refresh). Do every step in order and report each as pass or fail with its output. Do not skip a failing step.

1. **Rerun the pipeline:**
   ```bash
   python -m smig.workflow run-all --accept-all
   ```
   Exit 0 means 0 unexplained controls and every scenario verified. Exit 3 means it stopped at the steward gate; exit 1 means something is unexplained or unverified.
   - `--accept-all` is a demo run. For a real steward-led run, use plain `run-all`, the steward-review skill, then `load`, `reconcile`, `verify`, `export` and `report`.
   - Decisions recorded before the refresh stay valid only where the proposal is unchanged.
2. **Export** (inside `run-all`, or run `python -m smig.workflow export`): this writes `report_data.js`.
   - It is refused if the PII scan finds any identifier value from the databases, or any identifier pattern.
   - Never bypass a refusal. Find which field leaked and fix it at the source.
3. **Read** `out/report.md`. Confirm the readout figures: parties, findings, failing checks, loaded rows, and controls (pass / explained / unexplained).
4. **Validate:**
   ```bash
   python -m unittest discover -s tests
   ```
   ```bash
   python -m smig.scenarios check
   ```
   ```bash
   python -m smig.scenarios verify
   ```
   ```bash
   node tests/validate_ui.js
   ```
   The browser checks run in replay and live modes at 1440px and 375px. They also scan the rendered page for identifiers, then restore the recorded run.
5. **Publish rules (runbook §16):**
   - Only `index.html` and `report_data.js` leave the machine; never `out/` or any database.
   - Every figure is labelled simulated.
   - No client names, logos, hostnames or personal paths.
6. Report one line per step, then the headline figures. If anything failed, say what, and stop before publishing.
