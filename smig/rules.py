"""Step 3 - target model, transformation-rule library and the mapping suggestion engine.
The engine picks and scores the source column from profile evidence; the rule library supplies the transformation."""
import re
from .profiling import parse_date, blank

MAPS = {
 "gender": {"M": "MALE", "m": "MALE", "1": "MALE", "F": "FEMALE", "f": "FEMALE", "2": "FEMALE", "U": "UNSPECIFIED"},
 "party_status": {"A": "ACTIVE", "I": "INACTIVE", "C": "CLOSED", "D": "DECEASED", "S": "SUSPENDED"},
 "kyc": {"Y": "VERIFIED", "N": "NOT_VERIFIED", "P": "PENDING"},
 "ctry": {"GB": "GB", "GBR": "GB", "UK": "GB", "US": "US", "IE": "IE"},
 "prod": {"SAV01": "SAV-STD", "SV1": "SAV-STD", "SAV02": "SAV-PREMIUM", "ISA01": "ISA-CASH", "FXD12": "FIXED-12M", "NOT90": "NOTICE-90D", "JNR01": "SAV-JUNIOR"},
 "acct_status": {"A": "ACTIVE", "C": "CLOSED", "D": "DORMANT", "F": "FROZEN"},
 "ccy": {"GBP": "GBP", "EUR": "EUR", "USD": "USD"}, "yn": {"Y": 1, "N": 0}, "dir": {"D": "DEBIT", "C": "CREDIT"},
 "txn": {"CSHD": "CASH_DEPOSIT", "TFRI": "TRANSFER_IN", "INT": "INTEREST_CREDIT", "CHQD": "CHEQUE_DEBIT", "TFRO": "TRANSFER_OUT", "FEE": "FEE", "STO": "STANDING_ORDER"}}


def lk(m, v): return None if blank(v) else m.get(str(v).strip())
def title(s): return re.sub(r"(^|[\s'-])([a-z])", lambda m: m.group(1) + m.group(2).upper(), s.lower())


def split_name(s):
    if blank(s): return None
    s = " ".join(s.split())
    if "," in s: fam, giv = [x.strip() for x in s.split(",", 1)]
    else: p = s.split(" "); fam, giv = p[-1], " ".join(p[:-1])
    return (title(giv), title(fam)) if fam and giv else None


def phone(v):
    if blank(v): return None
    d = re.sub(r"[\s()-]", "", str(v))
    if re.fullmatch(r"\+44\d{10}", d): return d
    if re.fullmatch(r"0\d{10}", d): return "+44" + d[1:]
    if re.fullmatch(r"7\d{9}", d): return "+44" + d
    return None


def postcode(v):
    if blank(v): return None
    p = re.sub(r"\s", "", v).upper(); o = p[:-3] + " " + p[-3:]
    return o if re.fullmatch(r"[A-Z]{1,2}\d[A-Z\d]? \d[A-Z]{2}", o) else None


def rate(v):
    if not isinstance(v, (int, float)): return None
    return round(v * 100 if 0 < v < 1 else v, 4)


def num(v, nd=2): return round(v, nd) if isinstance(v, (int, float)) else None


# (table, field, type, mandatory, glossary aka, source column, summary, fn(row, ctx), crosswalk or None) ; src None => no source (gap)
T = []
def t(table, name, typ, req, aka, src=None, summary="", fn=None, xw=None): T.append(dict(table=table, name=name, type=typ, mandatory=bool(req), aka=aka, src=src, summary=summary, fn=fn, crosswalk=xw))
P, A, X = "PARTY", "SAVINGS_ACCOUNT", "ACCOUNT_TXN"
t(P, "party_id", "id", 1, "customer number", "CUST_NO", "Carry legacy customer number as party key", lambda r, c: None if blank(r["CUST_NO"]) else r["CUST_NO"].strip())
t(P, "full_name", "string", 1, "customer name", "CUST_NM", "Re-order 'SURNAME, FIRST' and apply proper case", lambda r, c: (lambda s: f"{s[0]} {s[1]}" if s else None)(split_name(r["CUST_NM"])))
t(P, "given_name", "string", 1, "customer name first", "CUST_NM", "Split on comma; no comma => last token is surname", lambda r, c: (split_name(r["CUST_NM"]) or (None,))[0])
t(P, "family_name", "string", 1, "customer name surname", "CUST_NM", "Split on comma; no comma => last token is surname", lambda r, c: (split_name(r["CUST_NM"]) or (None, None))[1])
t(P, "date_of_birth", "date", 1, "birth date", "DOB", "3 source formats -> ISO; 00000000/99991231 sentinels -> NULL; 2-digit year pivot 26", lambda r, c: (lambda d: d.isoformat() if d else None)(parse_date(r["DOB"])))
t(P, "gender", "enum", 0, "sex code", "SEX_CD", "Numeric and letter codes -> MALE/FEMALE/UNSPECIFIED", lambda r, c: lk(MAPS["gender"], r["SEX_CD"]), MAPS["gender"])
t(P, "national_id", "id", 0, "national id", "NATL_ID", "Upper-case; malformed values to exception queue", lambda r, c: (lambda v: v if re.fullmatch(r"[A-Z]{2}\d{6}[A-Z]", v) else None)(r["NATL_ID"].strip().upper()) if not blank(r["NATL_ID"]) else None)
t(P, "mobile_e164", "string", 0, "phone number", "PH_NO", "Normalise to E.164 (+44...); junk -> NULL", lambda r, c: phone(r["PH_NO"]))
t(P, "email_address", "string", 0, "email address", "EMAIL_ADDR", "Trim, lower-case, syntax check", lambda r, c: (lambda e: e if re.fullmatch(r"[^@\s]+@[^@\s]+\.[^@\s]+", e) else None)(r["EMAIL_ADDR"].strip().lower()) if not blank(r["EMAIL_ADDR"]) else None)
t(P, "postal_code", "string", 0, "post code", "POST_CD", "Upper-case, single space before inward code", lambda r, c: postcode(r["POST_CD"]))
t(P, "party_status", "enum", 1, "customer status", "CUST_STAT", "Status code lookup", lambda r, c: lk(MAPS["party_status"], r["CUST_STAT"]), MAPS["party_status"])
t(P, "onboarding_date", "date", 1, "customer open date", "OPN_DT", "YYYYMMDD -> ISO", lambda r, c: (lambda d: d.isoformat() if d else None)(parse_date(r["OPN_DT"])))
t(P, "kyc_status", "enum", 0, "kyc flag", "KYC_FLG", "Flag lookup; blank -> NULL (steward to decide default)", lambda r, c: lk(MAPS["kyc"], r["KYC_FLG"]), MAPS["kyc"])
t(P, "tax_residency_country", "string", 0, "tax residency country", "TAX_RES_CTRY", "GBR / UK -> ISO alpha-2 GB", lambda r, c: lk(MAPS["ctry"], r["TAX_RES_CTRY"]), MAPS["ctry"])
t(P, "risk_rating", "enum", 0, "customer risk score band"); t(P, "fatca_status", "enum", 0, "fatca self certification"); t(P, "marketing_consent", "boolean", 0, "marketing preference opt")
t(A, "account_id", "id", 1, "account number", "ACCT_NO", "Carry legacy account number", lambda r, c: None if blank(r["ACCT_NO"]) else r["ACCT_NO"].strip())
t(A, "party_id", "id", 1, "customer number", "CUST_NO", "FK to PARTY; orphans rejected", lambda r, c: r["CUST_NO"] if r["CUST_NO"] in c["custs"] else None)
t(A, "product_code", "enum", 1, "product code", "PROD_CD", "Product crosswalk (SV1 folds into SAV-STD)", lambda r, c: lk(MAPS["prod"], r["PROD_CD"]), MAPS["prod"])
t(A, "account_status", "enum", 1, "account status", "ACCT_STAT", "Status lookup; code X has no agreed target", lambda r, c: lk(MAPS["acct_status"], r["ACCT_STAT"]), MAPS["acct_status"])
t(A, "open_date", "date", 1, "account open date", "OPN_DT", "YYYYMMDD -> ISO", lambda r, c: (lambda d: d.isoformat() if d else None)(parse_date(r["OPN_DT"])))
t(A, "close_date", "date", 0, "close date", "CLS_DT", "YYYYMMDD -> ISO", lambda r, c: (lambda d: d.isoformat() if d else None)(parse_date(r["CLS_DT"])))
t(A, "current_balance", "decimal", 1, "current balance", "CUR_BAL", "DECIMAL(15,2); ledger reconciliation required", lambda r, c: num(r["CUR_BAL"]))
t(A, "currency_code", "enum", 1, "currency", "CCY", "ISO 4217 domain check", lambda r, c: lk(MAPS["ccy"], r["CCY"]), MAPS["ccy"])
t(A, "interest_rate_pct", "decimal", 0, "interest rate", "INT_RT", "Detect scale: values < 1 are fractions -> x100", lambda r, c: rate(r["INT_RT"]))
t(A, "accrued_interest", "decimal", 0, "accrued interest", "ACCR_INT", "DECIMAL(13,2)", lambda r, c: num(r["ACCR_INT"]))
t(A, "last_activity_date", "date", 0, "last transaction date", "LST_TXN_DT", "YYYYMMDD -> ISO", lambda r, c: (lambda d: d.isoformat() if d else None)(parse_date(r["LST_TXN_DT"])))
t(A, "is_joint", "boolean", 0, "joint flag", "JOINT_FLG", "Y/N -> boolean", lambda r, c: lk(MAPS["yn"], r["JOINT_FLG"]), MAPS["yn"])
t(A, "is_dormant", "boolean", 0, "dormant flag", "DORM_FLG", "Y/N -> boolean (re-derive after load)", lambda r, c: lk(MAPS["yn"], r["DORM_FLG"]), MAPS["yn"])
t(A, "branch_id", "id", 1, "branch code", "BRANCH_CD", "Left-pad 4-digit branch to 6 digits", lambda r, c: None if blank(r["BRANCH_CD"]) else r["BRANCH_CD"].zfill(6))
t(A, "fscs_eligible", "boolean", 0, "deposit guarantee eligibility")
t(X, "txn_id", "id", 1, "transaction reference", "TXN_REF", "Carry legacy reference", lambda r, c: None if blank(r["TXN_REF"]) else r["TXN_REF"])
t(X, "account_id", "id", 1, "account number", "ACCT_NO", "FK to SAVINGS_ACCOUNT; orphans rejected", lambda r, c: r["ACCT_NO"] if r["ACCT_NO"] in c["accts"] else None)
t(X, "posting_date", "date", 1, "transaction date", "TXN_DT", "YYYYMMDD -> ISO", lambda r, c: (lambda d: d.isoformat() if d else None)(parse_date(r["TXN_DT"])))
t(X, "amount", "decimal", 1, "transaction amount", "TXN_AMT", "Sign the amount using DR_CR_IND (debit negative)", lambda r, c: None if not isinstance(r["TXN_AMT"], (int, float)) or r["DR_CR_IND"] not in "DC" else (-r["TXN_AMT"] if r["DR_CR_IND"] == "D" else r["TXN_AMT"]))
t(X, "direction", "enum", 1, "debit credit indicator", "DR_CR_IND", "D/C -> DEBIT/CREDIT", lambda r, c: lk(MAPS["dir"], r["DR_CR_IND"]), MAPS["dir"])
t(X, "txn_type", "enum", 1, "transaction code", "TXN_CD", "Transaction code crosswalk", lambda r, c: lk(MAPS["txn"], r["TXN_CD"]), MAPS["txn"])
t(X, "balance_after", "decimal", 0, "running balance", "RUN_BAL", "Carry running balance", lambda r, c: num(r["RUN_BAL"]))
t(X, "channel", "enum", 0, "origination channel")
SOURCE_OF = {P: "CUST_MSTR", A: "SAV_ACCT", X: "SAV_TXN"}

ABBR = dict(CUST="customer", NM="name", NO="number", DT="date", ACCT="account", STAT="status", BAL="balance", CCY="currency", INT="interest", RT="rate", CLS="close",
            OPN="open", PH="phone", ADDR="address", NATL="national", CTRY="country", TXN="transaction", IND="indicator", CD="code", MSTR="master", LST="last", CUR="current",
            ACCR="accrued", DORM="dormant", FLG="flag", PROD="product", RES="residency", DOB="date birth", DR="debit", CR="credit", REF="reference", RUN="running", AMT="amount")
CANON = {"gender": "sex", "postal": "post", "no": "number"}; STOP = {"of", "is", "pct"}
def toks(s):
    o = set()
    for w in re.split(r"[_\s]+", s):
        for x in ABBR.get(w.upper(), w).split():
            x = CANON.get(x.lower(), x.lower())
            if x not in STOP: o.add(x)
    return o
def dice(a, b): return 2 * len(a & b) / (len(a) + len(b)) if a and b else 0.0
COMPAT = {"date": {"date": 1}, "decimal": {"numeric": 1}, "boolean": {"flag": 1, "code": .5}, "enum": {"code": 1, "flag": .8, "text": .2, "identifier": .2},
          "id": {"identifier": 1, "code": .4, "text": .5}, "string": {"text": 1, "identifier": .8, "code": .7, "flag": .5, "date": .3, "numeric": .3}}


def suggest(profile, rows_by_table, ctx):
    """Return one proposal per target field."""
    out = []
    for tg in T:
        src_table = SOURCE_OF[tg["table"]]; cols = profile[src_table]["columns"]
        tn, ta = toks(tg["name"]), toks(tg["aka"])
        cands = sorted(({"column": c["column"], "name": max(dice(toks(c["column"]), tn), dice(toks(c["column"]), ta)),
                         "type": COMPAT[tg["type"]].get(c["inferred"], .1), "p": c} for c in cols), key=lambda x: -(.4 * x["name"] + .2 * x["type"]))
        best = cands[0]
        base = {"target": f"{tg['table']}.{tg['name']}", "target_type": tg["type"], "mandatory": tg["mandatory"], "source_table": src_table}
        if tg["fn"] is None or best["name"] < .5:
            out.append({**base, "source_column": None, "confidence": 0, "status": "gap", "note": "No source in legacy extract; business input required"}); continue
        attempted = ok = nulls = unmapped = 0
        for r in rows_by_table[src_table]:
            o = tg["fn"](r, ctx)
            if o is None: nulls += 1
            if not blank(r[tg["src"]]):
                attempted += 1
                if o is not None: ok += 1
                elif tg["crosswalk"]: unmapped += 1
        y = ok / attempted if attempted else 1.0; v = best["p"]["validity"]
        conf = .4 * best["name"] + .2 * best["type"] + .25 * y + .15 * v
        mismatch = best["column"] != tg["src"]
        status = "auto" if (not mismatch and conf >= .9 and y >= .97 and v >= .95 and unmapped == 0) else "review"
        out.append({**base, "source_column": best["column"], "confidence": round(conf, 3), "status": status, "rule": tg["summary"],
                    "evidence": {"name": round(best["name"], 2), "type": best["type"], "yield": round(y, 3), "validity": round(v, 3), "unmapped_values": unmapped, "target_nulls": nulls},
                    "template_mismatch": mismatch})
    return out
