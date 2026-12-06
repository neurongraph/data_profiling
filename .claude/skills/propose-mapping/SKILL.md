---
name: propose-mapping
description: Propose source-to-target field mappings for the savings migration from profile evidence, with confidence, transformation rule and gaps. Use after profile-source, or when asked to map, suggest mappings, or explain a mapping.
---
# Propose mapping

1. Ensure `out/profile.json` exists (use the profile-source skill otherwise), then run `python -m smig.workflow propose`.
2. Read `out/mapping_proposed.json`. Each item has `source_column`, `confidence`, `status` (auto | review | gap), the `rule`, and `evidence`: name match, type fit, transform yield, source validity, unmapped code values, target NULLs.
3. Present auto-proposed mappings briefly; for **review** items explain *why* using the evidence (e.g. "account_status: 34 rows carry undocumented code X, so it is held back"); list **gaps** as questions for business owners.
4. Confidence is a screening aid, not an approval. Do not write to `out/decisions.json` - that belongs to the steward (see steward-review).
