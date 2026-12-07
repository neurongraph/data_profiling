"""Phase 7 - steward-gated migration workflow (SPEC §2.6, §2.9, §3.3).

    python -m smig.workflow run-all [--accept-all]     generate -> connect -> metadata -> segment -> profile -> propose -> hypotheses -> review (gate)
                                                       -> load -> reconcile -> verify -> export -> report
    python -m smig.workflow review                     list decisions still needed at the gate
    python -m smig.workflow review --accept BA001.SEX [--comment "..."] [--by name]   (also --reject, --defer; --reset)
    python -m smig.workflow <step>                     run one step
    python -m smig.workflow scenario list|check|injectors|signals

Every step appends to out/audit.jsonl. The load refuses to run while any mapping with a source is undecided.
Exit codes: 0 ok, 3 stopped at the steward gate, 1 a control or the PII scan failed.
"""
import argparse, datetime as dt, json, re, sys
from collections import Counter, defaultdict
from . import gen, metadata as md, segmentation as seg, profiling as pr, rules, hypotheses as hy, scenarios as sc, reference as ref, verify as vf, demo_script as ds
from .reference import blank

OUT = gen.OUT
ROOT = gen.OUT.parent
REPORT_JS = ROOT / "report_data.js"
DECISIONS = OUT / "decisions.json"
SRC, L2, BDP = "customer_savings_source", "customer_savings_l2", "business_data_profiling"
SUPPRESS_BELOW = 10
GATE_EXIT = 3
STALE = ["migration.db", "legacy_csv"]                          # artefacts of the earlier generic prototype
# outputs of the previous run: regenerating the data makes them describe data that no longer exists (decisions and the audit
# trail stay; a decision lapses by itself if its proposal changes)
RUN_OUTPUTS = ["connection.json", "metadata.json", "segmentation_checks.json", "profile.json", "checks.json", "signals.json", "mapping_proposed.json", "mapping_spec.csv",
               "hypotheses.json", "load_result.json", "reconciliation.json", "scenario_verify.json", "report.md"]


def audit(step, **kw):
    OUT.mkdir(exist_ok=True)
    with open(OUT / "audit.jsonl", "a") as fh:
        fh.write(json.dumps({"at": dt.datetime.now().isoformat(timespec="seconds"), "step": step, **kw}, default=str) + "\n")


def jdump(name, obj): (OUT / name).write_text(json.dumps(obj, indent=1, default=str)); return OUT / name
def jload(name): return json.loads((OUT / name).read_text())


# ==================================================================== steps 1-5
def step_generate(seed=20261206):
    import shutil
    for s in STALE + RUN_OUTPUTS:
        p = OUT / s
        if p.is_dir(): shutil.rmtree(p)
        elif p.exists(): p.unlink()
    parties, counts, manifest = seg.build(seed)
    audit("generate", seed=seed, rows=counts, scenario_steps=len(manifest)); print("generated", counts)
    return counts


def step_segment():
    con = gen.connect(); seg.build_derived(con); res = seg.validate(con); con.close()
    jdump("segmentation_checks.json", res)
    bad = [r["check"] for r in res if r["status"] == "fail"]
    audit("segment", checks=len(res), failed=bad); print(f"segmentation: {len(res)} checks, {len(bad)} failed")
    return res


def step_profile():
    prof, chks, sigs = pr.run()
    det = sum(s["detected"] for s in sigs["signals"])
    audit("profile", tables=len(prof["tables"]), checks_failing=sum(c["status"] == "fail" for c in chks["checks"]), scenarios_detected=det)
    print(f"profiled {len(prof['tables'])} tables; {det} findings raised")
    return prof


def step_propose():
    doc = rules.run()
    audit("propose", summary=doc["summary"]); print("proposed", doc["summary"])
    return doc


def step_hypotheses():
    doc = hy.run(); audit("hypotheses", ids=[h["id"] for h in doc["hypotheses"]]); print("hypotheses H1-H6 computed")
    return doc


# ==================================================================== steward gate
def _fingerprint(m): return f"{m['source']['table']}.{m['source']['column']}|{m['category']}" if m["source"] else None


def load_decisions():
    return json.loads(DECISIONS.read_text()).get("decisions", {}) if DECISIONS.exists() else {}


def gate_status():
    """(pending, open_without_source, valid decisions). A decision applies only while the proposal it was made on still stands."""
    maps = jload("mapping_proposed.json")["mappings"]; dec = load_decisions()
    valid = {t: d for t, d in dec.items() if any(m["target"] == t and _fingerprint(m) == d.get("fingerprint") for m in maps)}
    pending = [m for m in maps if m["source"] and m["target"] not in valid]
    open_items = [m for m in maps if not m["source"] and m["category"] == "Ambiguous"]
    return pending, open_items, valid


def record(target, decision, by="steward", comment=""):
    maps = {m["target"]: m for m in jload("mapping_proposed.json")["mappings"]}
    if target not in maps: raise SystemExit(f"unknown target {target}")
    m = maps[target]
    if not m["source"]: raise SystemExit(f"{target} has no proposed source ({m['category']}); nothing to {decision}")
    dec = load_decisions()
    dec[target] = {"decision": decision, "fingerprint": _fingerprint(m), "category": m["category"], "by": by, "comment": comment,
                   "at": dt.datetime.now().isoformat(timespec="seconds")}
    DECISIONS.write_text(json.dumps({"decisions": dec}, indent=1))
    audit("review", target=target, decision=decision, by=by, comment=comment)


def step_review(accept_all=False, by="steward", accept=(), reject=(), defer=(), comment="", reset=False):
    if reset and DECISIONS.exists(): DECISIONS.unlink(); audit("review", reset=True)
    for t in accept: record(t, "accept", by, comment)
    for t in reject: record(t, "reject", by, comment)
    for t in defer: record(t, "defer", by, comment)
    if accept_all:
        for m in gate_status()[0]:
            if m["category"] == "Low confidence":
                record(m["target"], "defer", "demo: --accept-all", "Low confidence: deferred until decision semantics are confirmed")
            else:
                record(m["target"], "accept", "demo: --accept-all", "bulk accept for the demo run")
    pending, open_items, valid = gate_status()
    print(f"steward gate: {len(valid)} decided, {len(pending)} pending, {len(open_items)} open (no source proposed)")
    for m in pending:
        print(f"  pending  {m['target']:18} {m['category']:24} {m['source']['table']}.{m['source']['column']}  flags: {', '.join(m['flags']) or '-'}")
    return pending


# ==================================================================== load
def _rows(con, table):
    cur = con.execute(f'SELECT * FROM {SRC}."{table}"'); cols = [d[0] for d in cur.description]
    return cols, [dict(zip(cols, r)) for r in cur.fetchall()]


def classify(cols, rows, key, valid_keys=None, held_parties=frozenset()):
    """Assign every source row to exactly one bucket. Returns (buckets per row as (bucket, reason), {key: loaded row}, held keys)."""
    out = [None] * len(rows); groups = defaultdict(list)
    for i, r in enumerate(rows):
        k = r[key]
        if blank(k): out[i] = ("rejected", "missing key")
        elif valid_keys is not None and k not in valid_keys: out[i] = ("rejected", "orphan key: no such party")
        else: groups[k].append(i)
    loaded, held = {}, set()
    for k, idx in groups.items():
        seen = {}
        for i in idx:
            sig = tuple(rows[i][c] for c in cols)
            if sig in seen: out[i] = ("collapsed", "exact repeat")
            else: seen[sig] = i
        firsts = list(seen.values())
        if len(firsts) > 1:
            diff = [c for c in cols if len({rows[i][c] for i in firsts}) > 1]
            for i in firsts: out[i] = ("held", "conflicting versions: " + ", ".join(diff))
            held.add(k)
        elif k in held_parties:
            out[firsts[0]] = ("held", "party held"); held.add(k)
        else:
            out[firsts[0]] = ("loaded", None); loaded[k] = rows[firsts[0]]
    return out, loaded, held


def step_load():
    pending, _, valid = gate_status()
    if pending:
        print(f"load refused: {len(pending)} mapping(s) await a steward decision (python -m smig.workflow review)")
        audit("load", refused=True, pending=len(pending)); return None
    maps = {m["target"]: m for m in jload("mapping_proposed.json")["mappings"]}
    accepted = {t for t, d in valid.items() if d["decision"] == "accept"}
    con = gen.connect()
    src = {t: _rows(con, t) for t in ("personalcustdetails", "ets_idv_sample_file", "prep_cust_details", "paf_address_cleansed")}
    pcols, prows = src["personalcustdetails"]
    party_keys = {r["party_id"] for r in prows if not blank(r["party_id"])}
    b_pc, parties, held_parties = classify(pcols, prows, "party_id")
    join_key = maps["BA001.PARTY_ID"].get("join_key", "prep_cust_details.cdm_party_id").split(".")[1]
    b_prep, prep, _ = classify(*src["prep_cust_details"], join_key, party_keys, frozenset(held_parties))
    b_idv, idv, _ = classify(*src["ets_idv_sample_file"], "party_id", party_keys, frozenset(held_parties))
    b_adr, adr, _ = classify(*src["paf_address_cleansed"], "party_id", party_keys, frozenset(held_parties))
    buckets = {"personalcustdetails": b_pc, "prep_cust_details": b_prep, "ets_idv_sample_file": b_idv, "paf_address_cleansed": b_adr}
    source_for = {"personalcustdetails": lambda k: parties.get(k), "prep_cust_details": lambda k: prep.get(k),
                  "ets_idv_sample_file": lambda k: idv.get(k), "paf_address_cleansed": lambda k: adr.get(k)}

    value_outcomes, value_reasons = {}, {}
    def build(ttable, keys):
        cols = gen.TARGET[ttable].split(); out = []
        for c in cols: value_outcomes[f"{ttable}.{c}"] = Counter(); value_reasons[f"{ttable}.{c}"] = Counter()
        for k in sorted(keys):
            row = {}
            for c in cols:
                t = f"{ttable}.{c}"; m = maps[t]; tdef = rules.TARGETS[ttable][c]
                if tdef["kind"] == "key": row[c] = k; value_outcomes[t]["loaded"] += 1; continue
                if t not in accepted:
                    row[c] = None; value_outcomes[t]["unmapped"] += 1; continue
                s = source_for[m["source"]["table"]](k)
                if s is None: row[c] = None; value_outcomes[t]["no_source_row"] += 1; continue
                v, o, why = rules.transform_fn(tdef)(rules.source_value(tdef, s, m["source"]["column"]))
                row[c] = v; value_outcomes[t][o] += 1
                if o == "nullified": value_reasons[t][why] += 1
            out.append(row)
        con.execute(f"DELETE FROM {L2}.{ttable}")
        con.executemany(f"INSERT INTO {L2}.{ttable} VALUES ({','.join('?' * len(cols))})", [[r[c] for c in cols] for r in out])
        return len(out)

    target_rows = {"BA000": build("BA000", parties), "BA001": build("BA001", parties), "BC001": build("BC001", adr)}

    # exception queue: aggregated counts only; held / rejected keys go to an internal detail table that is never exported
    con.execute(f"DELETE FROM {BDP}.exception_queue")
    con.execute(f"DROP TABLE IF EXISTS {BDP}.exception_detail")
    con.execute(f"CREATE TABLE {BDP}.exception_detail (source_table TEXT, business_key TEXT, bucket TEXT, reason TEXT)")
    target_of = {"personalcustdetails": "BA000/BA001", "prep_cust_details": "BA001", "ets_idv_sample_file": "BA000", "paf_address_cleansed": "BC001"}
    action = {"held": "steward decision required", "rejected": "cannot load: fix at source", "collapsed": "removed as exact repeat"}
    for t, bs in buckets.items():
        cols, rows = src[t]; key = join_key if t == "prep_cust_details" else "party_id"
        for (b, why), n in Counter(x for x in bs if x[0] != "loaded").items():
            con.execute(f"INSERT INTO {BDP}.exception_queue VALUES (?,?,?,?,?)", (target_of[t], t, why, action[b], n))
        con.executemany(f"INSERT INTO {BDP}.exception_detail VALUES (?,?,?,?)",
                        [(t, rows[i][key], b, why) for i, (b, why) in enumerate(bs) if b in ("held", "rejected")])
    for t, reasons in value_reasons.items():
        for why, n in reasons.items():
            con.execute(f"INSERT INTO {BDP}.exception_queue VALUES (?,?,?,?,?)", (t, maps[t]["source"]["table"], why, "value set NULL", n))
    con.commit(); con.close()
    res = {"target_rows": target_rows, "accepted_mappings": len(accepted),
           "buckets": {t: {f"{b}|{why or ''}": n for (b, why), n in Counter(bs).items()} for t, bs in buckets.items()},
           "value_outcomes": {t: dict(c) for t, c in value_outcomes.items()}, "value_reasons": {t: dict(c) for t, c in value_reasons.items() if c}}
    jdump("load_result.json", res)
    audit("load", target_rows=target_rows, accepted=len(accepted)); print("loaded", target_rows, f"using {len(accepted)} accepted mappings")
    return res


# ==================================================================== reconcile
def _parallel_run(con):
    """Migrated BA001 vs baseline_ba001, per party present in both (baseline de-duplicated: one row per key)."""
    fields = ("DTEBIR", "SEX", "MRTSTA", "CONTNBR", "CONTYP")
    mig = {r[0]: r[1:] for r in con.execute(f"SELECT PARTY_ID, {', '.join(fields)} FROM {L2}.BA001")}
    base = {r[0]: r[1:] for r in con.execute(f"SELECT DISTINCT PARTY_ID, {', '.join(fields)} FROM {SRC}.baseline_ba001")}
    res = []
    for i, f in enumerate(fields):
        both = [(mig[k][i], base[k][i]) for k in mig.keys() & base.keys()]
        compared = [(a, b) for a, b in both if a is not None and b is not None]
        agree = sum(a == b for a, b in compared)
        pairs = Counter((a, b) for a, b in compared if a != b)
        known = sum(n for (a, b), n in pairs.items() if f == "SEX" and a == "U")   # source says unknown where the baseline holds M/F
        unexplained = len(compared) - agree - known
        res.append({"field": f, "parties_in_both": len(both), "compared": len(compared), "agree": agree,
                    "agreement_pct": round(100 * agree / len(compared), 1) if compared else None,
                    "not_compared_null": len(both) - len(compared), "disagree_source_unknown": known, "unexplained": unexplained,
                    "status": "pass" if agree == len(compared) else ("explained" if unexplained == 0 else "fail"),
                    "explanation": ("" if agree == len(compared) else
                                    f"{known} parties have source code U (unknown) where the baseline holds M or F." if unexplained == 0 else
                                    "Disagreements not attributable to a known cause.")})
        lost = sum(1 for a, b in both if a is None and b is not None)
        res[-1]["migrated_null_baseline_has_value"] = lost
        if lost and rules.TARGETS["BA001"][f]["combine"]:
            res[-1]["explanation"] = ((res[-1]["explanation"] + " ") if res[-1]["explanation"] else "") + (
                f"{lost} parties load NULL where the baseline holds a value: CIS has a number for customers whose only source number is "
                f"in a category the target does not accept.")
    return res


def step_reconcile():
    lr = jload("load_result.json"); con = gen.connect(); controls = []
    def ctl(group, name, expected, actual, status=None, explanation="", **extra):
        st = status or ("pass" if expected == actual else "fail")
        controls.append({"group": group, "control": name, "expected": expected, "actual": actual, "status": st, "explanation": explanation, **extra})
    # 1. row identity per source table
    buckets_by_table = {}
    for t, bk in lr["buckets"].items():
        src_rows = con.execute(f'SELECT count(*) FROM {SRC}."{t}"').fetchone()[0]
        agg = Counter()
        for k, n in bk.items(): agg[k.split("|")[0]] += n
        buckets_by_table[t] = {"source_rows": src_rows, **{b: agg.get(b, 0) for b in ("loaded", "collapsed", "held", "rejected")},
                               "reasons": [{"bucket": k.split("|")[0], "reason": k.split("|")[1] or "-", "rows": n} for k, n in sorted(bk.items())]}
        tot = sum(agg.values())
        ctl("Row identity", f"{t}: source = loaded + collapsed + held + rejected", src_rows, tot,
            loaded=agg["loaded"], collapsed=agg["collapsed"], held=agg["held"], rejected=agg["rejected"], unexplained=src_rows - tot)
    # 2. target grain
    for t, key in (("BA000", "CUSNBR"), ("BA001", "PARTY_ID"), ("BC001", "PARTY_ID")):
        n, d = con.execute(f"SELECT count(*), count(DISTINCT {key}) FROM {L2}.{t}").fetchone()
        ctl("Target grain", f"{t}: one row per {key}", n, d)
    ctl("Target grain", "BA000 and BA001 load the same parties", lr["target_rows"]["BA001"], lr["target_rows"]["BA000"])
    ctl("Target grain", "Every BC001 party exists in BA001",
        0, con.execute(f"SELECT count(*) FROM {L2}.BC001 a LEFT JOIN {L2}.BA001 p USING (PARTY_ID) WHERE p.PARTY_ID IS NULL").fetchone()[0])
    # 3. value outcomes per field
    exq = Counter()
    for tt, srct, why, act, n in con.execute(f"SELECT target_table, source_table, reason, action, rows FROM {BDP}.exception_queue WHERE action = 'value set NULL'"):
        exq[tt] += n
    value_rows = []
    for f, o in lr["value_outcomes"].items():
        rows_t = lr["target_rows"][f.split(".")[0]]
        tot = sum(o.values())
        value_rows.append({"field": f, **{k: o.get(k, 0) for k in ("loaded", "transformed", "nullified", "unmapped", "no_source_row")},
                           "reasons": lr["value_reasons"].get(f, {})})
        if tot != rows_t or o.get("nullified", 0) != exq.get(f, 0):
            ctl("Value outcomes", f"{f}: outcomes = target rows and nullified = exceptions", [rows_t, exq.get(f, 0)], [tot, o.get("nullified", 0)])
    ctl("Value outcomes", "Every field's outcomes add up to its target rows and every NULLed value has an exception",
        len(value_rows), sum(1 for v in value_rows if sum(v[k] for k in ("loaded", "transformed", "nullified", "unmapped", "no_source_row"))
                             == lr["target_rows"][v["field"].split(".")[0]] and v["nullified"] == exq.get(v["field"], 0)))
    # 4. segmentation (runbook §11) - already computed by the segment step
    for r in json.loads((OUT / "segmentation_checks.json").read_text()):
        ctl("Segmentation (runbook §5 / §11)", r["check"], r["expected"], r["got"], "explained" if r["status"] == "note" else r["status"], r.get("why", ""))
    # 5. parallel run vs baseline
    pr_ = _parallel_run(con)
    for p in pr_:
        ctl("Parallel run vs baseline", f"BA001.{p['field']} agrees with baseline_ba001", p["compared"], p["agree"], p["status"], p["explanation"],
            agreement_pct=p["agreement_pct"])
    con.close()
    st = Counter(c["status"] for c in controls)
    res = {"provenance": pr.PROVENANCE, "summary": {"controls": len(controls), "pass": st["pass"], "explained": st["explained"], "fail": st["fail"],
                                                    "unexplained": st["fail"]},
           "controls": controls, "row_buckets": buckets_by_table, "value_outcomes": value_rows, "parallel_run": pr_,
           "target_rows": lr["target_rows"]}
    jdump("reconciliation.json", res)
    audit("reconcile", **res["summary"]); print(f"reconciliation: {len(controls)} controls, {st['pass']} pass, {st['explained']} explained, {st['fail']} unexplained")
    return res


# ==================================================================== export (aggregate-only) + PII scan
DIMENSIONS = list(md.MD["segmentation"]["dimensions"])          # metadata/segmentation.yaml


def sup(n): return n if n is None or n >= SUPPRESS_BELOW or n == 0 else None


def _identifiers(con):
    """Every identifying value in the databases: the export must contain none of them."""
    ids = set()
    def add(sql):
        for (v,) in con.execute(sql):
            if not blank(v) and len(str(v)) >= 4: ids.add(str(v).strip())
    for t, c in (("personalcustdetails", "party_id"), ("personalcustdetails", "first_name"), ("personalcustdetails", "work_phone"),
                 ("personalcustdetails", "mobile_phone"), ("personalcustdetails", "other_phone"), ("personalcustdetails", "middle_name"),
                 ("personalcustdetails", "last_name"), ("personalcustdetails", "national_insurance_number"), ("personalcustdetails", "date_of_birth"),
                 ("ets_idv_sample_file", "party_id"), ("prep_cust_details", "ets_party_id"), ("prep_cust_details", "cdm_party_id"),
                 ("paf_address_cleansed", "party_id"), ("baseline_ba001", "NINNBR"), ("baseline_ba001", "DTEBIR"),
                 ("baseline_ba001", "NAMFST1"), ("baseline_ba001", "NAMFAM1"), ("baseline_ba001", "CONTNBR")):
        add(f'SELECT DISTINCT "{c}" FROM {SRC}."{t}"')
    add(f"""SELECT DISTINCT "m-ad-pc-outer" || ' ' || "m-ad-pc-inner" FROM {SRC}.paf_address_cleansed""")
    add(f"SELECT DISTINCT OUTCDE || ' ' || INNCDE FROM {SRC}.baseline_bc001")
    for t, c in (("segmentation_account_scenario", "account_id"), ("segmentation_relationship_scenario", "relationship_id"),
                 ("segmentation_customer_scenario", "customer_id")):
        add(f"SELECT DISTINCT {c} FROM {BDP}.{t}")
    return ids


PII_PATTERNS = [("party or customer id", re.compile(r"\b7[12]\d{8}\b")), ("ETS id", re.compile(r"\bETS\d{7}\b")),
                ("account or relationship id", re.compile(r"\b[AR]1\d{5}\b")),
                ("NIN", re.compile(r"\b[A-Z]{2}\s?\d{2}\s?\d{2}\s?\d{2}\s?[A-D]\b")),
                ("full postcode", re.compile(r"\b[A-Z]{1,2}\d[A-Z\d]? \d[A-Z]{2}\b")),
                ("birth date", re.compile(r"\b(19[1-9]\d|200\d)-\d{2}-\d{2}\b")),
                ("telephone number", re.compile(r"(?<![\d.])(\+44|0)\d{9,10}(?!\d)"))]


def pii_scan(obj, ids):
    hits = []
    def walk(o, path):
        if isinstance(o, dict): [walk(v, f"{path}.{k}") for k, v in o.items()]
        elif isinstance(o, list): [walk(v, f"{path}[{i}]") for i, v in enumerate(o)]
        elif isinstance(o, (str, int)) and not isinstance(o, bool):
            s = str(o)
            if path.endswith(".pattern") and re.fullmatch(r"[A9 +*/().\-]*", s): return     # a value shape (A = letter, 9 = digit), not a value
            if s in ids: hits.append((path, "identifier value"))
            for name, rx in PII_PATTERNS:
                if rx.search(s): hits.append((path, name))
    walk(obj, "REPORT")
    return hits


def have(*names): return all((OUT / n).exists() for n in names)


def run_state():
    """Where the run has got to, from the files the steps write.
    stage: new -> ready (connected, metadata read) -> profiled -> proposed -> reviewed -> reconciled."""
    st = {"connected": have("connection.json"), "metadata": have("metadata.json"),
          "profiled": have("profile.json", "checks.json", "signals.json", "segmentation_checks.json"),
          "proposed": have("mapping_proposed.json", "hypotheses.json"), "reconciled": have("reconciliation.json")}
    st["pending"] = st["open"] = st["decided"] = None
    if st["proposed"]:
        pending, open_items, valid = gate_status(); st |= {"pending": len(pending), "open": len(open_items), "decided": len(valid)}
    st["stage"] = ("reconciled" if st["reconciled"] and st["proposed"] else "reviewed" if st["proposed"] and not st["pending"]
                   else "proposed" if st["proposed"] else "profiled" if st["profiled"]
                   else "ready" if st["connected"] and st["metadata"] else "new")
    return st


AGENT_PROMPTS = {
    "connect": ("Connect to the savings migration source (customer_savings_source), its CIS baseline snapshots and the CIS-aligned target "
                "customer_savings_l2, and read the metadata in this repo: source and target data dictionaries, key roles, lineage scope, "
                "reference data, validity and business rules, privacy classes and segmentation bands. List the tables with row counts and "
                "any gaps in the metadata, then stop before profiling."),
    "profile": ("Profile the savings migration source (customer_savings_source: personalcustdetails, prep_cust_details, ets_idv_sample_file, "
                "paf_address_cleansed) and the CIS baseline snapshots against the CIS-aligned target customer_savings_l2 (BA000, BA001, BC001). "
                "Use the source and target data dictionaries, key roles, reference data and business rules in this repo. Report grain, "
                "completeness, validity and join fan-out, then propose source-to-target mappings with evidence and confidence, and stop at "
                "the steward gate."),
    "review": "Walk me through the mapping proposals that still need a steward decision, one at a time, with the evidence for each.",
    "load": ("Load the approved mappings into customer_savings_l2 and reconcile: every source row loaded, collapsed, held or rejected, "
             "every value set to NULL explained, and a parallel run against the CIS baseline."),
}


def build_connection(con):
    """What connecting finds: the schemas, their tables, row counts and columns. Names and counts only."""
    cnt = lambda sch, t: con.execute(f'SELECT count(*) FROM {sch}."{t}"').fetchone()[0]
    cols = lambda sch, t: [(r[1], r[2] or "TEXT") for r in con.execute(f'PRAGMA {sch}.table_info("{t}")')]
    src = [{"table": t, "rows": cnt(SRC, t), "feeds": [tt for tt, ss in rules.TARGET_SOURCES.items() if t in ss], "key_roles": rules.KEY_ROLES.get(t, []),
            "columns": [{"name": c, "type": ty, "description": rules.SOURCE_DICTIONARY.get(t, {}).get(c), "pii": ref.PII.get(c),
                         "validity": ref.VALIDITY[c][0] if c in ref.VALIDITY else None} for c, ty in cols(SRC, t)]} for t in gen.SOURCE]
    base = [{"table": t, "rows": cnt(SRC, t), "columns": [c for c, _ in cols(SRC, t)]} for t in gen.BASELINE]
    tgt = [{"table": t, "rows": cnt(L2, t), "sources": rules.TARGET_SOURCES[t],
            "fields": [{"name": f, "type": d["type"], "kind": d["kind"], "description": d["description"], "crosswalk": d["crosswalk"]}
                       for f, d in rules.TARGETS[t].items()]} for t in gen.TARGET]
    return {"source": src, "baseline": base, "target": tgt}


def build_metadata(conn):
    """What the profiler is given before it reads any data, checked against the connected schemas."""
    src, tgt = conn["source"], conn["target"]
    src_cols = [(t["table"], c) for t in src for c in t["columns"]]
    undescribed = [f"{t}.{c['name']}" for t, c in src_cols if not c["description"]]
    kinds = Counter(f["kind"] for t in tgt for f in t["fields"])
    return [
        {"id": "source_dictionary", "file": md.rel("source_dictionary"), "name": "Source data dictionary", "count": len(src_cols) - len(undescribed), "of": len(src_cols),
         "unit": "source columns described", "detail": "Reviewed business descriptions; the mapping scores candidates against these.", "gaps": undescribed},
        {"id": "target_dictionary", "file": md.rel("target_dictionary"), "name": "Target data dictionary", "count": sum(len(t["fields"]) for t in tgt), "of": None,
         "unit": "BA000 / BA001 / BC001 fields", "detail": "Description, type and role per field: " + ", ".join(f"{n} {k.replace('_', ' ')}" for k, n in sorted(kinds.items())) + ".",
         "gaps": []},
        {"id": "key_roles", "file": md.rel("key_roles"), "name": "Key roles", "count": sum(len(v) for v in rules.KEY_ROLES.values()), "of": None, "unit": "candidate party keys flagged",
         "detail": "; ".join(f"{t}: {', '.join(v)}" for t, v in rules.KEY_ROLES.items()) + ". A steward decides which key loads.", "gaps": []},
        {"id": "lineage_scope", "file": md.rel("lineage_scope"), "name": "Lineage scope", "count": len(rules.TARGET_SOURCES), "of": None, "unit": "target tables with agreed source tables",
         "detail": "; ".join(f"{t} from {' + '.join(v)}" for t, v in rules.TARGET_SOURCES.items()) + ".", "gaps": []},
        {"id": "crosswalks", "file": md.rel("crosswalks"), "name": "Reference data: code crosswalks", "count": len(ref.CROSSWALKS), "of": None, "unit": "agreed crosswalks",
         "detail": "; ".join(f"{k} to {v['target']} ({len(v['map'])} codes)" for k, v in ref.CROSSWALKS.items()) + ".", "gaps": []},
        {"id": "reference_sets", "file": md.rel("value_sets"), "name": "Reference data: value sets", "count": 3, "of": None, "unit": "value sets",
         "detail": f"ISO 3166 alpha-2 ({len(ref.ISO_3166_ALPHA2)} codes), {len(ref.DATE_MASKS)} declared date masks, {len(ref.SENTINEL_DATES)} sentinel dates.", "gaps": []},
        {"id": "validity", "file": md.rel("validity"), "name": "Validity screening rules", "count": len(ref.VALIDITY), "of": None, "unit": "column rules",
         "detail": "Format and code-set screens per column. A failed screen is a question for the data owner, not proof of a defect.", "gaps": []},
        {"id": "business_rules", "file": md.rel("business_rules"), "name": "Business rules", "count": len(pr.CHECK_RULES), "of": None, "unit": "cross-table checks",
         "detail": "Key uniqueness, referential integrity, plausibility and the runbook §10 baseline checks.", "gaps": [],
         "items": [{"id": k, "rule": v[0], "table": v[1], "severity": v[3]} for k, v in pr.CHECK_RULES.items()]},
        {"id": "privacy", "file": md.rel("privacy"), "name": "Privacy classes", "count": len(ref.PII), "of": None, "unit": "columns classed as personal",
         "detail": "Values in these columns are never shown; the profile reports shapes and counts, and cells under "
                   f"{SUPPRESS_BELOW} are suppressed.", "gaps": []},
        {"id": "segmentation", "file": md.rel("segmentation"), "name": "Segmentation bands", "count": len(DIMENSIONS), "of": None, "unit": "dimensions with working thresholds",
         "detail": "Working thresholds pending approval: " + ", ".join(d.replace("_", " ") for d in DIMENSIONS) + ".", "gaps": []},
    ]


def build_setup(con):
    """The Setup tab: what is connected and what metadata has been read so far. Before the connect step it holds no tables."""
    st = run_state(); setup = {"source": [], "baseline": [], "target": [], "metadata": [], "prompts": AGENT_PROMPTS,
                               "schemas": {"source": SRC, "target": L2, "profiling": BDP}}
    if st["connected"]:
        setup |= build_connection(con)
        if st["metadata"]: setup["metadata"] = build_metadata(setup)
    return setup


def step_connect():
    con = gen.connect(); conn = build_connection(con); con.close()
    summary = {k: {t["table"]: t["rows"] for t in v} for k, v in conn.items()}
    jdump("connection.json", {"schemas": {"source": SRC, "target": L2}, "tables": summary})
    audit("connect", **{k: len(v) for k, v in summary.items()})
    print(f"connected {SRC}: {len(conn['source'])} source tables ({sum(t['rows'] for t in conn['source']):,} rows), "
          f"{len(conn['baseline'])} baseline snapshots; {L2}: {len(conn['target'])} target tables "
          f"({sum(len(t['fields']) for t in conn['target'])} fields, {sum(t['rows'] for t in conn['target']):,} rows)")
    return conn


def step_metadata():
    if not have("connection.json"): raise SystemExit("connect first: the metadata is checked against the connected schemas")
    if md.changed_on_disk(): raise SystemExit("the files under metadata/ changed since this process started: restart it to read them")
    con = gen.connect(); meta = build_metadata(build_connection(con)); con.close()
    jdump("metadata.json", {"metadata": [{k: m[k] for k in ("id", "file", "name", "count", "of", "unit", "gaps")} for m in meta]})
    gaps = sum(len(m["gaps"]) for m in meta)
    audit("metadata", items=len(meta), gaps=gaps); print(f"read {len(meta)} metadata sets from {md.DIR.name}/; {gaps} gaps")
    return meta


def build_report(con):
    """Aggregate-only report. Sections appear as the run reaches them, so the live demo can show a partial run."""
    st = run_state(); q = lambda s: con.execute(s).fetchall()
    rep = {"meta": {"title": "Business Data Profiling · customer savings (simulated)", "provenance": pr.PROVENANCE,
                    "source_schema": SRC, "target_schema": L2, "profiling_schema": BDP, "suppress_below": SUPPRESS_BELOW,
                    "generated_by": "python -m smig.workflow run-all"},
           "setup": build_setup(con), "run": st}
    if not st["profiled"]: return rep
    prof, chks, sigs, segc = jload("profile.json"), jload("checks.json"), jload("signals.json"), jload("segmentation_checks.json")
    tables = {}
    for t, d in prof["tables"].items():
        cols = []
        for c in d["columns"]:
            c = dict(c)
            if "top_values" in c: c["top_values"] = [{"value": v["value"], "count": sup(v["count"])} for v in c["top_values"]]
            cols.append(c)
        tables[t] = {"rows": d["rows"], "grain": d["grain"], "freshness": d["freshness"], "columns": cols,
                     "layer": "baseline (CIS-aligned)" if t.startswith("baseline_") else "source (VM-aligned)"}
    dims = {d: [{"band": b, "count": sup(n)} for b, n in q(f"SELECT {d}, count(*) FROM {BDP}.customer_segmentation_scenario GROUP BY 1 ORDER BY 1")]
            for d in DIMENSIONS}
    cross = [{"combination": r[0], "grain": r[1], "dimension_1": r[2], "band_1": r[3], "dimension_2": r[4], "band_2": r[5], "dimension_3": r[6],
              "band_3": r[7], "entity_count": sup(r[8]), "mean_metric_value": r[9] if r[8] >= SUPPRESS_BELOW else None, "metric_name": r[10],
              "suppressed": r[8] < SUPPRESS_BELOW}
             for r in q(f"""SELECT combination, grain, dimension_1, band_1, dimension_2, band_2, dimension_3, band_3, entity_count, mean_metric_value,
                                   metric_name FROM {BDP}.cross_dimension_profile_scenario ORDER BY combination, band_1, band_2, band_3""")]
    summary = [{"customer_category_code": r[0], "age_band": r[1], "customer_count": r[2], "suppressed": bool(r[3])}
               for r in q(f"SELECT customer_category_code, age_band, customer_count, suppressed FROM {BDP}.customer_segment_summary ORDER BY 1, 2")]
    scen = sc.load(); by_id = {x["id"]: x for x in scen}; manifest_steps = Counter(m["scenario"] for m in jload("scenario_manifest.json")["steps"])
    sig_rows = [{k: s[k] for k in ("scenario", "order", "title", "persona", "status_label", "signal", "signal_value", "detected", "insight",
                                   "decision_ask", "owner", "mapping", "ui")}
                | {"injected_steps": manifest_steps.get(s["scenario"], 0), "business_question": by_id[s["scenario"]]["business_question"],
                   "reconcile": by_id[s["scenario"]].get("reconcile", {}),
                   "steps": [x["inject"] for x in by_id[s["scenario"]]["data"].get("steps", [])]}
                for s in sigs["signals"]]
    grains = [{"object": t, "layer": tables[t]["layer"], "rows": d["grain"]["rows"], "distinct_keys": d["grain"]["distinct_keys"], "key": d["grain"]["key"],
               "verdict": d["grain"]["verdict"]} for t, d in prof["tables"].items()]
    grains += [{"object": r["check"].split(" ")[0], "layer": "segmentation scenario", "rows": r["got"], "distinct_keys": r["got"], "key": "",
                "verdict": "runbook grain"} for r in segc if r["check"].endswith(" rows") and r["check"].startswith("segmentation_")]
    rep["profile"] = {"tables": tables, "joins": prof["joins"], "baseline_checks": prof["baseline_checks"], "checks": chks["checks"], "grains": grains}
    rep["segmentation"] = {"checks": segc, "dimensions": dims, "cross_dimension": cross, "segment_summary": summary,
                           "combinations": sorted({c["combination"] for c in cross})}
    rep["findings"] = sig_rows                                       # one finding + decision ask per detector; scenario ids are presenter-only
    rep["scenarios"] = [dict(r) for r in sig_rows]
    if not st["proposed"]: return rep
    maps, hyp = jload("mapping_proposed.json"), jload("hypotheses.json"); _, open_items, valid = gate_status()
    rep["mapping"] = {"mappings": [{k: m[k] for k in ("target", "target_table", "target_field", "description", "target_type", "source", "candidates", "category",
                                                      "flags", "evidence", "rule", "sql", "crosswalk", "outcomes", "confidence", "status", "scenarios")}
                                   | {"decision": (valid.get(m["target"]) or {}).get("decision"), "decision_comment": (valid.get(m["target"]) or {}).get("comment"),
                                      "decision_by": (valid.get(m["target"]) or {}).get("by")}
                                   for m in maps["mappings"]],
                      "fixtures": maps["fixtures"], "summary": maps["summary"], "criteria": maps["criteria"],
                      "crosswalks": {k: {"target": v["target"], "map": v["map"]} for k, v in ref.CROSSWALKS.items()},
                      "open_decisions": [m["target"] for m in open_items]}
    rep["hypotheses"], rep["status_labels"] = hyp["hypotheses"], hyp["status_labels"]
    if st["stage"] != "reconciled": return rep
    rec = jload("reconciliation.json")
    if have("scenario_verify.json"):                                  # presenter view: each scenario injected -> detected -> mapped -> reconciled
        ver = jload("scenario_verify.json"); by = {v["scenario"]: v for v in ver["scenarios"]}
        rep["verify"] = ver["summary"]
        for r in rep["scenarios"]: r["verify"] = {k: by[r["scenario"]][k] for k in ("stages", "verified")} if r["scenario"] in by else None
    rep["reconcile"] = {k: rec[k] for k in ("summary", "controls", "row_buckets", "value_outcomes", "parallel_run", "target_rows")}
    rep["readout"] = {"kpis": {"parties": prof["tables"]["personalcustdetails"]["grain"]["distinct_keys"], "source_tables": len(gen.SOURCE),
                               "baseline_tables": len(gen.BASELINE), "target_fields": len(maps["mappings"]),
                               "checks_failing": sum(c["status"] == "fail" for c in chks["checks"]),
                               "checks_review": sum(c["status"] == "review" for c in chks["checks"]),
                               "findings": sum(s["detected"] for s in sig_rows), "mappings_by_category": maps["summary"],
                               "decisions": dict(Counter(d["decision"] for d in valid.values())), "open_decisions": len(open_items),
                               "controls": rec["summary"], "target_rows": rec["target_rows"]},
                      "checks": [c for c in chks["checks"] if c["status"] != "pass"]}
    return rep


def step_export():
    con = gen.connect(); report = build_report(con); ids = _identifiers(con); con.close()
    hits = pii_scan(report, ids)
    if hits:
        audit("export", refused=True, pii_hits=len(hits))
        for p, why in hits[:20]: print(f"  PII scan: {why} at {p}")
        raise SystemExit(f"export refused: {len(hits)} PII scan hit(s)")
    REPORT_JS.write_text("/* Generated by python -m smig.workflow export - aggregate-only, simulated data. Do not edit. */\n"
                         "window.REPORT_DATA = " + json.dumps(report, indent=1, ensure_ascii=False, default=str) + ";\n")
    audit("export", bytes=REPORT_JS.stat().st_size, identifiers_checked=len(ids)); print(f"exported {REPORT_JS.name} ({REPORT_JS.stat().st_size:,} bytes); PII scan passed against {len(ids):,} identifier values")
    if report["run"]["stage"] == "reconciled":                         # the demo script walks the whole run, so it needs a reconciled one
        text = ds.build(report)
        hits = pii_scan({"demo_script": ds.scan_items(text)}, ids)
        if hits: raise SystemExit(f"demo script refused: {len(hits)} PII scan hit(s)")
        ds.OUTPUT.write_text(text); audit("demo_script", bytes=len(text)); print(f"wrote {ds.OUTPUT.name} from the scenarios and the export")
    return report


def step_verify():
    doc = vf.run(); sm = doc["summary"]
    audit("verify", **sm); print(f"scenario verify: {sm['verified']}/{sm['scenarios']} verified (injected -> detected -> mapped -> reconciled)")
    return doc


# ==================================================================== report
def step_report():
    prof, chks, sigs, maps, hyp, rec = (jload(n) for n in ("profile.json", "checks.json", "signals.json", "mapping_proposed.json", "hypotheses.json", "reconciliation.json"))
    pending, open_items, valid = gate_status()
    L = ["# Business data profiling - customer savings migration (simulated)", "",
         f"_{prof['provenance']['note']} As of {prof['provenance']['as_of']}. Aggregate-only._", "", "## Readout", ""]
    s = rec["summary"]
    L += [f"- {prof['tables']['personalcustdetails']['grain']['distinct_keys']:,} parties across 4 VM-aligned source tables and 3 CIS baseline snapshots.",
          f"- {sum(x['detected'] for x in sigs['signals'])} findings raised by the profiler, each with a decision ask.",
          f"- {sum(c['status'] == 'fail' for c in chks['checks'])} business-rule checks fail and {sum(c['status'] == 'review' for c in chks['checks'])} need review.",
          f"- Loaded {rec['target_rows']['BA001']:,} parties (BA000 / BA001) and {rec['target_rows']['BC001']:,} addresses (BC001).",
          f"- Reconciliation: {s['controls']} controls, {s['pass']} pass, {s['explained']} explained, **{s['unexplained']} unexplained**.",
          "",
          "## Decision asks", ""]
    if have("scenario_verify.json"):
        v = jload("scenario_verify.json")["summary"]
        L[L.index("## Decision asks") - 1:L.index("## Decision asks") - 1] = [f"- Scenario verify (presenter): {v['verified']}/{v['scenarios']} scenarios injected, detected, mapped and reconciled."]
    for x in sigs["signals"]: L += [f"**{x['scenario']} {x['title']}** ({x['status_label']}, owner: {x['owner']})", "", f"{x['insight']}", "", f"> {x['decision_ask']}", ""]
    L += ["## Mapping", "", "| Category | Fields |", "|---|---|"] + [f"| {k} | {v} |" for k, v in sorted(maps["summary"].items())]
    L += ["", f"Steward decisions: {dict(Counter(d['decision'] for d in valid.values()))}; open (no source proposed): {', '.join(m['target'] for m in open_items) or 'none'}.", "",
          "## Load and reconciliation", "", "| Source table | Source rows | Loaded | Collapsed | Held | Rejected |", "|---|---|---|---|---|---|"]
    for t, b in rec["row_buckets"].items(): L.append(f"| {t} | {b['source_rows']} | {b['loaded']} | {b['collapsed']} | {b['held']} | {b['rejected']} |")
    L += ["", "| Parallel run field | Compared | Agreement | Status |", "|---|---|---|---|"]
    for p in rec["parallel_run"]: L.append(f"| BA001.{p['field']} | {p['compared']} | {p['agreement_pct']}% | {p['status']} {p['explanation']} |")
    L += ["", "## Hypotheses", ""] + [f"- **{h['id']}** ({h['status_label']}): {h['statement']}" for h in hyp["hypotheses"]]
    (OUT / "report.md").write_text("\n".join(L) + "\n"); audit("report"); print("wrote", OUT / "report.md")


# ==================================================================== CLI
def run_all(accept_all=False, seed=20261206):
    step_generate(seed); step_connect(); step_metadata(); step_segment(); step_profile(); step_propose(); step_hypotheses()
    if step_review(accept_all=accept_all):
        print("stopped at the steward gate: decide the pending mappings (python -m smig.workflow review --accept/--reject/--defer) or rerun with --accept-all")
        return GATE_EXIT
    if step_load() is None: return GATE_EXIT
    rec = step_reconcile(); ver = step_verify(); step_export(); step_report()
    return 1 if rec["summary"]["unexplained"] or ver["summary"]["verified"] < ver["summary"]["scenarios"] else 0


def main(argv=None):
    argv = sys.argv[1:] if argv is None else argv
    if argv and argv[0] == "scenario": return sc._main(["smig.scenarios"] + argv[1:])
    ap = argparse.ArgumentParser(prog="python -m smig.workflow")
    ap.add_argument("step", choices=["generate", "connect", "metadata", "segment", "profile", "propose", "hypotheses", "review", "load", "reconcile", "verify", "export", "report", "run-all"])
    ap.add_argument("--accept-all", action="store_true", help="demo only: accept every proposal (Low confidence is deferred)")
    ap.add_argument("--accept", nargs="*", default=[], metavar="TARGET"); ap.add_argument("--reject", nargs="*", default=[], metavar="TARGET")
    ap.add_argument("--defer", nargs="*", default=[], metavar="TARGET"); ap.add_argument("--comment", default="")
    ap.add_argument("--by", default="steward"); ap.add_argument("--reset", action="store_true", help="clear all steward decisions")
    ap.add_argument("--seed", type=int, default=20261206)
    a = ap.parse_args(argv)
    if a.step == "run-all": return run_all(a.accept_all, a.seed)
    if a.step == "review":
        return GATE_EXIT if step_review(a.accept_all, a.by, a.accept, a.reject, a.defer, a.comment, a.reset) else 0
    fn = {"generate": lambda: step_generate(a.seed), "connect": step_connect, "metadata": step_metadata, "segment": step_segment, "profile": step_profile, "propose": step_propose,
          "hypotheses": step_hypotheses, "load": step_load, "reconcile": step_reconcile, "verify": step_verify, "export": step_export,
          "report": step_report}[a.step]
    r = fn()
    if a.step == "load" and r is None: return GATE_EXIT
    if a.step == "reconcile" and r["summary"]["unexplained"]: return 1
    if a.step == "verify" and r["summary"]["verified"] < r["summary"]["scenarios"]: return 1
    return 0


if __name__ == "__main__": sys.exit(main())
