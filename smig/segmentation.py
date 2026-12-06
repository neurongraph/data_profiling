"""Steps 2-3 - segmentation scenario inputs at the runbook grains (customer 1,000 / account 1,600 /
relationship 1,800 / monthly balance history 11,520), the H2 balance fixture, and the derived
profiles built by running the SQLite ports of runbook sections 6-9 (smig/sql)."""
import math, random, datetime as dt, pathlib
from .gen import AS_OF

SQL = pathlib.Path(__file__).parent / "sql"
EXPECTED = {"segmentation_customer_scenario": 1000, "segmentation_account_scenario": 1600,
            "segmentation_relationship_scenario": 1800, "segmentation_balance_history_scenario": 11520}
PRODUCTS = [("SAVINGS", 960, 120, ["EASY_ACCESS", "CASH_ISA", "FIXED_TERM", "REGULAR_SAVER", "NOTICE_90D"]),
            ("MORTGAGE", 160, 40, ["REPAYMENT", "INTEREST_ONLY"]), ("CURRENT_ACCOUNT", 240, 40, ["STANDARD", "PACKAGED"]),
            ("CREDIT_CARD", 160, 0, ["STANDARD", "REWARDS"]), ("PERSONAL_LOAN", 80, 0, ["UNSECURED"])]
RATE = {"SAVINGS": (1.0, 5.2), "MORTGAGE": (3.5, 6.0), "CURRENT_ACCOUNT": (0, 0), "CREDIT_CARD": (21.9, 29.9), "PERSONAL_LOAN": (6.9, 12.9)}


def months_between(a, b): return (b.year - a.year) * 12 + (b.month - a.month) - (1 if b.day < a.day else 0)
def tenure_band(m): return "LT_6M" if m < 6 else "6_12M" if m < 12 else "1_3Y" if m < 36 else "3_5Y" if m < 60 else "5_10Y" if m < 120 else "GT_10Y"
def balance_band(b): return "ZERO" if b == 0 else "LT_1K" if b < 1000 else "1K_5K" if b < 5000 else "5K_25K" if b < 25000 else "25K_100K" if b < 100000 else "GT_100K"
def rate_band(r): return "ZERO" if r == 0 else "LT_2PCT" if r < 2 else "2_3PCT" if r < 3 else "3_4PCT" if r < 4 else "4_5PCT" if r < 5 else "GE_5PCT"
def activity_band(n): return "INACTIVE" if n == 0 else "LOW" if n <= 12 else "MEDIUM" if n <= 52 else "HIGH" if n <= 260 else "VERY_HIGH"
def month_end(d, back):
    """Last calendar day of the month `back` months before d's month."""
    y, m = divmod(d.year * 12 + d.month - 1 - back, 12)
    nxt = dt.date(y + (m + 1) // 12, (m + 1) % 12 + 1, 1)
    return nxt - dt.timedelta(days=1)
def rnd_date(R, a, b): return a + dt.timedelta(days=R.randint(0, max(0, (b - a).days)))


def build_inputs(con, parties, seed=7):
    R = random.Random(seed)
    cust = []
    for p in parties:
        age = int((AS_OF - p["dob"]).days / 365.25)
        if age < 22 and R.random() < .6: emp = "STUDENT"
        elif age >= 66 and R.random() < .8: emp = "RETIRED"
        else: emp = R.choices(["SALARIED", "SELF_EMPLOYED", "BUSINESS_OWNER", "UNEMPLOYED", "RETIRED"], [.72, .12, .05, .06, .05 if age > 55 else 0])[0]
        base = {"STUDENT": 9000, "RETIRED": 24000, "UNEMPLOYED": 8000, "SALARIED": 38000, "SELF_EMPLOYED": 42000, "BUSINESS_OWNER": 85000}[emp]
        inc = base * math.exp(R.gauss(0, .5)) * (0.7 + .6 * math.exp(-((age - 48) / 18) ** 2)) * {"London": 1.3, "South East": 1.12}.get(p["region"][0], 1)
        onboard = rnd_date(R, max(dt.date(1996, 1, 1), p["dob"].replace(year=p["dob"].year + 16)), dt.date(2026, 10, 31))
        w = [.45, .35, .15, .05] if age < 35 else [.2, .35, .3, .15] if age <= 60 else [.05, .15, .35, .45]
        cust.append({"customer_id": p["party_id"], "age_years": age, "annual_income_gbp": round(inc, -2), "employment_status": emp, "region": p["region"][0],
                     "customer_onboard_date": onboard.isoformat(),
                     "digital_engagement": R.choices(["DIGITAL_ONLY", "DIGITAL_PREFERRED", "HYBRID", "BRANCH_PREFERRED"], w)[0],
                     "credit_risk_band": R.choices(["LOW_RISK", "MEDIUM_RISK", "HIGH_RISK", "UNRATED"], [.5, .3, .1, .1])[0],
                     "relationship_profitability_gbp": round(R.gauss(inc * .02, inc * .025), 2), "_on": onboard, "_inc": inc})
    by_id = {c["customer_id"]: c for c in cust}

    accts, n = [], 0
    for ptype, count, joint, subs in PRODUCTS:
        for k in range(count):
            n += 1; accts.append({"account_id": f"A{100000 + n}", "product_type": ptype, "product_subtype": R.choice(subs), "_joint": k < joint})
    R.shuffle(accts)
    holders = {}; order = [c["customer_id"] for c in cust]; R.shuffle(order)
    sole = [a for a in accts if not a["_joint"]]
    for i, a in enumerate(sole): holders[a["account_id"]] = [order[i] if i < len(order) else R.choice(order)]
    for a in accts:
        if a["_joint"]: holders[a["account_id"]] = R.sample(order, 2)

    rel, hist, r = [], [], 0
    for a in accts:
        hs = holders[a["account_id"]]; owners = [by_id[h] for h in hs]; ptype = a["product_type"]
        opened = rnd_date(R, max(o["_on"] for o in owners), dt.date(2026, 10, 31)); inc = max(o["_inc"] for o in owners)
        st = R.choices(["ACTIVE", "DORMANT", "CLOSED"], {"SAVINGS": [.927, .05, .023], "MORTGAGE": [.91, .065, .025], "CURRENT_ACCOUNT": [.94, .04, .02],
                                                       "CREDIT_CARD": [.89, .08, .03], "PERSONAL_LOAN": [.95, 0, .05]}[ptype])[0]
        lo, hi = RATE[ptype]; rate = round(R.uniform(lo, hi), 2)
        a.update(account_open_date=opened.isoformat(), account_tenure_months=months_between(opened, AS_OF), account_status=st, interest_rate_pct=rate,
                 current_credit_exposure_gbp=0.0, deposit_consistency_months=None, currency_code="GBP", scenario_as_of=AS_OF.isoformat(), data_status="SIMULATED_SCENARIO")
        a["account_tenure_band"] = tenure_band(a["account_tenure_months"])
        if ptype == "SAVINGS":
            kind = "DORMANT" if st == "DORMANT" else R.choices(["REGULAR", "OCCASIONAL", "WITHDRAWER"], [.45, .35, .2])[0]
            bal = min(400000, inc * .15 * math.exp(R.gauss(0, 1.1))); close_at = R.randint(0, 8) if st == "CLOSED" else -1
            rows, txn = [], 0
            for m in range(11, -1, -1):
                dep = wd = 0.0
                if m <= close_at: wd = bal
                elif kind != "DORMANT":
                    if (kind == "REGULAR" and R.random() < .92) or (kind == "OCCASIONAL" and R.random() < .45) or (kind == "WITHDRAWER" and R.random() < .3):
                        dep = round(inc / 12 * R.uniform(.03, .15), 2)
                    if kind == "WITHDRAWER": wd = round(bal * R.uniform(.06, .14), 2)
                    elif R.random() < .25: wd = round(bal * R.uniform(0, .3), 2)
                bal = round(max(0.0, bal + dep - wd), 2); txn += (dep > 0) + (wd > 0)
                rows.append({"account_id": a["account_id"], "month_offset": m, "month_end_date": month_end(AS_OF, m).isoformat(),
                             "closing_balance_gbp": bal, "deposits_gbp": dep, "withdrawals_gbp": wd, "deposit_made_flag": int(dep > 0)})
            hist += rows
            cl = [x["closing_balance_gbp"] for x in rows]; deps = [x["deposits_gbp"] for x in rows]; wds = [x["withdrawals_gbp"] for x in rows]
            cons = sum(d > 0 for d in deps); md, mw = round(sum(deps) / 12, 2), round(sum(wds) / 12, 2)
            a.update(current_balance_gbp=cl[-1], average_monthly_balance_gbp=round(sum(cl) / 12, 2), minimum_monthly_balance_gbp=min(cl),
                     monthly_deposits_gbp=md, monthly_withdrawals_gbp=mw, deposit_consistency_months=cons, transaction_count_12m=txn)
            a["savings_behaviour"] = ("DORMANT_SAVER" if txn == 0 else "NET_WITHDRAWER" if md - mw < 0 else "REGULAR_SAVER" if cons >= 9 else "OCCASIONAL_SAVER")
            a["deposit_stability_band"] = "STABLE" if cons >= 10 else "MODERATE" if cons >= 6 else "VARIABLE"
            a["balance_trend"] = "INCREASING" if cl[-1] > cl[0] * 1.1 else "DECREASING" if cl[-1] < cl[0] * .9 else "STABLE"
        else:
            bal = round(1500 * math.exp(R.gauss(0, .8)), 2) if ptype == "CURRENT_ACCOUNT" and st != "CLOSED" else 0.0
            exp_ = {"MORTGAGE": R.uniform(60000, 420000), "CREDIT_CARD": R.uniform(0, 8000), "PERSONAL_LOAN": R.uniform(2000, 25000)}.get(ptype, 0)
            txn = 0 if st != "ACTIVE" else {"MORTGAGE": 12, "CURRENT_ACCOUNT": R.randint(150, 400), "CREDIT_CARD": R.randint(20, 200), "PERSONAL_LOAN": 12}[ptype]
            flow = round(inc / 12 * R.uniform(.6, 1.0), 2) if ptype == "CURRENT_ACCOUNT" and st == "ACTIVE" else 0.0
            a.update(current_balance_gbp=bal, average_monthly_balance_gbp=bal, minimum_monthly_balance_gbp=bal, current_credit_exposure_gbp=round(exp_, 2) if st != "CLOSED" else 0.0,
                     monthly_deposits_gbp=flow, monthly_withdrawals_gbp=flow, transaction_count_12m=txn, savings_behaviour="NOT_APPLICABLE",
                     deposit_stability_band="NOT_APPLICABLE", balance_trend="NOT_APPLICABLE")
        a["balance_band"] = balance_band(a["current_balance_gbp"]); a["interest_rate_band"] = rate_band(rate)
        a["transaction_activity_band"] = activity_band(a["transaction_count_12m"])
        dig = {"DIGITAL_ONLY": .95, "DIGITAL_PREFERRED": .8, "HYBRID": .55, "BRANCH_PREFERRED": .2}[owners[0]["digital_engagement"]]
        a["digital_transactions_pct"] = round(min(100, max(0, R.gauss(dig, .08) * 100)), 1)
        a["last_activity_date"] = (AS_OF - dt.timedelta(days=R.randint(800, 1500) if st == "DORMANT" else R.randint(0, 60))).isoformat()
        for i, h in enumerate(hs):
            r += 1
            rel.append({"relationship_id": f"R{100000 + r}", "customer_id": h, "account_id": a["account_id"], "ownership_type": "JOINT" if len(hs) > 1 else "SOLE",
                        "holder_role": "PRIMARY" if i == 0 else "SECONDARY", "holder_count": len(hs), "balance_attribution_share": round(1 / len(hs), 4)})

    def write(table, rows):
        cols = [k for k in rows[0] if not k.startswith("_")]
        con.execute(f"DROP TABLE IF EXISTS business_data_profiling.{table}")
        con.execute(f"CREATE TABLE business_data_profiling.{table} ({', '.join(cols)})")
        con.executemany(f"INSERT INTO business_data_profiling.{table} VALUES ({','.join('?' * len(cols))})", [[x[c] for c in cols] for x in rows])
    write("segmentation_customer_scenario", cust); write("segmentation_account_scenario", accts)
    write("segmentation_relationship_scenario", rel); write("segmentation_balance_history_scenario", hist)
    fixture = [  # H2: candidate_available = BAL_1 - holds - pending_debits + pending_credits ; residual = BAL_2 - candidate
        ("FX-01", "No adjustment", "GBP", 1000.00, 0, 0, 0, 1000.00), ("FX-02", "Hold applied", "GBP", 2500.00, 300, 0, 0, 2200.00),
        ("FX-03", "Pending debit", "GBP", 1800.00, 0, 250, 0, 1550.00), ("FX-04", "Pending credit", "GBP", 900.00, 0, 0, 400, 1300.00),
        ("FX-05", "Unexplained residual", "GBP", 3200.00, 100, 0, 0, 3050.00), ("FX-06", "Missing hold input", "GBP", 1500.00, None, 0, 0, 1400.00),
        ("FX-07", "Separate EUR control", "EUR", 750.00, 50, 0, 0, 700.00)]
    con.execute("DROP TABLE IF EXISTS business_data_profiling.h2_balance_scenario_fixture")
    con.execute("CREATE TABLE business_data_profiling.h2_balance_scenario_fixture (case_id, case_label, currency_code, bal_1_posted, holds, pending_debits, pending_credits, bal_2_available, as_of_date)")
    con.executemany("INSERT INTO business_data_profiling.h2_balance_scenario_fixture VALUES (?,?,?,?,?,?,?,?,'2026-11-30')", fixture)
    con.commit()


def validate_inputs(con):
    """Runbook section 5: input grains, plus the product mix and joint-holding facts the hypotheses rely on."""
    q = lambda s: con.execute(s).fetchone()[0]
    bdp = "business_data_profiling."
    keys = {"segmentation_customer_scenario": "customer_id", "segmentation_account_scenario": "account_id",
            "segmentation_relationship_scenario": "relationship_id", "segmentation_balance_history_scenario": "account_id || '|' || month_offset"}
    out = []
    def chk(name, got, want): out.append({"check": name, "got": got, "expected": want, "status": "pass" if got == want else "fail"})
    for t, k in keys.items():
        chk(f"{t} rows", q(f"SELECT count(*) FROM {bdp}{t}"), EXPECTED[t])
        chk(f"{t} distinct keys", q(f"SELECT count(DISTINCT {k}) FROM {bdp}{t}"), EXPECTED[t])
    for ptype, count, joint, _ in PRODUCTS:
        chk(f"{ptype} accounts", q(f"SELECT count(*) FROM {bdp}segmentation_account_scenario WHERE product_type='{ptype}'"), count)
    chk("joint accounts", q(f"SELECT count(DISTINCT account_id) FROM {bdp}segmentation_relationship_scenario WHERE ownership_type='JOINT'"), sum(p[2] for p in PRODUCTS))
    chk("joint mortgages", q(f"""SELECT count(DISTINCT r.account_id) FROM {bdp}segmentation_relationship_scenario r JOIN {bdp}segmentation_account_scenario a USING (account_id)
                                 WHERE r.ownership_type='JOINT' AND a.product_type='MORTGAGE'"""), 40)
    chk("balance history covers savings only", q(f"""SELECT count(DISTINCT h.account_id) FROM {bdp}segmentation_balance_history_scenario h
                                                      JOIN {bdp}segmentation_account_scenario a USING (account_id) WHERE a.product_type='SAVINGS'"""), 960)
    chk("holder shares sum to 1 per account", q(f"""SELECT count(*) FROM (SELECT account_id, round(sum(balance_attribution_share),4) s
                                                    FROM {bdp}segmentation_relationship_scenario GROUP BY 1) WHERE s <> 1"""), 0)
    chk("relationships point at known customers", q(f"""SELECT count(*) FROM {bdp}segmentation_relationship_scenario r
                                                        LEFT JOIN {bdp}segmentation_customer_scenario c USING (customer_id) WHERE c.customer_id IS NULL"""), 0)
    chk("customers are source parties", q(f"""SELECT count(*) FROM {bdp}segmentation_customer_scenario c WHERE customer_id NOT IN
                                              (SELECT party_id FROM customer_savings_source.personalcustdetails WHERE party_id IS NOT NULL)"""), 0)
    chk("last history month is the as-of date", q(f"SELECT max(month_end_date) FROM {bdp}segmentation_balance_history_scenario"), AS_OF.isoformat())
    fx = con.execute(f"""SELECT case_id, CASE WHEN holds IS NULL OR pending_debits IS NULL OR pending_credits IS NULL THEN 'incomplete'
                         WHEN round(bal_2_available - (bal_1_posted - holds - pending_debits + pending_credits), 2) = 0 THEN 'match' ELSE 'residual' END
                         FROM {bdp}h2_balance_scenario_fixture""").fetchall()
    outcome = {}
    for _, o in fx: outcome[o] = outcome.get(o, 0) + 1
    chk("H2 fixture outcomes", outcome, {"match": 5, "residual": 1, "incomplete": 1})
    return out


def build(seed=20261206):
    """Phase 1 + 2: source/baseline data with scenarios planted, then the segmentation inputs and H2 fixture."""
    from . import gen
    parties, counts, manifest = gen.build(seed)
    con = gen.connect(); build_inputs(con, parties); con.close()
    return parties, counts, manifest


def build_derived(con):
    for f in ("account_profile", "customer_profile", "relationship_profile", "cross_dimension", "segment_summary"):
        con.executescript((SQL / f"{f}.sql").read_text())
    con.commit()


def validate(con):
    """Runbook section 5 (input grains) and section 11 (derived outputs + reconciliation)."""
    q = lambda s: con.execute(s).fetchone()
    keys = {"segmentation_customer_scenario": "customer_id", "segmentation_account_scenario": "account_id", "segmentation_relationship_scenario": "relationship_id",
            "segmentation_balance_history_scenario": "account_id || '|' || month_offset"}
    grains = []
    for t, k in keys.items():
        rows, distinct = q(f"SELECT count(*), count(DISTINCT {k}) FROM business_data_profiling.{t}")
        grains.append({"object": t, "rows": rows, "distinct_keys": distinct, "expected": EXPECTED[t], "status": "pass" if rows == distinct == EXPECTED[t] else "fail"})
    derived = []
    for t, k in (("customer_segmentation_scenario", "customer_id"), ("account_segmentation_profile_scenario", "account_id"),
                 ("customer_account_profile_scenario", "relationship_id"), ("cross_dimension_profile_scenario", None), ("customer_segment_summary", None)):
        rows = q(f"SELECT count(*) FROM business_data_profiling.{t}")[0]
        distinct = q(f"SELECT count(DISTINCT {k}) FROM business_data_profiling.{t}")[0] if k else rows
        derived.append({"object": t, "rows": rows, "distinct_keys": distinct, "status": "pass" if rows == distinct and rows > 0 else "fail"})
    cust_sav, acct_sav = q("""SELECT (SELECT round(sum(attributed_savings_balance_gbp),2) FROM business_data_profiling.customer_segmentation_scenario),
                                     (SELECT round(sum(current_balance_gbp),2) FROM business_data_profiling.segmentation_account_scenario WHERE product_type='SAVINGS')""")
    rel_att, acct_all, rel_naive = q("""SELECT (SELECT round(sum(attributed_balance_gbp),2) FROM business_data_profiling.customer_account_profile_scenario),
                                               (SELECT round(sum(current_balance_gbp),2) FROM business_data_profiling.segmentation_account_scenario),
                                               (SELECT round(sum(current_balance_gbp),2) FROM business_data_profiling.customer_account_profile_scenario)""")
    recon = [{"control": "Customer attributed savings = account savings balance", "left": cust_sav, "right": acct_sav, "diff": round(cust_sav - acct_sav, 2)},
             {"control": "Relationship attributed balance = account balance", "left": rel_att, "right": acct_all, "diff": round(rel_att - acct_all, 2)},
             {"control": "Naive sum over holder rows (must NOT be used)", "left": rel_naive, "right": acct_all, "diff": round(rel_naive - acct_all, 2), "expect_nonzero": True}]
    tol = 0.01 * q("SELECT count(*) FROM business_data_profiling.segmentation_relationship_scenario WHERE ownership_type='JOINT'")[0]
    for r in recon:
        r["tolerance"] = 0 if r.get("expect_nonzero") else tol          # 1p rounding per joint holder row
        r["status"] = ("warn" if r["diff"] else "pass") if r.get("expect_nonzero") else ("pass" if abs(r["diff"]) <= tol else "fail")
    return {"grains": grains, "derived": derived, "reconciliation": recon}


if __name__ == "__main__":
    import sys
    from . import gen
    build()
    con = gen.connect(); res = validate_inputs(con)
    for r in res: print(f"{r['status'].upper():5} {r['check']:48} {r['got']}" + ("" if r["status"] == "pass" else f"  (expected {r['expected']})"))
    bad = [r for r in res if r["status"] != "pass"]; print(f"\n{len(res) - len(bad)}/{len(res)} checks pass"); sys.exit(1 if bad else 0)
