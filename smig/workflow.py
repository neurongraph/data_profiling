"""Workflow: generate -> profile -> propose -> STEWARD GATE -> load -> reconcile -> report.
Every step writes an artifact under out/ and appends to out/audit.jsonl. The load refuses to run
until a steward has decided every proposed mapping (decisions.json), mirroring a real sign-off."""
import argparse, json, sqlite3, pathlib, datetime as dt
from . import gen, profiling, rules

OUT = pathlib.Path("out"); DB = OUT / "migration.db"; DEC = OUT / "decisions.json"


def audit(step, **kw):
    OUT.mkdir(exist_ok=True)
    with open(OUT / "audit.jsonl", "a") as fh:
        fh.write(json.dumps({"ts": dt.datetime.now(dt.timezone.utc).isoformat(timespec="seconds"), "step": step, **kw}) + "\n")


def jdump(name, obj): (OUT / name).write_text(json.dumps(obj, indent=1, default=str)); return OUT / name
def jload(name): return json.loads((OUT / name).read_text())
def connect(): c = sqlite3.connect(DB); c.row_factory = sqlite3.Row; return c


def step_generate(seed=20261206):
    OUT.mkdir(exist_ok=True)
    counts = gen.build(DB, OUT / "legacy_csv", seed); audit("generate", seed=seed, **counts); print("generated", counts); return counts


def step_profile():
    con = connect(); prof = profiling.profile_all(con); checks = profiling.run_checks(con)
    jdump("profile.json", prof); jdump("checks.json", checks)
    audit("profile", tables={t: p["rows"] for t, p in prof.items()}, critical=[c["id"] for c in checks if c["severity"] == "critical" and c["count"]])
    for t, p in prof.items(): print(f"{t:10} rows={p['rows']:>6} clean={p['clean_rows'] / p['rows']:.1%}")
    for c in checks: print(f"  [{c['severity']:8}] {c['count']:>5}  {c['title']}")
    return prof, checks


def ctx_and_rows(con):
    rows = {t: profiling.load_rows(con, t) for t in ("CUST_MSTR", "SAV_ACCT", "SAV_TXN")}
    return rows, {"custs": {r["CUST_NO"] for r in rows["CUST_MSTR"]}, "accts": {r["ACCT_NO"] for r in rows["SAV_ACCT"]}}


def step_propose():
    con = connect(); rows, ctx = ctx_and_rows(con)
    props = rules.suggest(jload("profile.json"), rows, ctx); jdump("mapping_proposed.json", props)
    if not DEC.exists(): DEC.write_text(json.dumps({t["target"]: {"decision": None, "by": None, "comment": ""} for t in props if t["status"] != "gap"}, indent=1))
    n = {s: sum(p["status"] == s for p in props) for s in ("auto", "review", "gap")}
    audit("propose", **n); print("proposed", n, "-> edit", DEC); return props


def step_review(approve_auto=False, steward="steward"):
    props = {p["target"]: p for p in jload("mapping_proposed.json")}; dec = json.loads(DEC.read_text()); changed = 0
    if approve_auto:
        for k, d in dec.items():
            if d["decision"] is None and props[k]["status"] == "auto": d.update(decision="accepted", by=steward, comment="bulk-accepted auto-proposed"); changed += 1
        DEC.write_text(json.dumps(dec, indent=1))
    open_items = [k for k, d in dec.items() if d["decision"] is None]
    audit("review", accepted_now=changed, still_open=len(open_items), by=steward)
    print(f"{changed} accepted now; {len(open_items)} awaiting steward decision")
    for k in open_items: print("  -", k, f"({props[k]['confidence']:.0%})", props[k].get("evidence", {}))
    return open_items


def step_load():
    dec = json.loads(DEC.read_text()); open_items = [k for k, d in dec.items() if d["decision"] is None]
    if open_items: raise SystemExit(f"STEWARD GATE: {len(open_items)} mappings undecided (e.g. {open_items[0]}). Run `review` / edit {DEC}.")
    con = connect(); rows, ctx = ctx_and_rows(con)
    for t in ("PARTY", "SAVINGS_ACCOUNT", "ACCOUNT_TXN", "EXCEPTION_QUEUE"): con.execute(f"DELETE FROM {t}")
    live = [t for t in rules.T if t["fn"] and dec.get(f"{t['table']}.{t['name']}", {}).get("decision") == "accepted"]
    def build(table, r): return {t["name"]: t["fn"](r, ctx) for t in live if t["table"] == table}
    def ins(table, o): con.execute(f"INSERT INTO {table}({','.join(o)}) VALUES ({','.join('?' * len(o))})", list(o.values()))
    exc = lambda tb, key, why: con.execute("INSERT INTO EXCEPTION_QUEUE VALUES(?,?,?)", (tb, key, why))
    for r in rows["CUST_MSTR"]: ins("PARTY", build("PARTY", r))
    loaded = set()
    for r in rows["SAV_ACCT"]:
        o = build("SAVINGS_ACCOUNT", r)
        if o.get("party_id") is None: exc("SAVINGS_ACCOUNT", r["ACCT_NO"], "Orphan customer reference"); continue
        if o.get("account_status") is None: exc("SAVINGS_ACCOUNT", r["ACCT_NO"], "Unmapped status code - held for steward"); continue
        ins("SAVINGS_ACCOUNT", o); loaded.add(o["account_id"])
    for r in rows["SAV_TXN"]:
        o = build("ACCOUNT_TXN", r)
        if o.get("account_id") is None: exc("ACCOUNT_TXN", r["TXN_REF"], "Orphan account reference"); continue
        if o["account_id"] not in loaded: exc("ACCOUNT_TXN", r["TXN_REF"], "Parent account rejected / held"); continue
        ins("ACCOUNT_TXN", o)
    con.commit(); audit("load", fields=len(live)); print("loaded using", len(live), "accepted mappings");


def step_reconcile():
    con = connect(); q = lambda s: con.execute(s).fetchone()[0] or 0; res = []
    rej = lambda tb: q(f"SELECT COUNT(*) FROM EXCEPTION_QUEUE WHERE target_table='{tb}'")
    for label, src, tgt, tb in (("PARTY rows", "CUST_MSTR", "PARTY", None), ("SAVINGS_ACCOUNT rows", "SAV_ACCT", "SAVINGS_ACCOUNT", "SAVINGS_ACCOUNT"), ("ACCOUNT_TXN rows", "SAV_TXN", "ACCOUNT_TXN", "ACCOUNT_TXN")):
        s, t, r = q(f"SELECT COUNT(*) FROM {src}"), q(f"SELECT COUNT(*) FROM {tgt}"), rej(tb) if tb else 0
        res.append({"control": label, "source": s, "loaded": t, "rejected": r, "unexplained": s - t - r})
    for ccy in ("GBP", "EUR", "USD"):
        s = q(f"SELECT ROUND(SUM(CUR_BAL),2) FROM SAV_ACCT WHERE CCY='{ccy}'"); t = q(f"SELECT ROUND(SUM(current_balance),2) FROM SAVINGS_ACCOUNT WHERE currency_code='{ccy}'")
        r = q(f"SELECT ROUND(SUM(a.CUR_BAL),2) FROM SAV_ACCT a JOIN EXCEPTION_QUEUE e ON e.source_key=a.ACCT_NO AND e.target_table='SAVINGS_ACCOUNT' WHERE a.CCY='{ccy}'")
        res.append({"control": f"sum balance {ccy}", "source": s, "loaded": t, "rejected": r, "unexplained": round(s - t - r, 2) + 0.0})
    brk = q("SELECT COUNT(*) FROM SAVINGS_ACCOUNT a JOIN (SELECT account_id, ROUND(SUM(amount),2) l FROM ACCOUNT_TXN GROUP BY account_id) t ON t.account_id=a.account_id WHERE ABS(t.l-a.current_balance)>0.004")
    for r in res: r["status"] = "pass" if abs(r["unexplained"]) < .005 else "fail"
    res.append({"control": "loaded accounts where balance != ledger", "source": None, "loaded": brk, "rejected": None, "unexplained": None, "status": "warn" if brk else "pass"})
    jdump("reconciliation.json", res); audit("reconcile", failed=[r["control"] for r in res if r["status"] == "fail"], warnings=brk)
    for r in res: print(f"  {r['status'].upper():4} {r['control']:42} src={r['source']} loaded={r['loaded']} rej={r['rejected']} unexplained={r['unexplained']}")
    return res


def step_report():
    prof, checks, props, rec = jload("profile.json"), jload("checks.json"), jload("mapping_proposed.json"), jload("reconciliation.json")
    dec = json.loads(DEC.read_text()); L = ["# Savings migration - mapping & reconciliation report", "", f"_Generated {dt.date.today()} from synthetic data._", "", "## Source readiness"]
    for t, p in prof.items(): L.append(f"- **{t}**: {p['rows']} rows, {p['clean_rows'] / p['rows']:.1%} pass every column rule")
    L += ["", "## Data-quality blockers", "| Severity | Count | Issue | Remediation |", "|---|---|---|---|"]
    L += [f"| {c['severity']} | {c['count']} | {c['title']} | {c['remediation']} |" for c in checks]
    L += ["", "## Mapping decisions", "| Target | Source | Confidence | Status | Decision |", "|---|---|---|---|---|"]
    L += [f"| {p['target']} | {p['source_column'] or '-'} | {p['confidence']:.0%} | {p['status']} | {dec.get(p['target'], {}).get('decision') or '-'} |" for p in props]
    L += ["", "## Reconciliation", "| Control | Source | Loaded | Rejected | Unexplained | Result |", "|---|---|---|---|---|---|"]
    L += [f"| {r['control']} | {r['source']} | {r['loaded']} | {r['rejected']} | {r['unexplained']} | {r['status'].upper()} |" for r in rec]
    (OUT / "report.md").write_text("\n".join(L)); audit("report"); print("wrote", OUT / "report.md")


def main():
    ap = argparse.ArgumentParser(prog="python -m smig.workflow"); ap.add_argument("step", choices=["generate", "profile", "propose", "review", "load", "reconcile", "report", "run-all"])
    ap.add_argument("--approve-auto", action="store_true", help="steward bulk-accepts auto-proposed mappings"); ap.add_argument("--accept-all", action="store_true", help="demo only: accept every mapping incl. review items")
    a = ap.parse_args()
    if a.step == "generate": step_generate()
    elif a.step == "profile": step_profile()
    elif a.step == "propose": step_propose()
    elif a.step == "review": step_review(a.approve_auto)
    elif a.step == "load": step_load()
    elif a.step == "reconcile": step_reconcile()
    elif a.step == "report": step_report()
    else:
        if DEC.exists(): DEC.unlink()
        step_generate(); step_profile(); step_propose(); step_review(True)
        if a.accept_all:
            d = json.loads(DEC.read_text())
            for k, v in d.items():
                if v["decision"] is None: v.update(decision="accepted", by="demo-auto", comment="demo --accept-all")
            DEC.write_text(json.dumps(d, indent=1))
        step_load(); step_reconcile(); step_report()


if __name__ == "__main__": main()
