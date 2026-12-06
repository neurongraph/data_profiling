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

### 2.4 Mapping (`smig/rules.py`)
- **Targets:** about 40 fields across BA000, BA001 and BC001. Each carries the delivery taxonomy label, a target data-dictionary description, the transformation rule (Python and Databricks SQL), and a crosswalk where coded.
- **Engine:**
  - Scores candidates by name semantics against the data dictionary, type fit, transform yield and source validity.
  - Breaks ETS/CDM ties on profile evidence.
  - Flags near-ties as *Ambiguous* and non-unique source keys as *key review*.
  - Leaves consent and target-only fields *Unmapped* or *Open*.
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
  - Expected grain checks: 1,000 / 1,600 / 1,800 / 11,520.

### 2.7 Agent skills (`.claude/skills/`)
- **Updated:** profile-source, propose-mapping, steward-review and reconcile-load, retargeted to the new tables and taxonomy.
- **New:** `business-segmentation` (segments, cross-dimensions, hypotheses, suppression rules).
- **New:** `refresh-report` (export and validation checklist from runbook §12–§15).

### 2.8 UI (`index.html`, Carbon styling kept)
| Tab | Content |
|---|---|
| 1 Executive readout | KPIs, "what matters now" findings, dataset grain table, scope and provenance note |
| 2 Classic DQ profile | Table selector over the 4 VM tables; column grid (NULL / blank / validity / patterns / PII); grain, join fan-out and freshness cards |
| 3 Source → target lineage | Slide-style source→target strip; mapping table by BA000/BA001/BC001 with taxonomy tags, confidence, accept/reject, evidence, rule and SQL, crosswalk; date-format and value-set fixtures; export of the CSV spec and `decisions.json` |
| 4 Segmentation | Grains and lineage, the 12 dimensions with observed band distributions, and a cross-dimension explorer (combination filter, search, 25/50/100 rows, pagination, n < 10 suppressed) |
| 5 Hypotheses | H1–H6 cards with status tags and computed figures; H2 formula and fixture outcomes |
| 6 Load & reconciliation | Gate status, control totals, held and rejected reasons, segmentation reconciliation, next actions for owners and engineering |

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
