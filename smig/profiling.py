"""Step 2 - column profiling and cross-table business-rule checks, run over the legacy tables."""
import re, sqlite3, datetime as dt
from collections import Counter

AS_OF = dt.date(2026, 11, 30)


def parse_date(s):
    if not isinstance(s, str): return None
    s = s.strip()
    for pat, order in ((r"^(\d{4})(\d{2})(\d{2})$", "ymd"), (r"^(\d{2})/(\d{2})/(\d{4})$", "dmy"), (r"^(\d{2})(\d{2})(\d{2})$", "yy")):
        m = re.match(pat, s)
        if not m: continue
        a, b, c = map(int, m.groups())
        y, mo, d = (a, b, c) if order == "ymd" else (c, b, a) if order == "dmy" else ((1900 if a > 26 else 2000) + a, b, c)
        if order == "ymd" and not 1900 <= y <= 2100: return None
        try: return dt.date(y, mo, d)
        except ValueError: return None
    return None


def mask(s, collapse=False):
    m = re.sub(r"[0-9]", "9", re.sub(r"[a-z]", "a", re.sub(r"[A-Z]", "A", str(s))))
    if collapse: m = re.sub(r"(.)\1+", r"\1+", m)
    return m[:28]


def _num(v): return isinstance(v, (int, float))
PRODS_OK = {"SAV01", "SAV02", "ISA01", "FXD12", "NOT90", "JNR01"}
# column -> (declared type, mandatory, validity rule, reason when invalid)
RULES = {
 "CUST_MSTR": {
  "CUST_NO": ("CHAR(10)", 1, lambda v: bool(re.fullmatch(r"\d{10}", v)), ""),
  "CUST_NM": ("CHAR(40)", 1, lambda v: bool(re.fullmatch(r"[A-Z'\- ]+, [A-Z'\- ]+", v)), 'Not "SURNAME, FIRST" upper-case'),
  "DOB": ("CHAR(10)", 1, lambda v: (d := parse_date(v)) is not None and 0 <= (AS_OF - d).days / 365.25 <= 110, "Unparseable date / placeholder"),
  "SEX_CD": ("CHAR(1)", 0, lambda v: v in ("M", "F", "1", "2"), "Not in documented domain"),
  "NATL_ID": ("CHAR(9)", 0, lambda v: bool(re.fullmatch(r"[A-Z]{2}\d{6}[A-Z]", v)), "Malformed national ID"),
  "PH_NO": ("CHAR(18)", 0, lambda v: bool(re.fullmatch(r"\+44 ?\d{4} ?\d{6}|0\d{4} ?\d{6}|\d{10}", v)), "Not a phone number"),
  "EMAIL_ADDR": ("CHAR(60)", 0, lambda v: bool(re.fullmatch(r"[^@\s]+@[^@\s]+\.[^@\s]+", v)), "Malformed e-mail"),
  "POST_CD": ("CHAR(8)", 0, lambda v: bool(re.fullmatch(r"[A-Z]{1,2}\d[A-Z\d]? \d[A-Z]{2}", v)), "Case / spacing"),
  "CUST_STAT": ("CHAR(1)", 1, lambda v: v in "AICDS", ""),
  "OPN_DT": ("CHAR(8)", 1, lambda v: parse_date(v) is not None, ""),
  "KYC_FLG": ("CHAR(1)", 0, lambda v: v in ("Y", "N", "P"), ""),
  "TAX_RES_CTRY": ("CHAR(3)", 0, lambda v: bool(re.fullmatch(r"[A-Z]{2}", v)) and v != "UK", "Not ISO alpha-2")},
 "SAV_ACCT": {
  "ACCT_NO": ("CHAR(12)", 1, lambda v: bool(re.fullmatch(r"\d{12}", v)), ""),
  "CUST_NO": ("CHAR(10)", 1, None, "No matching customer (orphan)"),          # FK - set in profile_all
  "PROD_CD": ("CHAR(5)", 1, lambda v: v in PRODS_OK, "Legacy product code"),
  "ACCT_STAT": ("CHAR(1)", 1, lambda v: v in ("A", "C", "D", "F"), "Undocumented status"),
  "OPN_DT": ("CHAR(8)", 1, lambda v: parse_date(v) is not None, ""),
  "CLS_DT": ("CHAR(8)", 0, lambda v: parse_date(v) is not None, ""),
  "CUR_BAL": ("NUM(15,2)", 1, lambda v: _num(v) and v >= 0, "Negative balance on savings"),
  "CCY": ("CHAR(3)", 1, lambda v: v in ("GBP", "EUR", "USD"), ""),
  "INT_RT": ("NUM(7,4)", 0, lambda v: _num(v) and (v == 0 or v >= 1) and v < 15, "Stored as fraction, not %"),
  "ACCR_INT": ("NUM(13,2)", 0, lambda v: _num(v) and v >= 0, ""),
  "LST_TXN_DT": ("CHAR(8)", 0, lambda v: parse_date(v) is not None, ""),
  "JOINT_FLG": ("CHAR(1)", 0, lambda v: v in ("Y", "N"), ""),
  "DORM_FLG": ("CHAR(1)", 0, lambda v: v in ("Y", "N"), ""),
  "BRANCH_CD": ("CHAR(4)", 1, lambda v: bool(re.fullmatch(r"\d{4}", v)), "")},
 "SAV_TXN": {
  "TXN_REF": ("CHAR(10)", 1, lambda v: bool(re.fullmatch(r"T\d{9}", v)), ""),
  "ACCT_NO": ("CHAR(12)", 1, None, "No matching account (orphan)"),
  "TXN_DT": ("CHAR(8)", 1, lambda v: parse_date(v) is not None, ""),
  "TXN_AMT": ("NUM(15,2)", 1, lambda v: _num(v) and v > 0, ""),
  "DR_CR_IND": ("CHAR(1)", 1, lambda v: v in ("D", "C"), ""),
  "TXN_CD": ("CHAR(4)", 1, lambda v: v in ("CSHD", "TFRI", "INT", "CHQD", "TFRO", "FEE", "STO"), ""),
  "RUN_BAL": ("NUM(15,2)", 0, lambda v: _num(v), "")}}
COLLAPSE = {"CUST_NM", "EMAIL_ADDR"}
blank = lambda v: v is None or (isinstance(v, str) and v.strip() == "")


def load_rows(con, table):
    con.row_factory = sqlite3.Row
    return [dict(r) for r in con.execute(f"SELECT * FROM {table}")]


def profile_column(rows, col, decl, req, rule, why):
    n = len(rows); nulls = nonnull = valid = numeric = dateish = 0
    freq, pats, bad = Counter(), Counter(), []
    for r in rows:
        v = r[col]
        if blank(v): nulls += 1; continue
        nonnull += 1; s = str(v); freq[s] += 1; pats[mask(s, col in COLLAPSE)] += 1
        if rule(v): valid += 1
        elif len(bad) < 5 and s not in bad: bad.append(s)
        if isinstance(v, (int, float)): numeric += 1
        elif parse_date(s): dateish += 1
    distinct = len(freq)
    inf = ("date" if nonnull and dateish / nonnull > .8 else "numeric" if nonnull and numeric / nonnull > .95 else "flag" if distinct <= 3 else
           "code" if distinct <= 14 else "identifier" if distinct / max(1, nonnull) >= .9 else "text")
    return {"column": col, "declared": decl, "mandatory": bool(req), "inferred": inf, "rows": n, "blank": nulls,
            "completeness": round(nonnull / n, 4), "distinct": distinct, "validity": round(valid / nonnull, 4) if nonnull else 1.0,
            "invalid_reason": why, "invalid_samples": bad, "top_values": freq.most_common(10), "top_patterns": pats.most_common(5), "pattern_count": len(pats)}


def profile_all(con):
    cust = {r[0] for r in con.execute("SELECT CUST_NO FROM CUST_MSTR")}
    accts = {r[0] for r in con.execute("SELECT ACCT_NO FROM SAV_ACCT")}
    out = {}
    for table, cols in RULES.items():
        rows = load_rows(con, table)
        prof = []
        for col, (decl, req, rule, why) in cols.items():
            if rule is None: rule = (lambda s: lambda v: v in s)(cust if table == "SAV_ACCT" else accts)
            prof.append(profile_column(rows, col, decl, req, rule, why))
        clean = 0
        for r in rows:
            ok = True
            for col, (decl, req, rule, why) in cols.items():
                v = r[col]
                if blank(v):
                    if req: ok = False; break
                else:
                    rl = rule or (lambda x, s=(cust if table == "SAV_ACCT" else accts): x in s)
                    if not rl(v): ok = False; break
            clean += ok
        out[table] = {"rows": len(rows), "clean_rows": clean, "columns": prof}
    return out


CHECKS = [  # id, severity, title, SQL returning offending keys, remediation, impacted targets
 ("orphan-acct", "critical", "Accounts referencing a non-existent customer", "SELECT ACCT_NO FROM SAV_ACCT WHERE CUST_NO NOT IN (SELECT CUST_NO FROM CUST_MSTR)",
  "Reject to exception queue; operations to trace customer or archive.", ["SAVINGS_ACCOUNT.party_id"]),
 ("orphan-txn", "critical", "Transactions referencing a non-existent account", "SELECT TXN_REF FROM SAV_TXN WHERE ACCT_NO NOT IN (SELECT ACCT_NO FROM SAV_ACCT)",
  "Reject; confirm they belong to purged accounts.", ["ACCOUNT_TXN.account_id"]),
 ("deceased-active", "critical", "Deceased customer with an active savings account",
  "SELECT a.ACCT_NO FROM SAV_ACCT a JOIN CUST_MSTR c ON c.CUST_NO=a.CUST_NO WHERE c.CUST_STAT='D' AND a.ACCT_STAT='A'",
  "Route to bereavement team; migrate as FROZEN pending estate processing.", ["PARTY.party_status", "SAVINGS_ACCOUNT.account_status"]),
 ("balance-ledger", "critical", "Account balance differs from transaction ledger",
  "SELECT a.ACCT_NO FROM SAV_ACCT a JOIN (SELECT ACCT_NO, ROUND(SUM(CASE DR_CR_IND WHEN 'C' THEN TXN_AMT ELSE -TXN_AMT END),2) l FROM SAV_TXN GROUP BY ACCT_NO) t ON t.ACCT_NO=a.ACCT_NO WHERE ABS(t.l-a.CUR_BAL)>0.004",
  "Finance to rule on authoritative source; load balance and log the break.", ["SAVINGS_ACCOUNT.current_balance"]),
 ("negative-balance", "high", "Negative balance on a savings product", "SELECT ACCT_NO FROM SAV_ACCT WHERE CUR_BAL<0", "Confirm write-off / fee error / sign inversion with product owner.", ["SAVINGS_ACCOUNT.current_balance"]),
 ("dup-national-id", "high", "Same national ID on multiple customer numbers",
  "SELECT NATL_ID FROM CUST_MSTR WHERE NATL_ID GLOB '[A-Z][A-Z][0-9][0-9][0-9][0-9][0-9][0-9][A-Z]' GROUP BY NATL_ID HAVING COUNT(*)>1", "Run match/merge; keep a cross-reference of legacy numbers.", ["PARTY.party_id"]),
 ("closed-nonzero", "high", "Closed account with non-zero balance", "SELECT ACCT_NO FROM SAV_ACCT WHERE ACCT_STAT='C' AND CUR_BAL<>0", "Treat as unclaimed funds or reopen.", ["SAVINGS_ACCOUNT.account_status"]),
 ("closed-no-date", "high", "Closed account without close date", "SELECT ACCT_NO FROM SAV_ACCT WHERE ACCT_STAT='C' AND (CLS_DT IS NULL OR TRIM(CLS_DT)='')", "Default to last transaction date and log as derived.", ["SAVINGS_ACCOUNT.close_date"]),
 ("status-x", "medium", "Undocumented account status code X", "SELECT ACCT_NO FROM SAV_ACCT WHERE ACCT_STAT='X'", "Business steward to decide; rows held back meanwhile.", ["SAVINGS_ACCOUNT.account_status"]),
 ("dormant-flag", "medium", "Dormant flag disagrees with 24-month inactivity rule",
  "SELECT ACCT_NO FROM SAV_ACCT WHERE DORM_FLG IS NOT NULL AND ((julianday('2026-11-30')-julianday(substr(LST_TXN_DT,1,4)||'-'||substr(LST_TXN_DT,5,2)||'-'||substr(LST_TXN_DT,7,2))>730)<>(DORM_FLG='Y'))",
  "Re-derive is_dormant from last_activity_date after load.", ["SAVINGS_ACCOUNT.is_dormant"]),
 ("open-before-onboarding", "medium", "Account opened before the customer was onboarded",
  "SELECT a.ACCT_NO FROM SAV_ACCT a JOIN CUST_MSTR c ON c.CUST_NO=a.CUST_NO WHERE a.OPN_DT<c.OPN_DT", "Set onboarding_date to earliest account open date.", ["PARTY.onboarding_date"]),
 ("no-account", "info", "Customers with no savings account", "SELECT CUST_NO FROM CUST_MSTR WHERE CUST_NO NOT IN (SELECT CUST_NO FROM SAV_ACCT)", "Confirm scope: migrate only savings holders?", ["PARTY.party_id"])]


def run_checks(con):
    totals = {"orphan-acct": "SAV_ACCT", "orphan-txn": "SAV_TXN", "dup-national-id": "CUST_MSTR", "no-account": "CUST_MSTR"}
    out = []
    for cid, sev, title, sql, fix, tg in CHECKS:
        keys = [r[0] for r in con.execute(sql)]
        out.append({"id": cid, "severity": sev, "title": title, "count": len(keys), "samples": keys[:5], "remediation": fix, "affects": tg})
    return out
