"""Scenario framework (SPEC §3): load scenarios/*.toml, validate them (`check`), and plant their data
through the injector library (`apply`). `verify` (injected -> detected -> mapped -> reconciled) lives in smig/verify.py;
the SIGNALS table below is the contract the profiler implements.

    python -m smig.scenarios list
    python -m smig.scenarios check
    python -m smig.scenarios verify      (after run-all)
"""
import json, pathlib, string, sys, tomllib
from . import injectors as inj
from .gen import SOURCE, BASELINE, TARGET

ROOT = pathlib.Path(__file__).resolve().parent.parent
SCENARIO_DIR = ROOT / "scenarios"
STATUS_LABELS = ["Observed risk", "Scenario tested · source open", "Fixture tested"]
TAXONOMY = ["Candidate / key review", "Key role decision", "Type conversion", "Semantic candidate", "Code / type mapping",
            "Layer / code review", "Low confidence", "Ambiguous", "Unmapped", "Open mapping"]
OUTCOMES = ["loaded", "transformed", "nullified", "collapsed", "held", "rejected", "control", "n/a"]
EXPECT = ["equals_planted", "min_planted", "accounted", "n/a"]
UI_TABS = ["readout", "profile", "mapping", "segmentation", "hypotheses", "reconcile", "scenarios"]
COMMON = ["signal_value", "planted", "rows", "distinct_keys", "affected_keys", "table", "column"]
SIGNALS = {  # signal -> extra placeholders its detector provides
 "grain.exact_repeat_rows": ["raw_join_pairs", "max_rows_per_key"],
 "grain.conflicting_keys": ["conflicting_attribute"],
 "grain.multi_version_keys": ["exact_repeats", "effective_dates_present"],
 "validity.strict_vs_aware": ["nonnull", "strict_pass", "aware_pass", "unparseable", "formats_found", "century_inferred"],
 "validity.pattern": ["nonnull", "pattern_pass", "spaced", "masked", "invalid_prefix", "temporary"],
 "validity.type": ["nonnull", "numeric_castable", "leading_zero", "alphanumeric"],
 "crosswalk.unmapped": ["distinct_codes", "variant_count", "variant_rows", "unmapped_values", "unmapped_rows"],
 "completeness.blank": ["nulls", "blanks"],
 "join.key_match": ["cdm_distinct", "ets_distinct", "ets_missing", "ets_collisions"],
 "join.orphans": ["orphans", "conflicting_keys"],
 "mapping.layer_tiebreak": ["chosen_column", "chosen_validity", "rejected_column", "rejected_validity"],
 "mapping.unmapped": ["unmapped_fields"],
 "refdata.symmetric_diff": ["source_values", "target_codes", "symmetric_difference", "mapped", "unmapped_labels"],
 "hypothesis.joint_double_count": ["relationship_sum", "account_sum", "savings_uplift", "joint_accounts", "mortgage_relationship_sum",
                                   "mortgage_account_sum", "mortgage_uplift", "joint_mortgages"],
 "hypothesis.h2_fixture": ["cases", "match", "residual", "incomplete"],
 "consolidation.category_gap": ["target_field", "source_columns", "accepted_categories", "unaccepted_categories", "with_number", "multi_number",
                                "numbers_dropped", "unaccepted_only", "unaccepted_mobile_shape", "unaccepted_other_shape", "no_number"],
}
TABLES = {**{f"customer_savings_source.{t}": c for t, c in SOURCE.items()},
          **{f"customer_savings_source.{t}": c.split() for t, c in BASELINE.items()}}
REFDATA_TABLES = {"customer_savings_source.demo_region_code_map"}
ANALYTIC_TABLES = {f"business_data_profiling.{t}" for t in (
    "segmentation_customer_scenario", "segmentation_account_scenario", "segmentation_relationship_scenario", "segmentation_balance_history_scenario",
    "customer_segmentation_scenario", "account_segmentation_profile_scenario", "customer_account_profile_scenario",
    "cross_dimension_profile_scenario", "customer_segment_summary", "h2_balance_scenario_fixture")}
TARGET_FIELDS = {f"{t}.{c}" for t, cols in TARGET.items() for c in cols.split()}


def load(directory=SCENARIO_DIR):
    out = []
    for f in sorted(directory.glob("*.toml")):
        with open(f, "rb") as fh: s = tomllib.load(fh)
        s["_file"] = f.name
        d = s.get("data", {})
        if "steps" not in d and d.get("inject") and d["inject"] != "none":                    # shorthand: one injector at [data] level
            d["steps"] = [{k: d[k] for k in ("inject", "rate", "params") if k in d}]
        for st in d.get("steps", []): st.setdefault("table", d.get("table")); st.setdefault("params", {})
        out.append(s)
    return out


def check(scenarios):
    """Return {scenario id: [problems]}; an empty list means the scenario is valid."""
    res, orders, ids = {}, {}, {}
    for s in scenarios:
        p = []; sid = s.get("id", s["_file"])
        for k in ("id", "title", "persona", "status_label", "business_question"):
            if not s.get(k): p.append(f"missing '{k}'")
        if s.get("status_label") and s["status_label"] not in STATUS_LABELS: p.append(f"status_label must be one of {STATUS_LABELS}")
        if sid in ids: p.append(f"duplicate id (also in {ids[sid]})")
        ids[sid] = s["_file"]
        d = s.get("data", {})
        if not d.get("table"): p.append("data.table is required")
        if d.get("inject") == "none":
            if d.get("table") not in set(TABLES) | ANALYTIC_TABLES: p.append(f"data.table '{d.get('table')}' is not a known source or profiling table")
        elif not d.get("steps"): p.append("data needs `inject` or [[data.steps]] (use inject = \"none\" for existing data)")
        for i, st in enumerate(d.get("steps", []), 1):
            name, table = st.get("inject"), st.get("table") or ""
            if name not in inj.INJECTORS: p.append(f"step {i}: unknown injector '{name}' (known: {', '.join(inj.INJECTORS)})"); continue
            fn, phase, unit, req, opt, _ = inj.INJECTORS[name]
            if table not in TABLES and table not in REFDATA_TABLES: p.append(f"step {i}: unknown table '{table}'"); continue
            if name == "value_set_gap" and table not in REFDATA_TABLES: p.append(f"step {i}: value_set_gap writes reference tables, not '{table}'")
            if unit == "keys" and table.split(".")[1] not in inj.TABLE_KEYS: p.append(f"step {i}: '{table}' has no business key for row injectors")
            params = st.get("params", {})
            for r in req:
                if r not in params: p.append(f"step {i}: {name} needs params.{r}")
            for k in params:
                if k not in req + opt: p.append(f"step {i}: {name} has no param '{k}' (allowed: {', '.join(req + opt)})")
            cols = TABLES.get(table, [])
            for k in ("column", "raw_column", "norm_column", "from_column", "to_column"):
                if k in params and params[k] not in cols: p.append(f"step {i}: column '{params[k]}' not in {table}")
            for c in list(params.get("vary", [])) + list(params.get("require_blank", [])):
                if c not in cols: p.append(f"step {i}: vary column '{c}' not in {table}")
            if name not in ("mixed_date_formats", "value_set_gap", "orphan_keys", "null_vs_blank", "type_risk"):
                r = st.get("rate")
                if not isinstance(r, (int, float)) or not 0 < r <= 1: p.append(f"step {i}: rate must be in (0, 1]")
            if name == "mixed_date_formats":
                bad = [m for m in params.get("formats", {}) if m not in inj.DATE_MASKS]
                if bad: p.append(f"step {i}: unknown date masks {bad} (known: {', '.join(inj.DATE_MASKS)})")
                if sum(params.get("formats", {}).values()) + params.get("sentinel_rate", 0) + params.get("invalid_rate", 0) > 1: p.append(f"step {i}: shares exceed 1")
        pr = s.get("profile", {}); sig = pr.get("signal")
        if sig not in SIGNALS: p.append(f"profile.signal '{sig}' unknown (known: {', '.join(SIGNALS)})")
        ex = pr.get("expect", {})
        for k in ex:
            if k not in ("min", "max", "equals_planted"): p.append(f"profile.expect has unknown key '{k}'")
        ins = s.get("insight", {})
        for k in ("text", "decision_ask", "owner"):
            if not ins.get(k): p.append(f"insight.{k} is required")
        allowed = set(COMMON + SIGNALS.get(sig, []))
        for _, field, _, _ in string.Formatter().parse(ins.get("text", "")):
            if field and field not in allowed: p.append(f"insight.text placeholder '{{{field}}}' not provided by {sig} (allowed: {', '.join(sorted(allowed))})")
        m = s.get("mapping", {})
        for t in m.get("targets", []):
            if t not in TARGET_FIELDS: p.append(f"mapping target '{t}' is not a BA000/BA001/BC001 field")
        if m.get("targets") and m.get("category") not in TAXONOMY: p.append(f"mapping.category must be one of {TAXONOMY}")
        rc = s.get("reconcile", {}); oc = rc.get("outcome")
        for o in (oc if isinstance(oc, list) else [oc]):
            if o not in OUTCOMES: p.append(f"reconcile.outcome '{o}' must be in {OUTCOMES}")
        if rc.get("expect") not in EXPECT: p.append(f"reconcile.expect must be one of {EXPECT}")
        if "control" in (oc if isinstance(oc, list) else [oc]) and not all(isinstance(c, str) for c in rc.get("controls") or [None]):
            p.append("reconcile.controls must name the reconciliation controls that prove a 'control' outcome")
        dm = s.get("demo", {})
        if not isinstance(dm.get("order"), int): p.append("demo.order must be an integer")
        elif dm["order"] in orders: p.append(f"demo.order {dm['order']} already used by {orders[dm['order']]}")
        else: orders[dm["order"]] = sid
        if not dm.get("prompt"): p.append("demo.prompt is required")
        if (dm.get("ui") or "").split("/")[0] not in UI_TABS: p.append(f"demo.ui must start with one of {UI_TABS}")
        res[sid] = p
    return res


def apply(rows, scenarios, seed=20261206):
    """Plant every scenario's data into `rows` ({table: [dict]}), in place. Returns the manifest (ground truth)."""
    import random
    ctx = inj.Ctx(rows); manifest = []
    steps = [(s, i, st) for s in sorted(scenarios, key=lambda x: x["id"]) for i, st in enumerate(s["data"].get("steps", []), 1)]
    ordered = ([x for x in steps if inj.INJECTORS[x[2]["inject"]][1] == "A"] +
               sorted([x for x in steps if inj.INJECTORS[x[2]["inject"]][1] == "B"], key=lambda x: inj.ROW_ORDER.index(x[2]["inject"])))
    for s, i, st in ordered:
        table = st["table"].split(".")[1]
        rows.setdefault(table, [])
        R = random.Random(f"{seed}:{s['id']}:{i}")
        result = inj.INJECTORS[st["inject"]][0](R, ctx, table, st.get("rate"), **st["params"])
        manifest.append({"scenario": s["id"], "step": i, "table": st["table"], "inject": st["inject"],
                         "planted": result.get("rows_added", 0) + result.get("values_changed", 0), **result})
    return manifest


def _main(argv):
    cmd = argv[1] if len(argv) > 1 else "list"
    sc = load()
    if cmd == "list":
        for s in sorted(sc, key=lambda x: x.get("demo", {}).get("order", 99)):
            steps = ", ".join(st["inject"] for st in s["data"].get("steps", [])) or "none"
            print(f"{s['id']:4} #{s.get('demo', {}).get('order', '?'):<3} {s['title']:46} {s['status_label']:31} inject: {steps}")
        return 0
    if cmd == "check":
        res = check(sc); bad = {k: v for k, v in res.items() if v}
        for k, v in res.items():
            print(f"{'PASS' if not v else 'FAIL'}  {k}")
            for x in v: print(f"        - {x}")
        print(f"\n{len(res) - len(bad)}/{len(res)} scenarios valid"); return 1 if bad else 0
    if cmd == "injectors":
        for n, (_, ph, unit, req, opt, desc) in inj.INJECTORS.items():
            print(f"{n:34} phase {ph}  per {unit:4}  params: {', '.join(req) + (' [' + ', '.join(opt) + ']' if opt else '')}\n{'':34} {desc}")
        return 0
    if cmd == "verify":
        from . import verify
        return verify.main()
    if cmd == "signals":
        for k, v in SIGNALS.items(): print(f"{k:32} {', '.join(COMMON + v)}")
        return 0
    print("usage: python -m smig.scenarios [list|check|verify|injectors|signals]"); return 2


if __name__ == "__main__": sys.exit(_main(sys.argv))
