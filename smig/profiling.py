"""Phase 4 - business data profiling of the VM source and the CIS baseline snapshots (SPEC §1.3, §2.3, §2.11).

Detection reads only the data. A scenario tells the profiler *where* to look (its table and columns), never what
was planted: out/scenario_manifest.json is not read here (planted vs detected is `scenario verify`, phase 9b).

    python -m smig.profiling        # writes out/profile.json, out/checks.json, out/signals.json

profile.json  per table: column profiles (NULL vs blank, validity, patterns, inferred type; PII shown as shapes only),
              grain card, freshness verdict; joins with raw vs distinct-key pair counts; runbook §10 baseline checks.
checks.json   cross-table business rules with severity. Counts only, no sample keys.
signals.json  each scenario's signal values (the SIGNALS contract in smig/scenarios.py) and its insight text filled in.
"""
import json, re, string
from collections import Counter, defaultdict
from . import gen, reference as ref
from .injectors import TABLE_KEYS
from .reference import blank, parse_date          # re-exported for older callers
from .metadata import MD

SRC = "customer_savings_source"
BDP = "business_data_profiling"
PROFILED = ["personalcustdetails", "ets_idv_sample_file", "prep_cust_details", "paf_address_cleansed",
            "baseline_ba000", "baseline_ba001", "baseline_bc001"]
PROVENANCE = {"data_status": "SIMULATED_SCENARIO", "as_of": gen.AS_OF.isoformat(),
              "note": "Simulated VM-aligned source and CIS-aligned baseline; findings demonstrate the method, not live-source facts."}
JOINS = [  # (name, left table, left key, right table, right key, purpose)
    ("personal_idv", "personalcustdetails", "party_id", "ets_idv_sample_file", "party_id", "IDV decision per party"),
    ("personal_prep_cdm", "personalcustdetails", "party_id", "prep_cust_details", "cdm_party_id", "CDM key to the prepared layer"),
    ("personal_address", "personalcustdetails", "party_id", "paf_address_cleansed", "party_id", "PAF address per party"),
    ("ba000_ba001", "baseline_ba000", "CUSNBR", "baseline_ba001", "PARTY_ID", "runbook §10: BA000 -> BA001 join integrity"),
    ("bc001_ba001", "baseline_bc001", "PARTY_ID", "baseline_ba001", "PARTY_ID", "runbook §10: BC001 -> BA001 join integrity"),
    ("personal_baseline", "personalcustdetails", "party_id", "baseline_ba001", "PARTY_ID", "source parties already in the CIS baseline"),
]
PARTNER = {"personalcustdetails": "personal_address", "paf_address_cleansed": "personal_address", "ets_idv_sample_file": "personal_idv",
           "prep_cust_details": "personal_prep_cdm", "baseline_ba000": "ba000_ba001", "baseline_ba001": "ba000_ba001", "baseline_bc001": "bc001_ba001"}


# the business-rule catalogue (metadata/business_rules.yaml): id -> (rule, table, column, severity, review). Profiler.checks counts each one
CHECK_RULES = {k: (r["rule"], r["table"], r["column"], r["severity"], r["review"]) for k, r in MD["business_rules"].items()}


def shape(v, collapse=False):
    s = re.sub(r"[A-Za-z]", "A", re.sub(r"\d", "9", str(v)))
    return re.sub(r"(A)A+|(9)9+", lambda m: (m.group(1) or m.group(2)) + "+", s) if collapse else s


def pct(n, d): return round(100.0 * n / d, 1) if d else 0.0


class Profiler:
    def __init__(self, con):
        self.con = con; self._rows = {}; self._grain = {}; self._joins = {}

    def rows(self, table):
        if table not in self._rows:
            cur = self.con.execute(f'SELECT * FROM {SRC}."{table}"')
            cols = [d[0] for d in cur.description]
            self._rows[table] = (cols, [dict(zip(cols, r)) for r in cur.fetchall()])
        return self._rows[table]

    # ---------------------------------------------------------------- columns
    def column(self, table, col):
        cols, rows = self.rows(table)
        vals = [r[col] for r in rows]
        nulls = sum(v is None for v in vals); blanks = sum(isinstance(v, str) and v.strip() == "" for v in vals)
        pop = [v for v in vals if not blank(v)]
        pii = ref.PII.get(col)
        out = {"column": col, "rows": len(vals), "nulls": nulls, "blanks": blanks, "populated": len(pop),
               "completeness_pct": pct(len(pop), len(vals)), "distinct": len(set(pop)), "pii": pii, "inferred_type": self._infer(pop)}
        pats = Counter(shape(v, collapse=pii in ("name", "address") and not str(v).isdigit()) for v in pop)
        out["patterns"] = [{"pattern": p, "count": n} for p, n in pats.most_common(5)]
        out["pattern_count"] = len(pats)
        if col in ref.VALIDITY:
            desc, fn = ref.VALIDITY[col]; ok = sum(1 for v in pop if fn(v))
            out["validity"] = {"rule": desc, "checked": len(pop), "pass": ok, "fail": len(pop) - ok, "pass_pct": pct(ok, len(pop))}
        if not pii:
            out["top_values"] = [{"value": v, "count": n} for v, n in Counter(pop).most_common(8)]
        if col in ref.CROSSWALKS:
            out["crosswalk"] = self.crosswalk(table, col)
        return out

    @staticmethod
    def _infer(pop):
        if not pop: return "empty"
        n = len(pop)
        if sum(isinstance(v, int) or re.fullmatch(r"-?\d+", str(v)) is not None for v in pop) >= .95 * n:
            return "integer (8-digit date)" if all(len(str(v)) == 8 and parse_date(str(v), {"y": "%Y%m%d"})[0] for v in pop) else "integer"
        if sum(parse_date(v)[0] is not None for v in pop) >= .5 * n: return "date-like text"
        if len(set(pop)) <= 25: return "code"
        return "text"

    def crosswalk(self, table, col):
        _, rows = self.rows(table); xw = ref.CROSSWALKS[col]["map"]
        c = Counter(r[col] for r in rows if not blank(r[col]))
        canonical = {k for k, v in xw.items() if k == v}
        variants = {k: n for k, n in c.items() if k in xw and k not in canonical}
        unmapped = {k: n for k, n in c.items() if k not in xw}
        return {"target": ref.CROSSWALKS[col]["target"], "distinct_codes": len(c), "canonical_rows": sum(n for k, n in c.items() if k in canonical),
                "variant_count": len(variants), "variant_rows": sum(variants.values()),
                "unmapped_values": sorted(unmapped), "unmapped_rows": sum(unmapped.values())}

    # ---------------------------------------------------------------- grain
    def grain(self, table):
        if table in self._grain: return self._grain[table]
        cols, rows = self.rows(table); key = TABLE_KEYS[table]
        by_key = defaultdict(list)
        for r in rows:
            if not blank(r[key]): by_key[r[key]].append(r)
        full = Counter(tuple(r[c] for c in cols) for r in rows)
        exact = sum(n - 1 for n in full.values())
        repeating = {k for k, rs in by_key.items() if len(rs) > 1}
        conflicting, diff_cols = set(), Counter()
        for k in repeating:
            distinct = {tuple(r[c] for c in cols) for r in by_key[k]}
            if len(distinct) > 1:
                conflicting.add(k)
                for c in cols:
                    if len({r[c] for r in by_key[k]}) > 1: diff_cols[c] += 1
        g = {"key": key, "rows": len(rows), "distinct_keys": len(by_key), "null_or_blank_keys": sum(blank(r[key]) for r in rows),
             "exact_repeat_rows": exact, "repeating_keys": len(repeating), "max_rows_per_key": max((len(v) for v in by_key.values()), default=0),
             "conflicting_keys": len(conflicting), "conflicting_attributes": dict(diff_cols.most_common()),
             "verdict": ("unique record key" if not repeating else
                         "repeated keys: exact repeats only - collapse after the grain rule is agreed" if not conflicting else
                         "repeated keys with conflicting attributes - needs a current-record rule")}
        self._grain[table] = g
        return g

    def freshness(self, table):
        cols, rows = self.rows(table)
        found = []
        for c in cols:
            if ref.TEMPORAL_RE.search(c):
                found.append({"column": c, "distinct_values": len({r[c] for r in rows if not blank(r[c])})})
        if not found: verdict, ok = "No effective date or load sequence: history and duplicate loads cannot be told apart.", False
        elif all(f["distinct_values"] <= 1 for f in found): verdict, ok = "One load timestamp only: a single snapshot, no history to assess.", False
        else: verdict, ok = "Temporal columns vary: record history is assessable.", True
        return {"temporal_columns": found, "history_assessable": ok, "verdict": verdict}

    # ---------------------------------------------------------------- joins
    def join(self, name):
        if name in self._joins: return self._joins[name]
        _, lt, lk, rt, rk, purpose = next(j for j in JOINS if j[0] == name)
        lrows, rrows = self.rows(lt)[1], self.rows(rt)[1]
        lc = Counter(r[lk] for r in lrows if not blank(r[lk])); rc = Counter(r[rk] for r in rrows if not blank(r[rk]))
        matched = set(lc) & set(rc)
        j = {"join": name, "purpose": purpose, "left": f"{lt}.{lk}", "right": f"{rt}.{rk}", "left_rows": len(lrows), "right_rows": len(rrows),
             "left_keys": len(lc), "right_keys": len(rc), "matched_keys": len(matched), "left_match_pct": pct(len(matched), len(lc)),
             "left_only_keys": len(set(lc) - matched), "right_only_keys": len(set(rc) - matched),
             "right_orphan_rows": sum(n for k, n in rc.items() if k not in lc),
             "raw_pairs": sum(lc[k] * rc[k] for k in matched), "distinct_key_pairs": len(matched)}
        j["fan_out"] = round(j["raw_pairs"] / j["distinct_key_pairs"], 2) if matched else 0
        self._joins[name] = j
        return j

    # ---------------------------------------------------------------- runbook §10 on the baseline snapshots
    def baseline_checks(self):
        q = lambda s: self.con.execute(s).fetchone()
        b = f"{SRC}.baseline_"
        out = {"BA000": dict(zip(("physical_rows", "distinct_customer_keys", "blank_customer_keys"), q(
                   f"SELECT count(*), count(DISTINCT CUSNBR), sum(CUSNBR IS NULL OR trim(CAST(CUSNBR AS TEXT)) = '') FROM {b}ba000"))),
               "BA001": dict(zip(("physical_rows", "distinct_party_keys", "blank_party_keys", "null_birth_dates", "null_nin"), q(
                   f"""SELECT count(*), count(DISTINCT PARTY_ID), sum(PARTY_ID IS NULL OR trim(CAST(PARTY_ID AS TEXT)) = ''),
                              sum(DTEBIR IS NULL), sum(NINNBR IS NULL) FROM {b}ba001"""))),
               "BC001": dict(zip(("physical_rows", "distinct_party_keys", "blank_party_keys", "null_districts"), q(
                   f"SELECT count(*), count(DISTINCT PARTY_ID), sum(PARTY_ID IS NULL OR trim(CAST(PARTY_ID AS TEXT)) = ''), sum(ADRDCT IS NULL) FROM {b}bc001")))}
        out["BA000_to_BA001"] = dict(zip(("customer_keys", "matched_customer_keys"), q(
            f"""SELECT count(DISTINCT b.CUSNBR), count(DISTINCT CASE WHEN p.PARTY_ID IS NOT NULL THEN b.CUSNBR END)
                FROM {b}ba000 b LEFT JOIN {b}ba001 p ON b.CUSNBR = p.PARTY_ID""")))
        out["BC001_to_BA001"] = dict(zip(("address_rows", "unmatched_address_rows"), q(
            f"SELECT count(*), sum(p.PARTY_ID IS NULL) FROM {b}bc001 b LEFT JOIN {b}ba001 p ON b.PARTY_ID = p.PARTY_ID")))
        out["BC001_to_BA001"]["bc001_rows"] = q(f"SELECT count(*) FROM {b}bc001")[0]
        if out["BC001_to_BA001"]["address_rows"] != out["BC001_to_BA001"]["bc001_rows"]:
            out["BC001_to_BA001"]["note"] = ("The runbook query counts LEFT JOIN output rows: repeated BA001 keys multiply each address row, so "
                                             "address_rows exceeds the BC001 row count. Join on distinct keys before counting.")
        ba000 = self.rows("baseline_ba000")[1]; ba001 = self.rows("baseline_ba001")[1]; bc001 = self.rows("baseline_bc001")[1]
        out["shape"] = {"BA000 distinct LOAD_TIMESTAMP": len({r["LOAD_TIMESTAMP"] for r in ba000}),
                        "BA000 INCIDENTAL_PAN populated": sum(not blank(r["INCIDENTAL_PAN"]) for r in ba000),
                        "BA000 distinct CUSCAT": len({r["CUSCAT"] for r in ba000}), "BA000 distinct IDCHKSTA": len({r["IDCHKSTA"] for r in ba000}),
                        "BA001 NAMFST3 populated": sum(not blank(r["NAMFST3"]) for r in ba001),
                        "BA001 flags blank not NULL": sum(r["CUSINI"] == "" for r in ba001),
                        "BC001 ADRBLDNAM blank": sum(r["ADRBLDNAM"] == "" for r in bc001),
                        "BC001 ADRDPDDCT populated": sum(not blank(r["ADRDPDDCT"]) for r in bc001)}
        return out

    # ---------------------------------------------------------------- outputs
    def profile(self):
        tables = {}
        for t in PROFILED:
            cols, rows = self.rows(t)
            tables[t] = {"schema": SRC, "rows": len(rows), "columns": [self.column(t, c) for c in cols],
                         "grain": self.grain(t), "freshness": self.freshness(t)}
        return {"provenance": PROVENANCE, "tables": tables, "joins": [self.join(j[0]) for j in JOINS], "baseline_checks": self.baseline_checks()}

    def dob_plausibility(self):
        _, rows = self.rows("personalcustdetails"); bad = sentinel = 0
        for r in rows:
            v = r["date_of_birth"]
            if blank(v): continue
            if str(v) in ref.SENTINEL_DATES: sentinel += 1; continue
            d, _ = parse_date(v)
            if d is None: continue
            age = gen.AS_OF.year - d.year - ((gen.AS_OF.month, gen.AS_OF.day) < (d.month, d.day))
            if d > gen.AS_OF or not 16 <= age <= 110: bad += 1
        return bad, sentinel

    def checks(self):
        """Cross-table business rules. status: pass | fail (must be resolved) | review (needs a decision, not necessarily wrong)."""
        g = self.grain; j = self.join; out = []
        def add(cid, count, denominator):
            if cid not in CHECK_RULES: raise SystemExit(f"check {cid} is implemented in Profiler.checks but not listed in metadata/business_rules.yaml")
            rule, table, column, severity, review = CHECK_RULES[cid]
            out.append({"id": cid, "rule": rule, "table": table, "column": column, "severity": severity, "count": count,
                        "denominator": denominator, "status": "pass" if count == 0 else ("review" if review else "fail")})
        pc, ad, idv, prep = g("personalcustdetails"), g("paf_address_cleansed"), g("ets_idv_sample_file"), g("prep_cust_details")
        add("C01", pc["repeating_keys"], pc["distinct_keys"])
        add("C02", pc["conflicting_keys"], pc["distinct_keys"])
        add("C03", ad["conflicting_keys"], ad["distinct_keys"])
        add("C04", j("personal_idv")["right_orphan_rows"], idv["rows"])
        add("C05", idv["conflicting_keys"], idv["distinct_keys"])
        add("C06", j("personal_prep_cdm")["left_only_keys"], pc["distinct_keys"])
        _, prows = self.rows("prep_cust_details"); ets = Counter(r["ets_party_id"] for r in prows if not blank(r["ets_party_id"]))
        add("C07", sum(blank(r["ets_party_id"]) for r in prows) + sum(1 for n in ets.values() if n > 1), len(prows))
        add("C08", j("personal_address")["right_orphan_rows"], ad["rows"])
        bad, sentinel = self.dob_plausibility()
        add("C09", bad, pc["rows"])
        add("C10", sentinel, pc["rows"])
        add("C11", j("personal_address")["left_only_keys"], pc["distinct_keys"])
        add("C12", j("personal_idv")["left_only_keys"], pc["distinct_keys"])
        bc = self.baseline_checks()
        add("C13", bc["BA000_to_BA001"]["customer_keys"] - bc["BA000_to_BA001"]["matched_customer_keys"], bc["BA000_to_BA001"]["customer_keys"])
        add("C14", j("bc001_ba001")["left_only_keys"], g("baseline_bc001")["rows"])
        for t, k in (("baseline_ba000", "CUSNBR"), ("baseline_ba001", "PARTY_ID"), ("baseline_bc001", "PARTY_ID")):
            add(f"C{15 + PROFILED.index(t) - 4}", g(t)["repeating_keys"], g(t)["distinct_keys"])
        add("C18", j("personal_baseline")["left_only_keys"], pc["distinct_keys"])
        missing = sorted(set(CHECK_RULES) - {c["id"] for c in out})
        if missing: raise SystemExit(f"metadata/business_rules.yaml lists {', '.join(missing)} but Profiler.checks has no implementation")
        return {"provenance": PROVENANCE, "checks": out}


# ==================================================================== scenario signals (contract: smig/scenarios.py SIGNALS)
MONEY = {"relationship_sum", "account_sum", "savings_uplift", "mortgage_relationship_sum", "mortgage_account_sum", "mortgage_uplift"}


def _common(P, t, col=None):
    g = P.grain(t) if t in TABLE_KEYS else {}
    return {"table": t, "column": col, "rows": g.get("rows", len(P.rows(t)[1])), "distinct_keys": g.get("distinct_keys"),
            "affected_keys": g.get("repeating_keys")}


def sig_exact_repeats(P, s):
    g = P.grain(s["table"])
    return {**_common(P, s["table"]), "signal_value": g["exact_repeat_rows"], "max_rows_per_key": g["max_rows_per_key"],
            "raw_join_pairs": P.join(PARTNER[s["table"]])["raw_pairs"]}


def sig_conflicting(P, s):
    g = P.grain(s["table"]); attrs = g["conflicting_attributes"]
    return {**_common(P, s["table"], s.get("column")), "signal_value": g["conflicting_keys"], "affected_keys": g["conflicting_keys"],
            "conflicting_attribute": s.get("column") if s.get("column") in attrs else next(iter(attrs), "none")}


def sig_multi_version(P, s):
    g = P.grain(s["table"]); f = P.freshness(s["table"])
    return {**_common(P, s["table"]), "signal_value": g["conflicting_keys"], "affected_keys": g["conflicting_keys"],
            "exact_repeats": g["exact_repeat_rows"], "effective_dates_present": "yes" if f["history_assessable"] else "no"}


def sig_strict_vs_aware(P, s):
    _, rows = P.rows(s["table"]); pop = [r[s["column"]] for r in rows if not blank(r[s["column"]])]
    strict = sum(ref.strict_iso(v) for v in pop); fmts = Counter(); aware = 0
    for v in pop:
        d, m = parse_date(v)
        if d is not None and str(v) not in ref.SENTINEL_DATES: aware += 1; fmts[m] += 1
    return {**_common(P, s["table"], s["column"]), "signal_value": len(pop) - strict, "nonnull": len(pop), "strict_pass": strict,
            "aware_pass": aware, "unparseable": len(pop) - aware, "formats_found": ", ".join(f"{m} ({n})" for m, n in fmts.most_common()),
            "century_inferred": sum(n for m, n in fmts.items() if "%y" in ref.DATE_MASKS[m])}


def sig_pattern(P, s):
    _, rows = P.rows(s["table"]); pop = [str(r[s["column"]]) for r in rows if not blank(r[s["column"]])]
    ok = sum(ref.nin_valid(v) for v in pop)
    spaced = sum(1 for v in pop if " " in v and ref.nin_valid(v.replace(" ", "")))
    masked = sum(1 for v in pop if "*" in v)
    temporary = sum(1 for v in pop if ref.NIN_TEMP_RE.match(v))
    bad_prefix = sum(1 for v in pop if re.fullmatch(r"[A-Z]{2}\d{6}[A-D]", v) and v[:2] in ref.NIN_BAD_PREFIX)
    return {**_common(P, s["table"], s["column"]), "signal_value": len(pop) - ok, "nonnull": len(pop), "pattern_pass": ok,
            "spaced": spaced, "masked": masked, "invalid_prefix": bad_prefix, "temporary": temporary}


def sig_type(P, s):
    _, rows = P.rows(s["table"]); pop = [str(r[s["column"]]) for r in rows if not blank(r[s["column"]])]
    lz = sum(1 for v in pop if re.fullmatch(r"0\d+", v)); alnum = sum(1 for v in pop if re.fullmatch(r"\d+[A-Za-z]+", v))
    return {**_common(P, s["table"], s["column"]), "signal_value": lz + alnum, "nonnull": len(pop),
            "numeric_castable": sum(1 for v in pop if re.fullmatch(r"[1-9]\d*", v)), "leading_zero": lz, "alphanumeric": alnum}


def sig_crosswalk(P, s):
    x = P.crosswalk(s["table"], s["column"])
    return {**_common(P, s["table"], s["column"]), "signal_value": x["variant_rows"] + x["unmapped_rows"],
            **{k: x[k] for k in ("distinct_codes", "variant_count", "variant_rows", "unmapped_rows")},
            "unmapped_values": ", ".join(x["unmapped_values"]) or "none"}


def sig_blank(P, s):
    c = P.column(s["table"], s["column"])
    return {**_common(P, s["table"], s["column"]), "signal_value": c["blanks"], "nulls": c["nulls"], "blanks": c["blanks"]}


def sig_key_match(P, s):
    _, rows = P.rows(s["table"]); col = s.get("column") or "ets_party_id"
    ets = Counter(r[col] for r in rows if not blank(r[col]))
    missing = sum(blank(r[col]) for r in rows); collisions = sum(1 for n in ets.values() if n > 1)
    return {**_common(P, s["table"], col), "signal_value": missing + collisions, "cdm_distinct": P.grain(s["table"])["distinct_keys"],
            "ets_distinct": len(ets), "ets_missing": missing, "ets_collisions": collisions}


def sig_orphans(P, s):
    j = P.join(PARTNER[s["table"]]); g = P.grain(s["table"])
    return {**_common(P, s["table"], s.get("column")), "signal_value": j["right_orphan_rows"], "orphans": j["right_orphan_rows"],
            "conflicting_keys": g["conflicting_keys"]}


def sig_layer(P, s):
    _, rows = P.rows(s["table"]); res = {}
    for c in (s["params"]["raw_column"], s["params"]["norm_column"]):
        pop = [r[c] for r in rows if not blank(r[c])]
        res[c] = pct(sum(v in ref.ISO_3166_ALPHA2 for v in pop), len(pop))
    (chosen, cv), (rejected, rv) = sorted(res.items(), key=lambda kv: -kv[1])
    return {**_common(P, s["table"]), "signal_value": round(cv - rv, 1), "chosen_column": chosen, "chosen_validity": f"{cv}%",
            "rejected_column": rejected, "rejected_validity": f"{rv}%"}


def sig_unmapped(P, s):
    words = re.compile(r"(consent|marketing|sms|fax|contact|prefer|dnp|opt)", re.I)
    supported = [c for t in ("personalcustdetails", "ets_idv_sample_file", "prep_cust_details", "paf_address_cleansed")
                 for c in P.rows(t)[0] if words.search(c)]
    fields = [] if supported else s["targets"]
    return {**_common(P, s["table"]), "signal_value": len(fields), "unmapped_fields": ", ".join(fields) or "none"}


def sig_symmetric_diff(P, s):
    vals = {r["source_value"] for r in P.rows("demo_region_values")[1]}
    cmap = {r["source_value"]: r["target_code"] for r in P.rows("demo_region_code_map")[1]}
    codes = set(cmap.values()); unmapped = sorted(vals - set(cmap))
    return {"table": "demo_region_code_map", "column": None, "rows": len(vals), "distinct_keys": len(vals), "affected_keys": len(unmapped),
            "signal_value": len(unmapped), "source_values": len(vals), "target_codes": len(codes), "symmetric_difference": len(vals ^ codes),
            "mapped": len(vals & set(cmap)), "unmapped_labels": ", ".join(unmapped) or "none"}


def sig_joint(P, s):
    q = lambda sql: P.con.execute(sql).fetchone()
    rel, acct, joint = q(f"""SELECT round(sum(current_balance_gbp),2),
                                    (SELECT round(sum(current_balance_gbp),2) FROM {BDP}.segmentation_account_scenario WHERE product_type='SAVINGS'),
                                    count(DISTINCT CASE WHEN ownership_type='JOINT' THEN account_id END)
                             FROM {BDP}.customer_account_profile_scenario WHERE product_type='SAVINGS'""")
    mrel, macct, mjoint = q(f"""SELECT round(sum(a.current_credit_exposure_gbp),2),
                                       (SELECT round(sum(current_credit_exposure_gbp),2) FROM {BDP}.segmentation_account_scenario WHERE product_type='MORTGAGE'),
                                       count(DISTINCT CASE WHEN r.ownership_type='JOINT' THEN r.account_id END)
                                FROM {BDP}.segmentation_relationship_scenario r JOIN {BDP}.segmentation_account_scenario a USING (account_id)
                                WHERE a.product_type='MORTGAGE'""")
    return {"table": "customer_account_profile_scenario", "column": None, "rows": 1800, "distinct_keys": None, "affected_keys": joint + mjoint,
            "signal_value": round(rel - acct, 2), "relationship_sum": rel, "account_sum": acct, "savings_uplift": round(rel - acct, 2),
            "joint_accounts": joint, "mortgage_relationship_sum": mrel, "mortgage_account_sum": macct,
            "mortgage_uplift": round(mrel - macct, 2), "joint_mortgages": mjoint}


def sig_h2(P, s):
    rows = P.con.execute(f"""SELECT CASE WHEN holds IS NULL OR pending_debits IS NULL OR pending_credits IS NULL THEN 'incomplete'
                                    WHEN round(bal_2_available - (bal_1_posted - holds - pending_debits + pending_credits), 2) = 0 THEN 'match'
                                    ELSE 'residual' END FROM {BDP}.h2_balance_scenario_fixture""").fetchall()
    c = Counter(r[0] for r in rows)
    return {"table": "h2_balance_scenario_fixture", "column": None, "rows": len(rows), "distinct_keys": len(rows), "affected_keys": c["residual"] + c["incomplete"],
            "signal_value": c["residual"] + c["incomplete"], "cases": len(rows), "match": c["match"], "residual": c["residual"], "incomplete": c["incomplete"]}


def sig_category_gap(P, s):
    """Several category columns feed one target field that accepts only some categories (metadata: target `combine` + its crosswalk).
    Per party (first row per key): how many have a number, how many have more than one (the pick drops the rest), and how many
    have numbers only in categories the target does not accept, split by whether the value is mobile-shaped."""
    target = next(t for t in s["targets"] if "combine" in MD["target_dictionary"][t.split(".")[0]][t.split(".")[1]])
    tdef = MD["target_dictionary"][target.split(".")[0]][target.split(".")[1]]
    combine = tdef["combine"]; accepted = ref.CROSSWALKS[tdef["crosswalk"]]["map"]
    ok_cols = [c for c, cat in combine.items() if cat in accepted]; bad_cols = [c for c in combine if c not in ok_cols]
    mobile = ref.VALIDITY["mobile_phone"][1]
    t = s["table"]; key = TABLE_KEYS[t]; first = {}
    for r in P.rows(t)[1]:
        if not blank(r[key]): first.setdefault(r[key], r)
    have = {k: [c for c in combine if not blank(r[c])] for k, r in first.items()}
    only_bad = [k for k, cs in have.items() if cs and not set(cs) & set(ok_cols)]
    shaped = sum(1 for k in only_bad if any(mobile(first[k][c]) for c in bad_cols if not blank(first[k][c])))
    return {**_common(P, t), "affected_keys": len(only_bad), "signal_value": len(only_bad), "target_field": target.split(".")[1],
            "source_columns": ", ".join(combine), "accepted_categories": ", ".join(f"{c} ({v})" for c, v in accepted.items()),
            "unaccepted_categories": ", ".join(combine[c] for c in bad_cols), "with_number": sum(1 for cs in have.values() if cs),
            "multi_number": sum(1 for cs in have.values() if len(cs) > 1), "numbers_dropped": sum(max(0, len(cs) - 1) for cs in have.values()),
            "unaccepted_only": len(only_bad), "unaccepted_mobile_shape": shaped, "unaccepted_other_shape": len(only_bad) - shaped,
            "no_number": sum(1 for cs in have.values() if not cs)}


DETECTORS = {"grain.exact_repeat_rows": sig_exact_repeats, "grain.conflicting_keys": sig_conflicting, "grain.multi_version_keys": sig_multi_version,
             "validity.strict_vs_aware": sig_strict_vs_aware, "validity.pattern": sig_pattern, "validity.type": sig_type,
             "crosswalk.unmapped": sig_crosswalk, "completeness.blank": sig_blank, "join.key_match": sig_key_match, "join.orphans": sig_orphans,
             "mapping.layer_tiebreak": sig_layer, "mapping.unmapped": sig_unmapped, "refdata.symmetric_diff": sig_symmetric_diff,
             "hypothesis.joint_double_count": sig_joint, "hypothesis.h2_fixture": sig_h2, "consolidation.category_gap": sig_category_gap}


def subjects(s):
    """Where a scenario's signal is measured: each distinct (table, column) its data steps name, in order; the first is primary."""
    out, seen = [], set()
    for st in s["data"].get("steps", []):
        t = st["table"].split(".")[1]; p = st.get("params", {}); col = p.get("column")
        if (t, col) not in seen: seen.add((t, col)); out.append({"table": t, "column": col, "params": p})
    if not out: out.append({"table": s["data"]["table"].split(".")[1], "column": None, "params": {}})
    for o in out: o["targets"] = s.get("mapping", {}).get("targets", [])
    return out


def fmt(k, v):
    if v is None: return "n/a"
    if k in MONEY: return f"£{v:,.2f}"
    if isinstance(v, bool): return "yes" if v else "no"
    if isinstance(v, int): return f"{v:,}"
    if isinstance(v, float): return f"{v:,.2f}"
    return str(v)


def render(text, values):
    missing = []
    class D(dict):
        def __missing__(self, k): missing.append(k); return "{" + k + "}"
    return string.Formatter().vformat(text, (), D({k: fmt(k, v) for k, v in values.items()})), missing


def signals(P, scenarios):
    out = []
    for s in sorted(scenarios, key=lambda x: x["demo"]["order"]):
        det = DETECTORS[s["profile"]["signal"]]
        measured = []
        for subj in subjects(s):
            if s["profile"]["signal"] == "crosswalk.unmapped" and subj["column"] not in ref.CROSSWALKS: continue   # e.g. S17's postcode steps
            v = det(P, subj)
            measured.append({"table": subj["table"], "column": subj["column"], "values": v})
        primary = measured[0]
        text, missing = render(s["insight"]["text"], primary["values"])
        exp = s["profile"].get("expect", {}); val = primary["values"]["signal_value"]
        out.append({"scenario": s["id"], "order": s["demo"]["order"], "title": s["title"], "persona": s["persona"], "status_label": s["status_label"],
                    "signal": s["profile"]["signal"], "signal_value": val,
                    "detected": (val or 0) >= exp.get("min", 1) if "min" in exp else bool(val),
                    "subjects": measured, "insight": text, "unfilled": missing, "decision_ask": s["insight"]["decision_ask"],
                    "owner": s["insight"]["owner"], "mapping": s.get("mapping", {}), "ui": s["demo"]["ui"]})
    return {"provenance": PROVENANCE, "signals": out}


def run(con=None, scenarios=None):
    from . import scenarios as sc
    con = con or gen.connect(); P = Profiler(con)
    prof, chks, sigs = P.profile(), P.checks(), signals(P, scenarios or sc.load())
    for name, obj in (("profile", prof), ("checks", chks), ("signals", sigs)):
        (gen.OUT / f"{name}.json").write_text(json.dumps(obj, indent=1, default=str))
    return prof, chks, sigs


if __name__ == "__main__":
    import sys
    prof, chks, sigs = run()
    for t, d in prof["tables"].items():
        g = d["grain"]
        print(f"{t:22} rows {g['rows']:5}  keys {g['distinct_keys']:5}  exact repeats {g['exact_repeat_rows']:4}  repeating keys {g['repeating_keys']:4}"
              f"  conflicting {g['conflicting_keys']:4}  | {d['freshness']['verdict'][:40]}")
    print()
    for c in chks["checks"]: print(f"{c['status'].upper():6} {c['severity']:6} {c['id']} {c['rule']:72} {c['count']:>5} / {c['denominator']}")
    print()
    for s in sigs["signals"]:
        print(f"{s['scenario']} {'DETECTED' if s['detected'] else 'missed  '} {s['signal']:30} {s['insight']}")
        if s["unfilled"]: print(f"      unfilled placeholders: {s['unfilled']}")
    sys.exit(1 if any(s["unfilled"] or not s["detected"] for s in sigs["signals"]) else 0)
