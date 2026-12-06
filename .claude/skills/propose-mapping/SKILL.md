---
name: propose-mapping
description: Propose source-to-target mappings from customer_savings_source into customer_savings_l2 (BA000, BA001, BC001) from profile evidence, with a category, confidence, rule, expected value outcomes and gaps, then stop at the steward gate. Use when asked to map, suggest mappings or explain why a field is mapped the way it is, or after profile-source.
---
# Propose mapping

1. Make sure `out/profile.json` exists (run the profile-source skill otherwise), then run `python -m smig.workflow propose` and `python -m smig.workflow hypotheses`.
2. Read `out/mapping_proposed.json`. Each entry in `mappings` has:
   - `target`, `description`, `target_type`, ranked `candidates` and the chosen `source` (or none);
   - `category`, one of: Candidate / key review, Key role decision, Type conversion, Semantic candidate, Code / type mapping, Layer / code review, Low confidence, Ambiguous, Unmapped, Open mapping;
   - `flags`, `evidence`, `rule`, `sql`, `crosswalk`;
   - `outcomes`: rows expected to load, transform or go NULL, with reasons;
   - `confidence` (`score`, `band`) and `status`: `needs_decision`, `proposed` or `no_source`.
   `fixtures` holds the date-format and region value-set evidence; `out/mapping_spec.csv` is the same mapping as a spreadsheet.
3. Present the mapping in three groups:
   - **Proposed** (direct, high confidence): one line each.
   - **Needs a decision**: explain *why* from the evidence, for example "DTEBIR: a strict date parser rejects rows a format-aware parser reads; the rule loads unparseable values as NULL with an exception". Say what goes NULL and why.
   - **No source** (Unmapped, Open mapping, Ambiguous): list as questions for the data owner, never invent a source.
4. Confidence is a screening aid, not an approval. Low confidence is deferred by default.
5. Do not write `out/decisions.json`. Decisions belong to the steward: hand over to the steward-review skill. The load refuses to run until every proposal with a source is decided.
