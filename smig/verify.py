"""Phase 9b - scenario verify: injected -> detected -> mapped -> reconciled, per scenario (SPEC §3).

    python -m smig.scenarios verify        (after run-all; writes out/scenario_verify.json, exit 1 if any scenario fails)

This is the only module that reads the manifest (out/scenario_manifest.json, the ground truth) next to what the
pipeline produced, so the profiler, mapper and loader stay blind to it. Stages:
  injected    the manifest records the scenario's steps (or the scenario uses existing data: inject = "none")
  detected    the profiler raised the scenario's signal and it meets profile.expect (equals_planted / min / max)
  mapped      every mapping target carries the expected taxonomy category, as its category or an evidence flag
  reconciled  the load accounts for what was injected, by reconcile.outcome and reconcile.expect:
                equals_planted  collapsed rows = exact repeats injected; held rows = every distinct row of each key given a
                                conflicting version; rejected rows = orphan rows injected; nullified labels = the
                                reference labels left without a code
                accounted       each target field's outcomes add up to its target rows, every NULLed value has an exception,
                                and each listed outcome (transformed / nullified) occurs; 'loaded' needs the row identity
                                control of the scenario's table; 'control' needs the controls named in reconcile.controls
                n/a             nothing loads (targets are open or unmapped): every target value is unmapped
Row buckets are per table, so where two scenarios plant the same defect in one table the comparison is made on the
table's total. Results hold counts only.
"""
import json
from collections import defaultdict
from . import gen, scenarios as sc, injectors as inj

SIGNAL_INJECTOR = {"grain.exact_repeat_rows": "exact_repeat_rows", "grain.conflicting_keys": "conflicting_version",
                   "grain.multi_version_keys": "multi_version_no_effective_date", "consolidation.category_gap": "category_shift"}
ROW_OUTCOME = {"exact_repeat_rows": "collapsed", "conflicting_version": "held", "multi_version_no_effective_date": "held",
               "orphan_keys": "rejected", "value_set_gap": "nullified"}
SRC = "customer_savings_source"


def _load(name): return json.loads((gen.OUT / name).read_text())


def verify(scenarios=None, con=None):
    scenarios = scenarios or sc.load(); con = con or gen.connect()
    man = _load("scenario_manifest.json")["steps"]
    sig = {s["scenario"]: s for s in _load("signals.json")["signals"]}
    maps = {m["target"]: m for m in _load("mapping_proposed.json")["mappings"]}
    fixtures = _load("mapping_proposed.json")["fixtures"]
    rec = _load("reconciliation.json")
    vo = {v["field"]: v for v in rec["value_outcomes"]}
    controls = {c["control"]: c for c in rec["controls"]}
    q = lambda s, *a: con.execute(s, a).fetchone()[0]

    # per-table totals of row-level injections across all scenarios (row buckets are per table)
    planted_by = defaultdict(int); conflict_keys = defaultdict(set)
    for m in man:
        t = m["table"].split(".")[1]
        planted_by[(t, m["inject"])] += m["planted"]
        if m["inject"] in ("conflicting_version", "multi_version_no_effective_date"): conflict_keys[t].update(m["keys"])

    def bucket(t, b, prefix=""):
        rb = rec["row_buckets"].get(t)
        return None if rb is None else sum(r["rows"] for r in rb["reasons"] if r["bucket"] == b and r["reason"].startswith(prefix))

    def collapsed_actual(t):
        got = bucket(t, "collapsed", "exact repeat")
        if got is not None: return got
        return q(f'SELECT count(*) FROM {SRC}."{t}"') - q(f'SELECT count(*) FROM (SELECT DISTINCT * FROM {SRC}."{t}")')   # not loaded: what collapsing removes

    def held_expected(t):
        key = inj.TABLE_KEYS[t]; keys = sorted(conflict_keys[t])
        if not keys: return 0
        marks = ",".join("?" * len(keys))
        return q(f'SELECT count(*) FROM (SELECT DISTINCT * FROM {SRC}."{t}" WHERE "{key}" IN ({marks}))', *keys)

    out = []
    for s in sorted(scenarios, key=lambda x: x["demo"]["order"]):
        sid, steps = s["id"], [m for m in man if m["scenario"] == s["id"]]
        table = s["data"]["table"].split(".")[1]
        res = {"scenario": sid, "title": s["title"], "order": s["demo"]["order"], "stages": {}}

        # injected
        none = s["data"].get("inject") == "none" or not s["data"].get("steps")
        res["injected"] = sum(m["planted"] for m in steps)
        res["stages"]["injected"] = {"ok": none or (len(steps) == len(s["data"]["steps"]) and res["injected"] > 0),
                                     "detail": "existing data (no injection)" if none else f"{len(steps)} step(s), {res['injected']:,} rows or values"}

        # detected
        g, ex = sig[sid], s["profile"].get("expect", {}); v = g["signal_value"]; why = []
        ok = bool(g["detected"])
        if ex.get("equals_planted"):
            want = sum(m["planted"] for m in steps if m["inject"] == SIGNAL_INJECTOR.get(g["signal"]) and m["table"].split(".")[1] == table)
            ok &= v == want; why.append(f"{g['signal']} = {v:,} vs {want:,} injected")
        if "min" in ex: ok &= v >= ex["min"]; why.append(f"{g['signal']} = {v:,} (min {ex['min']})")
        if "max" in ex: ok &= v <= ex["max"]; why.append(f"max {ex['max']}")
        res["stages"]["detected"] = {"ok": ok, "detail": "; ".join(why) or f"{g['signal']} = {v}"}

        # mapped
        mp = s.get("mapping", {})
        if mp.get("targets"):
            miss = [t for t in mp["targets"] if not (maps[t]["category"] == mp["category"] or mp["category"] in maps[t]["flags"])]
            wrong = ", ".join(f"{t} ({maps[t]['category']})" for t in miss)
            res["stages"]["mapped"] = {"ok": not miss, "detail": f"{mp['category']} on {', '.join(mp['targets'])}" + (f"; not on {wrong}" if miss else "")}
        else:
            res["stages"]["mapped"] = {"ok": True, "detail": "no target field (n/a)"}

        # reconciled
        rc = s["reconcile"]; outs = rc["outcome"] if isinstance(rc["outcome"], list) else [rc["outcome"]]; ok, why = True, []
        if rc["expect"] == "equals_planted":
            for o in outs:
                tabs = sorted({m["table"].split(".")[1] for m in steps if ROW_OUTCOME.get(m["inject"]) == o})
                for t in tabs:
                    if o == "collapsed": got, want = collapsed_actual(t), planted_by[(t, "exact_repeat_rows")]
                    elif o == "held": got, want = bucket(t, "held", "conflicting versions"), held_expected(t)
                    elif o == "rejected": got, want = bucket(t, "rejected", "orphan"), planted_by[(t, "orphan_keys")]
                    elif o == "nullified":
                        got = len(fixtures["region_value_set"]["unmapped"]); want = sum(len(m.get("unmapped_labels", [])) for m in steps)
                    ok &= got == want; why.append(f"{o} {t}: {got:,} vs {want:,} expected")
                if not tabs: ok = False; why.append(f"no injected step leads to '{o}'")
        if rc["expect"] in ("accounted", "n/a"):
            n = rec["target_rows"]
            for t in mp.get("targets", []):
                x = vo[t]; tot = x["loaded"] + x["transformed"] + x["nullified"] + x["unmapped"] + x["no_source_row"]
                good = tot == n[t.split(".")[0]] and x["nullified"] == sum(x["reasons"].values())
                if rc["expect"] == "n/a": good &= x["unmapped"] == tot
                ok &= good; why.append(f"{t}: {tot:,} of {n[t.split('.')[0]]:,} accounted" + (", all unmapped" if rc["expect"] == "n/a" else ""))
            for o in outs:
                if o in ("transformed", "nullified"):
                    hit = any(vo[t][o] > 0 for t in mp.get("targets", []))
                    ok &= hit; why.append(f"{o} occurs" if hit else f"no target field is {o}")
                elif o == "loaded":
                    c = controls.get(f"{table}: source = loaded + collapsed + held + rejected")
                    ok &= bool(c) and c["status"] == "pass"; why.append(f"{table} row identity {c['status'] if c else 'missing'}")
                elif o == "control":
                    for name in rc.get("controls", []):
                        c = controls.get(name); good = bool(c) and c["status"] != "fail"
                        ok &= good; why.append(f"control '{name}' {c['status'] if c else 'missing'}")
                    if not rc.get("controls"): ok = False; why.append("reconcile.controls names no control")
        res["stages"]["reconciled"] = {"ok": ok, "detail": "; ".join(why) or rc["expect"]}
        res["verified"] = all(st["ok"] for st in res["stages"].values())
        out.append(res)
    injected = [r for r in out if r["injected"]]
    summary = {"scenarios": len(out), "verified": sum(r["verified"] for r in out),
               "detected": sum(r["stages"]["detected"]["ok"] for r in out),
               "detection_rate_injected": round(100 * sum(r["stages"]["detected"]["ok"] for r in injected) / max(1, len(injected)), 1),
               "injected_scenarios": len(injected)}
    return {"summary": summary, "scenarios": out}


def run(con=None):
    doc = verify(con=con)
    (gen.OUT / "scenario_verify.json").write_text(json.dumps(doc, indent=1))
    return doc


def main():
    doc = run(); s = doc["summary"]
    for r in doc["scenarios"]:
        print(f"{'PASS' if r['verified'] else 'FAIL'}  {r['scenario']} {r['title']}")
        for k, st in r["stages"].items(): print(f"        {'ok ' if st['ok'] else 'BAD'} {k:10} {st['detail']}")
    print(f"\n{s['verified']}/{s['scenarios']} scenarios verified; detection {s['detected']}/{s['scenarios']} "
          f"({s['detection_rate_injected']}% of the {s['injected_scenarios']} with injected data)")
    return 0 if s["verified"] == s["scenarios"] else 1
