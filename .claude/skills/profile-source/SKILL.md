---
name: profile-source
description: Profile the legacy savings tables (CUST_MSTR, SAV_ACCT, SAV_TXN) and run cross-table business-rule checks before source-to-target mapping. Use when asked to profile, assess data quality, or find migration blockers.
---
# Profile source

1. Run `python -m smig.workflow generate` if `out/migration.db` is missing, then `python -m smig.workflow profile`.
2. Read `out/profile.json` (per-column completeness, validity, distinct count, top values, format patterns) and `out/checks.json` (cross-table rules with severity, counts, sample keys, remediation).
3. Report to the user, in this order: (a) readiness per table, (b) every **critical** check with count and a sample key, (c) columns under 98% validity with the dominant bad pattern, (d) which target fields each finding affects.
4. Separate defects a transformation rule can fix (formats, code values, scale) from those needing a business decision (orphans, deceased-with-active-account, balance vs ledger). Never "fix" data silently.
