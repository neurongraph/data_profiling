# Spec: Business Data Profiling demo, contextualised to the customer-savings integration

Status: **APPROVED with decisions (see §2.10)**. Implementation follows `docs/PLAN.md`.
Inputs reviewed: *Business_Data_Profiling_Reproducible_Runbook.md*, *Business_Data_Profiling.html* (delivery report), and the slide *Customer Savings: High Level Simulated Source and Target Fields*.

---

## 1. What I learned from the inputs

### 1.1 The project context
- **Programme:** an FDMP-inspired, simulated customer-savings integration. A VM-aligned source moves to a CIS-aligned target.
- **Positioning:** "business data profiling" replaces classic column profiling. Findings are expressed as business decisions (grain, keys, codes, segmentation), not just statistics.
- **Platform:** Databricks SQL refreshes profiling tables. The HTML report is a **standalone template** with the aggregate export embedded, so it needs no live connection.

### 1.2 Data structure
| Layer | Schema | Objects and key fields |
|---|---|---|
| Source (VM-aligned) | `customer_savings_source` | `ets_idv_sample_file` (party_id, decision) · `personalcustdetails` (party_id, first/middle/last_name, date_of_birth, gender, marital_status, national_insurance_number) · `prep_cust_details` (ets_party_id, cdm_party_id, ets/cdm country of birth, nationality 1, nationality 2) · `paf_address_cleansed` (party_id, m-ad-house-no, -bldg-nam, -town, -county, -cntry, -pc-inner, -pc-outer, -paf-ind, plus sub-bldg, local-1/2, dp-sfx, po-box, bfpo) |
| Baseline snapshots | `customer_savings_source.baseline_*` (origin `customer_savings_dbt`) | BA000 (CUSNBR, CUSCAT, IDCHKSTA, INCIDENTAL_PAN, LOAD_TIMESTAMP) · BA001 · BC001 |
| Target (CIS-aligned) | `customer_savings_l2` / forward-engineering definitions (unchanged) | **BA001:** PARTY_ID, DTEBIR, NAMFST1–3, NAMFAM1, NAMTTL, SEX, MRTSTA, NINNBR, COUBIRISO, COUNAT1–2, CUSINI, DNPFACIND, DNPINTIND, NOTFAXIND, NOTSMSMKT · **BC001:** PARTY_ID, CMNPNTNBR, OUTCDE, INNCDE, PAFIND, ADRBFPNBR, ADRBLDNAM, ADRBLDNBR, COUISOCDE, ADRDPDTHF, ADRTHF, ADRTWN, SUBBLDNAM, DVYPNTSFX, GEOTYPCPP, ADRDCT, ADRBOXNBR, ADRDPDDCT |
| Profiling inputs | `business_data_profiling` | `segmentation_customer_scenario` (1,000 / customer_id) · `_account_scenario` (1,600 / account_id) · `_relationship_scenario` (1,800 / relationship_id) · `_balance_history_scenario` (11,520 / account_id + month_offset) |
| Profiling outputs | `business_data_profiling` | `customer_segmentation_scenario`, `account_segmentation_profile_scenario`, `customer_account_profile_scenario`, `cross_dimension_profile_scenario`, `customer_segment_summary`, `h2_balance_scenario_fixture` |

### 1.3 Key profiling constructs (the "business" part)
1. **Classic DQ, done carefully:**
   - NULL and empty string are reported **separately**.
   - Exact full-row repeats are distinguished from repeated keys.
   - Repeated keys are checked for attribute conflicts.
   - Validity tests are treated as *screening*, not proof of a defect (for example, NIN pattern 1/5 means "review candidates").
2. **Grain and join fan-out:**
   - Candidate keys are tested, not assumed (BA000→BA001 raw join gives 43 pairs from 11 × 41 rows).
   - Joins use distinct key sets.
   - Records are deduplicated only after a record-grain rule is agreed.
3. **Freshness and temporal checks:** detect whether effective dates exist. Without them, address history and duplicate loads can't be told apart.
4. **Lineage taxonomy for mappings:**
   - Labels: *Candidate / key review* · *Key role decision* (ETS vs CDM key; never coalesce) · *Type conversion* · *Semantic candidate* · *Code / type mapping* (via gender_code_mapping, marital_status_mapping) · *Layer / code review* (ETS raw vs CDM-normalised) · *Low confidence* (IDV decision → IDCHKSTA) · *Ambiguous* (locality/county → ADRDCT/ADRDPDDCT) · *Unmapped* (consent flags: "do not infer consent") · *Open mapping* (target-only fields, no invented defaults).
   - Candidate mappings are **not** claims of row-level equivalence.
5. **Synthetic fixtures for transformation patterns:**
   - Reference-data value-set difference: source labels vs target codes, with symmetric difference and explicit mapping.
   - Mixed-format dates: one strict parser vs per-row declared masks (1 pass/2 fail vs 3/3).
6. **Segmentation framework:**
   - Three grains (customer, account, customer-account relationship) plus monthly balance history.
   - 12 dimensions with illustrative bands: age, income, holdings/balance, tenure, employment, geography, savings behaviour, transaction activity, product holdings, digital engagement, credit/risk, value/profitability.
   - 8 cross-dimensional combinations (529 rows in the reference dataset).
   - Bands are *working thresholds pending approval*.
7. **Monetary attribution rules:**
   - Keep balances once at account grain.
   - Customer totals use `balance_attribution_share`.
   - Never re-sum account balances over holder rows.
   - Evaluate per account + as-of date + currency.
8. **Hypotheses with honest status:** H1 relationship grain, H2 BAL_1 posted vs BAL_2 available, H3 lifecycle flag by product, H4 joint mortgage repetition, H5 repeated keys safe to join, H6 address repeats vs versions. Status labels are *Scenario tested · source open*, *Fixture tested* and *Observed risk*.
9. **Governance and privacy:**
   - Aggregate-only output; no names, DOB, NIN, addresses or account identifiers displayed.
   - Small-cell suppression at n < 10.
   - Provenance label on every output.
   - Scenario results are never presented as source findings.
10. **Reproducibility:** validate input grains → build the derived profiles → verify counts → reconciliation checks → export → embed in HTML → browser validation checklist (25-row pagination, filters, search, mobile overflow, no identifiers visible).

---

## 2. How to apply it to the demo

### 2.1 Principles
- **One source of truth.** The Python pipeline produces all numbers and exports an aggregate-only `report_data.js`. The HTML embeds it, matching the runbook's export-and-embed pattern and replacing today's separate JavaScript simulation.
- **SQLite stands in for Databricks.** Three attached databases are named after the schemas, so SQL reads `customer_savings_source.personalcustdetails`. The derived-profile SQL is a close port of runbook §6–§9, and the mapping rules also carry Databricks SQL.
- **Simulated, not real.** All data is generated and labelled `SIMULATED_SCENARIO`. The runbook's "treat as REAL_DATA" relabelling (§13) is **out of scope** for the demo.
- **Neutral naming.** Use the slide's terms (VM-aligned source, CIS-aligned target, FDMP-inspired). No client logos, warehouse IDs, hostnames or personal file paths.

### 2.2 Data creation (`smig/gen.py`, `smig/segmentation.py`)
- **Source:** 1,000 parties across the four VM tables, with defects planted to reproduce the delivery's findings at scale:
  - Repeated and exact-repeat party profiles, plus a few conflicting versions.
  - Address rows with a second version and exact repeat loads, none with effective dates.
  - ETS key missing or colliding vs the CDM key.
  - ETS raw country names vs CDM ISO codes, with a few CDM failures.
  - DOB strings in 4 formats plus sentinels and invalid dates.
  - Gender and marital codes that need lookups, including unmapped values (X, Separated).
  - NIN spaced, masked, invalid-prefix and temporary forms.
  - NULL vs blank everywhere it matters (middle name, building name, flags).
  - IDV decisions that conflict per party.
  - Orphan IDV and address keys.
- **Segmentation inputs** at the exact runbook grains, linked by customer_id = party_id:
  - Account mix: 960 savings, 160 mortgage (40 joint), current, card, loan.
  - Joint accounts: 200, held through 400 relationship rows.
  - Balance history: 960 × 12 months.
- **H2 fixture:** 7 cases (no adjustment, holds, pending debit, pending credit, residual, missing input, EUR control).

### 2.3 Profiling (`smig/profiling.py`)
- **Per column:** rows, NULL, blank, completeness, distinct, validity, patterns and inferred type. Values are withheld for PII-classed columns (patterns only).
- **Per table:** grain card with rows, distinct key, exact repeats, repeating keys, max rows per key, and conflicting keys.
- **Join panel:** distinct-key match rates and raw vs deduplicated pair counts for personal↔IDV, personal↔prep (CDM and ETS keys), and personal↔address.
- **Freshness panel:** temporal columns detected per table and an "is history assessable" verdict.
- **Cross-table business-rule checks with severity.** Outputs give counts only, no sample keys.
- **Scenario signals (`signals.json`):** each scenario's signal is measured from the data at the tables and columns its steps name; the manifest is never read (planted vs detected is `verify`). The insight text is filled from those values.
- **Findings from building the profiler:**
  - Two-digit years (`MMM-dd-yy`) need a birth-date century rule: Python's default pivot reads `55` as 2055. The format-aware parser moves a date after the as-of date back 100 years, and S04 reports how many dates needed it.
  - The runbook's §10 BC001→BA001 query counts LEFT JOIN output rows, so repeated BA001 keys inflate `address_rows` (about 2× BC001 rows here). It is run as written with an explanatory note; check C14 counts BC001 rows.

### 2.4 Mapping (`smig/rules.py`)
- **Targets:** about 40 fields across BA000, BA001 and BC001. Each carries the delivery taxonomy label, a target data-dictionary description, the transformation rule (Python and Databricks SQL), and a crosswalk where coded.
- **Engine:**
  - Scores candidates by name semantics against the data dictionary, type fit, transform yield and source validity.
  - Breaks ETS/CDM ties on profile evidence.
  - Flags near-ties as *Ambiguous* and non-unique source keys as *key review*.
  - Leaves consent and target-only fields *Unmapped* or *Open*.
- **Classification (first match wins):** no candidate → *Open mapping* (target-only) or *Unmapped*; key field → *Key role decision* when the target table also draws on a source with two key roles (prep_cust_details), else *Candidate / key review*; ETS/CDM tie → *Layer / code review* settled on profile validity; runner-up within 0.25 → *Ambiguous*; score below 0.60 → *Low confidence*; crosswalk → *Code / type mapping*; integer target → *Type conversion*; else *Semantic candidate*. Candidates need a score of at least 0.35; ordinal clashes score 0.
- **Primary category plus review flags:** profile evidence adds flags. *Candidate / key review* is added when the source key repeats or the source column differs between repeated keys (so S02's MRTSTA carries it), and *Code / type mapping* when the rule fixes values that fail as stored. Every scenario's lineage category must appear on each of its targets.
- **Every rule returns an outcome** (loaded / transformed / nullified, with a reason) so value-level reconciliation counts come from the same code as the load.
- **Worked constructs:**
  - DTEBIR strict vs format-aware parse, computed on the data.
  - Region value-set difference (scenario region labels vs target codes, including one unmapped label).

### 2.5 Segmentation and hypotheses (`smig/segmentation.py`)
- **Derived tables:** build the four derived tables and the 8-combination `cross_dimension_profile_scenario` from the runbook SQL, plus a suppressed `customer_segment_summary`.
- **Hypotheses:** compute H1, H3 and H4 on the scenario, H2 on the fixture, and H5 and H6 on the VM source.

### 2.6 Workflow (`smig/workflow.py`), steward-gated as today
`generate → profile → propose → review (gate) → load → reconcile → segment → export → report`.
- **Load into BA000, BA001 and BC001:**
  - Exact repeats are collapsed.
  - Conflicting profile versions, multi-address parties and conflicting IDV decisions are **held** with a reason.
  - Orphans are **rejected**.
- **Reconciliation controls:**
  - `source rows = loaded + collapsed + held + rejected` for each table.
  - Runbook §11 checks: customer-attributed savings = account savings; relationship-attributed balance = account balance; plus the naive over-count from H1.
  - The runbook's §11 cross-dimension check (`combination|entity_count|mean`) is not a unique key: small cells share a count and a mean. It is run as written and reported as an explained note, next to the real grain check (`combination|bands`).
  - `floor(months_between(...))` is ported as whole calendar months, less one when the end day is earlier than the start day, except when both are month ends (Databricks semantics).
  - Expected grain checks: 1,000 / 1,600 / 1,800 / 11,520.

**As built (phase 7):**
- Step order is `generate → segment → profile → propose → hypotheses → review (gate) → load → reconcile → export → report`; segment runs before the load because the hypotheses and §11 checks need the derived tables.
- A steward decision (accept / reject / defer) is tied to the proposal's source and category and lapses if the proposal changes. `--accept-all` accepts every proposal except *Low confidence*, which it defers with a reason, so the demo shows a decision taking effect (BA000.IDCHKSTA loads NULL).
- Rows belonging to a held party are held too (prep, IDV and address rows), so no child row loads without its party.
- The exception queue holds counts only; held and rejected keys sit in an internal `exception_detail` table that is never exported.
- Parallel-run disagreements must each have a known cause (e.g. source code U where the baseline holds M/F) or the control fails.
- The PII scan checks the export against every identifier value in the databases (party, ETS, account and relationship IDs, NINs, names, DOBs, full postcodes) plus identifier patterns; value shapes such as `AA999999A` in pattern fields are exempt only when they contain nothing but shape characters.

### 2.7 Agent skills (`.claude/skills/`, as built in phase 10)
- **Updated:** profile-source, propose-mapping, steward-review and reconcile-load, retargeted to the new tables, outputs and taxonomy. The three copyable agent prompts (profile, review, load) map to these skills.
- **New:** `business-segmentation` (grains, bands, cross-dimensions, hypotheses, suppression and no-re-summing rules).
- **New:** `refresh-report` (rerun, export and validation checklist from runbook §12, §14–§16).
- **New:** `design-scenario` (see §3.5).
- Scenario IDs are presenter material: the skills cite them only when asked about scenarios or coverage.
- `tests/test_skills.py` asserts that every command, flag, `out/` file, repository path, table, target field and vocabulary term a skill names is real, and that no prototype name survives.

### 2.8 UI (`index.html`, Carbon styling kept)
| Tab | Content |
|---|---|
| 1 Executive readout | KPIs, "what matters now" findings, dataset grain table, scope and provenance note |
| 2 Classic DQ profile | Table selector over the 4 VM tables; column grid (NULL / blank / validity / patterns / PII); grain, join fan-out and freshness cards |
| 3 Source → target lineage | Slide-style source→target strip; mapping table by BA000/BA001/BC001 with taxonomy tags, confidence, accept/reject, evidence, rule and SQL, crosswalk; date-format and value-set fixtures; export of the CSV spec and `decisions.json` |
| 4 Segmentation | Grains and lineage, the 12 dimensions with observed band distributions, and a cross-dimension explorer (combination filter, search, 25/50/100 rows, pagination, n < 10 suppressed) |
| 5 Hypotheses | H1–H6 cards with status tags and computed figures; H2 formula and fixture outcomes |
| 6 Load & reconciliation | Gate status, control totals, held and rejected reasons, segmentation reconciliation, next actions for owners and engineering |

**Revised after the UX review (phase 8b).** The page now follows the demo, not the report:
- **Setup** comes first and has three parts:
  1. **Connect:** source, target and baseline schemas with tables, rows and columns.
  2. **Metadata:** source and target dictionaries, key roles, lineage scope, crosswalks, value sets, validity rules, the 18 business rules, privacy classes and segmentation bands.
  3. **Run:** a stepper (profile → propose → steward review → load → reconcile), started by a button or by a copyable Claude Code prompt.
- **Tab order:** the other tabs unlock stage by stage. The readout comes last.
- **Two modes:**
  - *Live*: `python -m smig.serve` runs the real steps and writes decisions to `out/decisions.json`, so the gate really blocks the load. A changed decision clears the load.
  - *Replay*: the published page walks through the recorded run.
- **Audience wording:** findings are presented as found in the data, never as "planted". Scenario ids and the Scenario coverage tab appear only in presenter mode, behind the gear icon, which also holds skip-to-results and reset.

### 2.9 Acceptance criteria
1. `python -m smig.workflow run-all --accept-all` runs offline with the standard library only and produces `report_data.js`. Without `--accept-all` it stops at the steward gate.
2. Grain checks hit 1,000 / 1,600 / 1,800 / 11,520, and every reconciliation control shows 0 unexplained.
3. The exported data contains no names, DOBs, NINs, address values, party IDs or account IDs (automated scan in the export step). Every cross-dimension cell with n < 10 is suppressed.
4. The UI passes the runbook §14 browser checks: 25-row default, all 8 combinations in the filter, search for London / AFFLUENT / INCREASING, pagination incl. the final partial page in 100-row mode, no horizontal overflow at 375px, no identifiers visible. There are no console errors.
5. Every finding derived from scenario or fixture data is labelled as such, with the source-open status kept.

### 2.10 Decisions (agreed)
1. **Scale:** 1,000 parties in the simulated VM source, matching the segmentation population.
2. **Naming:** "VM-aligned" / "CIS-aligned" labels and the `customer_savings_*` / `business_data_profiling` schema names may be shown on the published page. Client names, logos, warehouse IDs, hostnames and personal file paths stay out.
3. **Target types:** DTEBIR is an 8-digit numeric `yyyyMMdd`. ADRBLDNBR is numeric, so leading-zero and alphanumeric house numbers become type-conversion findings.
4. **Baseline source segmentation:** included. This adds the baseline snapshots below.

### 2.11 Baseline snapshots (added by decision 4)
- **Tables:** `customer_savings_source.baseline_ba000`, `baseline_ba001` and `baseline_bc001`, in CIS shape, standing for the existing target-side data (origin `customer_savings_dbt`).
- **Defects planted:** the delivery's findings, as follows.
  - **BA000:** repeated CUSNBR rows, a single LOAD_TIMESTAMP, INCIDENTAL_PAN all NULL, few CUSCAT/IDCHKSTA codes.
  - **BA001:** repeated PARTY_ID rows with no attribute conflicts, NAMFST3/COUNAT all NULL, indicator flags blank rather than NULL, NINNBR mostly NULL, DTEBIR 8-digit numeric.
  - **BC001:** exact address repeats, ADRBLDNAM all blank, ADRDPDDCT all NULL.
- **Runbook §10 checks run on them:** physical rows, distinct keys, blank keys, null DOB/NIN/district, and the BA000→BA001 and BC001→BA001 join integrity with raw fan-out.
- **Baseline segmentation:** deduplicated CUSNBR→PARTY_ID join, then CUSCAT × age band with n<10 cells suppressed, written to `customer_segment_summary`. No segment label is shown without a code glossary.
- **Parallel-run control:** the migrated `customer_savings_l2.BA001` is compared with `baseline_ba001` per party, giving agreement rates for DTEBIR, SEX and MRTSTA.

### 2.12 Runbook coverage
| Runbook section | Applied as |
|---|---|
| §1 Purpose and assumptions | Business-profiling positioning; aggregate-only; working bands. *REAL_DATA assumption not applied:* everything stays `SIMULATED_SCENARIO` |
| §2 Catalog, schemas, permissions | Three attached SQLite databases named after the schemas; permissions n/a |
| §3 Required objects | Every source, input and output object created with the runbook's names |
| §4 Databricks setup | Replaced by the `python -m smig.workflow` CLI (no warehouse or profile) |
| §5 Validate input grains | `segment` step asserts 1,000 / 1,600 / 1,800 / 11,520 rows and keys |
| §6–§9 Derived profiles and cross-dimensions | SQLite port of the runbook SQL (`smig/sql/*.sql`), same columns and bands |
| §10 Classic source profiling checks | Run on the baseline snapshots (§2.11), plus the VM source profile (§2.3) |
| §11 Verify outputs and reconciliation | Reconciliation tab and `reconciliation.json` |
| §12 Export cross-dimensional rows | `export` step writes `report_data.js`; the HTML embeds it via a placeholder |
| §13 Real-data relabelling | Out of scope (would misstate simulated data) |
| §14 HTML validation | Automated Playwright check (`tests/validate_ui.js`) covering the 7 browser checks |
| §15 Refresh checklist | `refresh-report` agent skill |
| §16 Security and publication rules | Export-time PII scan; attribution and no-re-summing rules enforced in SQL and asserted in reconciliation |

---

## 3. Scenario-driven demo workflow (added after review)

**Goal:** a new demo story can be added by writing one scenario file, without touching generator, profiler or UI code. Each scenario runs the chain **define → ensure data → profile prompt → insight / decision ask → mapping impact → reconcile outcome → demo script**, and the pipeline proves every link.

### 3.1 Scenario file (`scenarios/<id>.toml`, read with stdlib `tomllib`)
```toml
id = "S01"
title = "Repeated party profiles"
persona = "Data steward"
status_label = "Observed risk"          # Observed risk | Scenario tested · source open | Fixture tested
business_question = "Is personalcustdetails.party_id safe to use as the BA001 / BA000 key?"

[data]                                  # ensure the data exists or is created
table   = "customer_savings_source.personalcustdetails"
inject  = "exact_repeat_rows"           # name from the injector library (3.2)
rate    = 0.09                          # share of keys affected
params  = { min_copies = 1, max_copies = 3 }

[profile]                               # the signal the profiler must surface (asserted)
signal  = "grain.exact_repeat_rows"
expect  = { min = 50 }

[insight]                               # rendered with real numbers from the run
text = "{affected_keys} of {distinct_keys} party keys repeat; {signal_value} rows are exact copies. A raw join to addresses gives {raw_join_pairs} pairs instead of {distinct_keys}."
decision_ask = "Confirm the record grain and approve a current-record rule before rows are collapsed."
owner = "Data owner"

[mapping]
targets  = ["BA001.PARTY_ID", "BA000.CUSNBR"]
category = "Candidate / key review"

[reconcile]
outcome = "collapsed"                   # see 3.3
expect  = "equals_signal"               # collapsed rows must equal the planted repeats

[demo]
order  = 1
prompt = "Profile personalcustdetails and tell me whether party_id is safe as the BA001 key."
ui     = "profile/personalcustdetails"  # deep link the UI check verifies
```

### 3.2 Ensure data: clean base plus injectors
- **Clean base:** `gen.py` produces *clean* VM source, baseline and segmentation data from the party "truth".
- **Injectors:** scenarios plant defects through a small injector library. Each injector is seeded and records exactly which rows and keys it touched in `out/scenario_manifest.json`, the ground truth.
- **Starter injectors:**
  - Rows and keys: `exact_repeat_rows`, `conflicting_version`, `orphan_keys`, `missing_key`, `key_collision`, `multi_version_no_effective_date`.
  - Values and formats: `null_vs_blank`, `mixed_date_formats`, `code_variants`, `invalid_pattern`, `masked_values`.
  - Layers, types and codes: `layer_divergence` (ETS vs CDM), `type_risk` (leading zeros, alphanumeric), `value_set_gap`.
- **No injection:** a scenario can set `inject = "none"` and point at existing data. Use this for segmentation hypotheses H1–H4 and the H2 fixture.
- **New defect types:** adding one is a single function in `smig/injectors.py`.

### 3.3 Reconcile outcome types
Every planted record must land in exactly one bucket. Row level: `source rows = loaded + collapsed + held + rejected`. Value level: `transformed` and `nullified` counts per target field.

| Outcome | Meaning | Example |
|---|---|---|
| `loaded` | Accepted as-is | Clean rows |
| `transformed` | Rule fixes the value | DOB mask normalised to DTEBIR, `GBR` → `GB` |
| `nullified` | Loaded, value set NULL plus exception | Masked NIN, unmapped gender code `X` |
| `collapsed` | Exact duplicate removed | Repeated profile rows |
| `held` | Needs a business decision | Conflicting versions, multi-address parties, IDV conflicts |
| `rejected` | Cannot load | Orphan IDV or address keys |
| `control` | Analytic scenario proven by a reconciliation control, not a row bucket | H1/H4 attribution, H2 fixture |
| `n/a` | Open decision with nothing to load | Consent flags with no source |

### 3.4 Workflow additions
- `python -m smig.scenarios list | check | injectors | signals` (phase 0); `verify` arrives in phase 9b and is wrapped as `python -m smig.workflow scenario …` in phase 7.
- Injectors run in two passes: value injectors first, then row injectors (conflicting version → multi-version → exact repeat → orphan). This keeps planted repeats byte-identical. Row injectors never reuse a key another row injector already touched on the same table, so every planted count stays exact.
  - `check` validates each file: known injector, known signal, known targets, known outcome.
  - `verify` runs after `reconcile`. For each scenario it confirms that the **planted** count (manifest) was **detected** by the profiler signal and **accounted for** in the expected reconcile bucket. Results go to `scenario_results.json` with pass/fail per link.
- **Detection rate:** "the profiler found 14/14 planted issues" becomes a demo talking point and a regression test.
- **Demo script:** `demo_script.md` is rendered from the scenario files in `demo.order`, with the insight text filled from the run. It never drifts.

### 3.4b Verify (as built, phase 9b)
`smig/verify.py` is the only reader of the manifest next to the pipeline outputs. It checks four stages per scenario:
1. **Injected:** the manifest holds the scenario's steps, or the scenario uses existing data.
2. **Detected:** the signal is raised and meets `profile.expect`.
3. **Mapped:** every target carries the expected category, as its category or as an evidence flag.
4. **Reconciled**, according to `reconcile.expect`:
   - `equals_planted`:
     - collapsed rows equal the exact repeats injected;
     - held rows equal every distinct row of the conflicted keys;
     - rejected rows equal the orphans injected;
     - nullified labels equal the reference gap.
   - `accounted`:
     - field outcomes add up to the target rows, and every NULL has an exception;
     - each listed outcome occurs;
     - `loaded` needs the table's row identity control;
     - `control` needs the controls named in `reconcile.controls`.
   - `n/a`: every target value is unmapped.

Row buckets are per table, so scenarios that plant the same defect in one table are compared on the table total.

### 3.5 UI and skills
- **UI:**
  - Readout: a **Decision asks** panel (one card per scenario: insight, owner, ask, status).
  - Every finding, mapping row and hypothesis carries its scenario tag in presenter mode only (see §2.8, phase 8b).
  - A presenter-only **Scenario coverage** tab shows define → injected → detected → reconciled.
  - Deep links from `demo.ui`.
- **Skills:**
  - New `design-scenario`: interviews the presenter (story, persona, question, target field, desired outcome), picks or proposes an injector, writes the TOML, then runs `check`, `run-all` and `verify` and shows the rendered insight. If verification fails it adjusts rate/params, or reports that a new injector is needed.
  - The other skills cite scenario ids in their answers.

### 3.5b Demo script (as built, phase 10b)
- `demo_script.md` is rendered by `smig/demo_script.py` from `docs/demo_script.template.md`. The presenter prompt for each finding comes from the scenario file (`demo.prompt`); every other figure comes from the exported report, so the script cannot disagree with the page.
- Order: before the room → Setup (connect, metadata) → run → findings in `demo.order` → steward review → load and reconcile → readout → business view → presenter only.
- Cues use fixed forms (a bold tab name followed by "tab", a code-formatted button or checkbox label followed by "button" or "checkbox", a code-formatted `#tab/item` deep link). `tests/validate_ui.js` walks them in order in replay mode, pressing the buttons that move the run on, and fails on any missing or disabled control, a locked tab, a deep link that does not open its item, or a readout headline that differs from the script.
- `export` regenerates the script after a reconciled run and refuses it on a PII scan hit (whole text, word tokens and token pairs). Rendering fails on an unknown template name, an unfilled placeholder or a finding whose deep link opens a tab that is locked at that point in the demo.

### 3.6 Starter catalogue (replaces hard-coded defects; mirrors the delivery findings)
| ID | Scenario | Injector | Signal | Outcome |
|---|---|---|---|---|
| S01 | Repeated party profiles (H5) | exact_repeat_rows | grain.exact_repeat_rows | collapsed |
| S02 | Conflicting profile versions | conflicting_version | grain.conflicting_keys | held |
| S03 | Address repeats vs versions (H6) | exact_repeat_rows + multi_version_no_effective_date | grain / freshness | collapsed + held |
| S04 | DOB stored as mixed-format strings | mixed_date_formats | validity.strict_vs_aware | transformed / nullified |
| S05 | NIN screening (spaced, masked, invalid) | invalid_pattern + masked_values | validity.pattern | transformed / nullified |
| S06 | Gender / marital codes need lookups | code_variants (incl. unmapped X, Separated) | crosswalk.unmapped | transformed / nullified |
| S07 | ETS vs CDM key role | missing_key + key_collision | join.key_match | held (key decision) |
| S08 | ETS raw vs CDM country layer | layer_divergence | mapping.layer_tiebreak | transformed |
| S09 | NULL vs blank | null_vs_blank | completeness.blank | loaded (blank preserved) |
| S10 | IDV decision conflicts / orphans | conflicting_version + orphan_keys | join.orphans | held + rejected |
| S11 | House number type risk | type_risk | validity.type | nullified |
| S12 | Region value-set difference | value_set_gap | refdata.symmetric_diff | nullified (unmapped label) |
| S13 | Consent flags not inferable | none | mapping.unmapped | n/a (open decision) |
| S14 | Joint balances double-count (H1/H4) | none (segmentation) | hypothesis.h1 / h4 | attribution control |
| S15 | Posted vs available (H2) | none (fixture) | hypothesis.h2 | fixture outcomes |
| S16 | Baseline snapshot repeats (§10) | exact_repeat_rows on baseline_ba000/ba001/bc001 | grain.exact_repeat_rows | collapsed |
| S17 | Address standardisation | code_variants m-ad-cntry, lowercase pc-outer, null pc-inner | crosswalk.unmapped | transformed |
