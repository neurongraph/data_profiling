"""Phase 6 - hypotheses H1-H6 computed with honest status labels (SPEC §1.3.8, §2.5).

Status labels: "Scenario tested · source open" (proven on the segmentation scenario; the VM source has no field to
test it on), "Fixture tested" (proven on a controlled fixture only), "Observed risk" (seen in the profiled source).
Figures reuse the profiler's detectors, so a hypothesis and its scenario insight can never disagree.
Cells with n < 10 are shown as "<10".

    python -m smig.hypotheses       # writes out/hypotheses.json
"""
import json
from . import gen, profiling as pr

SUPPRESS_BELOW = 10
PRODUCT_ORDER = ["SAVINGS", "MORTGAGE", "CURRENT_ACCOUNT", "CREDIT_CARD", "PERSONAL_LOAN"]
TAGS = {"H1": ["S14"], "H2": ["S15"], "H3": [], "H4": ["S14"], "H5": ["S01", "S16"], "H6": ["S03"]}


def money(v): return f"£{v:,.2f}"
def cell(n): return n if n >= SUPPRESS_BELOW else "<10"


def build(con=None):
    con = con or gen.connect(); P = pr.Profiler(con); q = lambda s: con.execute(s).fetchone()
    bdp = "business_data_profiling"
    joint = pr.sig_joint(P, {}); h2 = pr.sig_h2(P, {})
    rel_rows, accts, joint_accts = q(f"""SELECT count(*), count(DISTINCT account_id),
                                         count(DISTINCT CASE WHEN ownership_type = 'JOINT' THEN account_id END) FROM {bdp}.segmentation_relationship_scenario""")
    jm_rel = q(f"""SELECT count(*) FROM {bdp}.segmentation_relationship_scenario r JOIN {bdp}.segmentation_account_scenario a USING (account_id)
                   WHERE a.product_type = 'MORTGAGE' AND r.ownership_type = 'JOINT'""")[0]
    statuses = ["ACTIVE", "DORMANT", "CLOSED"]
    xt = {}
    for p, s, n in con.execute(f"SELECT product_type, account_status, count(*) FROM {bdp}.segmentation_account_scenario GROUP BY 1, 2"):
        xt.setdefault(p, {k: 0 for k in statuses})[s] = n
    xt_display = {p: {s: cell(n) if n else 0 for s, n in xt[p].items()} for p in PRODUCT_ORDER if p in xt}
    fx = [dict(zip(("case_id", "case_label", "currency_code", "outcome", "residual"), r)) for r in con.execute(f"""
          SELECT case_id, case_label, currency_code,
                 CASE WHEN holds IS NULL OR pending_debits IS NULL OR pending_credits IS NULL THEN 'incomplete'
                      WHEN round(bal_2_available - (bal_1_posted - holds - pending_debits + pending_credits), 2) = 0 THEN 'match' ELSE 'residual' END,
                 CASE WHEN holds IS NULL OR pending_debits IS NULL OR pending_credits IS NULL THEN NULL
                      ELSE round(bal_2_available - (bal_1_posted - holds - pending_debits + pending_credits), 2) END
          FROM {bdp}.h2_balance_scenario_fixture ORDER BY case_id""")]
    pc, ba001, ba000, adr, bc001 = (P.grain(t) for t in ("personalcustdetails", "baseline_ba001", "baseline_ba000", "paf_address_cleansed", "baseline_bc001"))
    j_pa, j_b = P.join("personal_address"), P.join("ba000_ba001")
    distinct_records = lambda t: len({tuple(r.values()) for r in P.rows(t)[1]})
    eff = "no" if not P.freshness("paf_address_cleansed")["history_assessable"] else "yes"

    H = [
        {"id": "H1", "question": "Is a customer-account table really relationship-grain?", "status_label": "Scenario tested · source open",
         "figures": {"relationship_rows": rel_rows, "accounts": accts, "joint_accounts": joint_accts, "savings_relationship_sum": joint["relationship_sum"],
                     "savings_account_sum": joint["account_sum"], "savings_uplift": joint["savings_uplift"]},
         "statement": (f"In the scenario, {rel_rows:,} relationship rows represent {accts:,} accounts, including {joint_accts} joint accounts. Savings total "
                       f"{money(joint['relationship_sum'])} at relationship-row grain against {money(joint['account_sum'])} at account grain: "
                       f"{money(joint['savings_uplift'])} is repeated by summing holder rows. The relationship profile allocates balances by holder share."),
         "source_note": "The VM source tables carry no account or holder-relationship keys, so H1 remains untested on source data.",
         "next_step": "Confirm the relationship grain of any customer-account feed and keep balances once at account grain."},
        {"id": "H2", "question": "Is BAL_1 the posted/ledger balance and BAL_2 the available balance?", "status_label": "Fixture tested",
         "figures": {"cases": h2["cases"], "match": h2["match"], "residual": h2["residual"], "incomplete": h2["incomplete"],
                     "formula": "candidate_available = BAL_1 - holds - pending_debits + pending_credits; residual = BAL_2 - candidate_available",
                     "fixture": fx},
         "statement": (f"A {h2['cases']}-case controlled fixture exercises the candidate rule available = posted − holds − pending debits + pending credits: "
                       f"{h2['match']} matches, {h2['residual']} residual exception, {h2['incomplete']} incomplete-input case. "
                       "This proves the check path, not the meaning of any live field."),
         "source_note": "The VM source has no BAL_1, BAL_2, hold or pending-transaction fields, so the real-source hypothesis remains untested.",
         "next_step": "Evaluate per account + as-of date + currency against approved servicing controls; never add across currencies or dates."},
        {"id": "H3", "question": "Does a lifecycle flag vary by product?", "status_label": "Scenario tested · source open",
         "figures": {"product_status": xt_display, "suppressed_below": SUPPRESS_BELOW},
         "statement": ("The scenario account status varies by product: " + "; ".join(
                       f"{p.lower().replace('_', ' ')} {v['ACTIVE']} active, {v['DORMANT']} dormant, {v['CLOSED']} closed"
                       for p, v in sorted(xt_display.items(), key=lambda kv: PRODUCT_ORDER.index(kv[0])) if p in ("SAVINGS", "MORTGAGE")) +
                       ". This demonstrates the product/status cross-tab, not the meaning of any source lifecycle flag."),
         "source_note": "The VM source has no product or account lifecycle field; a reviewed code dictionary and status history are needed.",
         "next_step": "Obtain the product and lifecycle code dictionary before mapping any status flag."},
        {"id": "H4", "question": "Is mortgage balance repeated across joint holders?", "status_label": "Scenario tested · source open",
         "figures": {"joint_mortgages": joint["joint_mortgages"], "joint_mortgage_relationships": jm_rel,
                     "mortgage_relationship_sum": joint["mortgage_relationship_sum"], "mortgage_account_sum": joint["mortgage_account_sum"],
                     "mortgage_uplift": joint["mortgage_uplift"]},
         "statement": (f"In the scenario, {joint['joint_mortgages']} joint mortgage accounts appear against {jm_rel} holder relationships. Summing exposure over "
                       f"relationships gives {money(joint['mortgage_relationship_sum'])} against {money(joint['mortgage_account_sum'])} at unique "
                       f"mortgage-account grain: a {money(joint['mortgage_uplift'])} duplicate uplift."),
         "source_note": "The VM source lacks mortgage identifiers, holder relationships and balances.",
         "next_step": "Validate the same account-date-currency comparison against approved servicing controls before drawing a real-data conclusion."},
        {"id": "H5", "question": "Are repeated party/customer keys safe to join?", "status_label": "Observed risk",
         "figures": {"personal_rows": pc["rows"], "personal_keys": pc["distinct_keys"], "personal_repeating_keys": pc["repeating_keys"],
                     "personal_exact_repeats": pc["exact_repeat_rows"], "personal_conflicting_keys": pc["conflicting_keys"],
                     "personal_address_raw_pairs": j_pa["raw_pairs"], "personal_address_key_pairs": j_pa["distinct_key_pairs"],
                     "ba001_rows": ba001["rows"], "ba001_keys": ba001["distinct_keys"], "ba001_repeating_keys": ba001["repeating_keys"],
                     "ba001_exact_repeats": ba001["exact_repeat_rows"], "ba000_rows": ba000["rows"], "ba000_keys": ba000["distinct_keys"],
                     "ba000_ba001_matched_keys": j_b["matched_keys"], "ba000_ba001_raw_pairs": j_b["raw_pairs"]},
         "statement": (f"personalcustdetails has {pc['distinct_keys']:,} distinct party keys in {pc['rows']:,} rows; {pc['repeating_keys']} keys repeat, "
                       f"{pc['exact_repeat_rows']} rows are exact repeats and {pc['conflicting_keys']} keys conflict. A raw join to addresses gives "
                       f"{j_pa['raw_pairs']:,} row pairs for {j_pa['distinct_key_pairs']:,} matched keys. In the baseline, BA001 has {ba001['distinct_keys']:,} "
                       f"PARTY_IDs in {ba001['rows']:,} rows and BA000 {ba000['distinct_keys']:,} CUSNBRs in {ba000['rows']:,} rows; "
                       + (f"all {j_b['matched_keys']:,} distinct customer keys match" if j_b["matched_keys"] == ba000["distinct_keys"] else
                          f"{j_b['matched_keys']:,} of {ba000['distinct_keys']:,} distinct customer keys match")
                       + f", but the raw join creates {j_b['raw_pairs']:,} row pairs."),
         "source_note": "Observed in the profiled (simulated) source and baseline snapshots.",
         "next_step": "Deduplicate or aggregate at the business key before joining, and obtain the source record-grain rule."},
        {"id": "H6", "question": "Are repeated address rows separate versions or duplicate loads?", "status_label": "Observed risk",
         "figures": {"address_rows": adr["rows"], "address_keys": adr["distinct_keys"], "address_distinct_records": distinct_records("paf_address_cleansed"),
                     "address_exact_repeats": adr["exact_repeat_rows"], "parties_with_multiple_rows": adr["repeating_keys"],
                     "parties_with_multiple_versions": adr["conflicting_keys"], "effective_dates_present": eff,
                     "bc001_rows": bc001["rows"], "bc001_keys": bc001["distinct_keys"], "bc001_exact_repeats": bc001["exact_repeat_rows"]},
         "statement": (f"paf_address_cleansed holds {adr['rows']:,} rows for {adr['distinct_keys']:,} parties and {distinct_records('paf_address_cleansed'):,} "
                       f"distinct complete address records: {adr['exact_repeat_rows']} rows are exact repeats and {adr['conflicting_keys']} parties have a "
                       f"genuinely different second address. Effective dates present: {eff}, so the extract cannot tell duplicate ingestion from address "
                       f"history. Baseline BC001 shows the same pattern ({bc001['exact_repeat_rows']} exact repeats in {bc001['rows']:,} rows)."),
         "source_note": "Observed in the profiled (simulated) source and baseline snapshots.",
         "next_step": "Approve a deterministic current-record rule (or obtain effective dates) before collapsing or holding repeated address rows."},
    ]
    for h in H: h["scenarios"] = TAGS[h["id"]]
    return {"provenance": pr.PROVENANCE, "status_labels": {"Scenario tested · source open": "Proven on the segmentation scenario; source has no field to test it on",
                                                           "Fixture tested": "Proven on a controlled fixture only",
                                                           "Observed risk": "Seen in the profiled source"}, "hypotheses": H}


def run(con=None):
    doc = build(con)
    (gen.OUT / "hypotheses.json").write_text(json.dumps(doc, indent=1, default=str))
    return doc


if __name__ == "__main__":
    for h in run()["hypotheses"]:
        print(f"{h['id']} [{h['status_label']}] {h['question']}\n   {h['statement']}\n   source: {h['source_note']}\n")
