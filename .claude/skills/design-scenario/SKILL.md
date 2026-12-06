---
name: design-scenario
description: Design a new demo scenario for the savings migration - interview the presenter for the story, persona, business question, target field and expected outcome, pick an injector, write scenarios/<id>.toml, then check, run and verify it and show the rendered insight. Use when asked to add, design, change or test a demo scenario or data issue.
---
# Design scenario

Scenarios are presenter material. The finding the audience sees is written from the data the profiler finds, never from the scenario file. Only `smig/verify.py` reads the manifest of what was injected.

1. **Interview** the presenter, one question at a time:
   - the story and who tells it (persona);
   - the business question;
   - the source table and column;
   - the target field it affects (BA000, BA001 or BC001);
   - the outcome they expect at load: loaded, transformed, nullified, collapsed, held, rejected, control or n/a.
2. **Pick an injector** from `python -m smig.scenarios injectors` (name, phase, parameters).
   - If none fits, say so: a new injector goes in `smig/injectors.py`, with a detector in `smig/profiling.py`. Do not fake it in the TOML.
3. **Pick a signal** from `python -m smig.scenarios signals`. Each signal lists the placeholders its insight text may use.
4. **Write** `scenarios/S<nn>_<slug>.toml`, modelled on an existing file such as `scenarios/S04_dob_mixed_formats.toml`. It needs:
   - `id`, `title`, `persona` and `status_label` (Observed risk | Scenario tested · source open | Fixture tested), plus `business_question`;
   - `[data]`: `table`, then `[[data.steps]]` with `inject` and `params` (or `inject = "none"` for existing data);
   - `[profile]`: `signal` and `expect` (`equals_planted = true`, `min` or `max`);
   - `[insight]`: `text` with placeholders, `decision_ask` and `owner`;
   - `[mapping]`: `targets` and `category` (from the taxonomy in `smig/scenarios.py`);
   - `[reconcile]`: `outcome`, `expect` (equals_planted | accounted | n/a) and, for a `control` outcome, `controls = [...]` naming reconciliation controls;
   - `[demo]`: `order`, `prompt` and `ui` (a tab, or a tab/item deep link).
5. **Check and run:**
   ```bash
   python -m smig.scenarios check
   ```
   ```bash
   python -m smig.workflow run-all --accept-all
   ```
   ```bash
   python -m smig.scenarios verify
   ```
   Show the presenter the rendered `insight` from `out/signals.json` (it must have no unfilled placeholders) and the four stages: injected, detected, mapped, reconciled.
6. **If verify fails**, read the failing stage's detail:
   - *detected*: adjust the rate, the parameters or `expect`;
   - *mapped*: the category does not match what the evidence supports; change the category, or explain why the mapper is right;
   - *reconciled*: the outcome is wrong, or a control is missing.
   Rerun. Never edit the profiler, mapper or loader to read the scenario file.
7. Finish with the refresh-report skill so the export, the tests and the page include the new scenario.
