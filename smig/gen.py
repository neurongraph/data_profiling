"""Step 1 - synthetic legacy data. Creates the legacy core-banking tables (with seeded defects)
and the empty target schema in one SQLite file. No real customer data is involved."""
import random, sqlite3, csv, datetime as dt, pathlib

AS_OF = dt.date(2026, 11, 30)
FM = "JAMES OLIVER WILLIAM HENRY GEORGE THOMAS ARTHUR DANIEL SAMUEL RAJESH MOHAMMED LIAM NOAH OWEN ETHAN CALLUM HUGO ISAAC FINLEY ADAM".split()
FF = "OLIVIA AMELIA ISLA EMILY POPPY SOPHIE GRACE CHLOE PRIYA FATIMA LUCY ELLA HANNAH MAYA ZARA IMOGEN HOLLY NIAMH AISHA ROSE".split()
LAST = ("SMITH JONES TAYLOR BROWN WILLIAMS WILSON JOHNSON DAVIES PATEL ROBINSON WRIGHT THOMPSON EVANS WALKER WHITE "
        "ROBERTS GREEN HALL WOOD JACKSON O'BRIEN KHAN SINGH CLARKE HUGHES EDWARDS COLLINS MORGAN BELL KELLY").split()
PRODS = [("SAV01", .35, 1.5), ("SAV02", .15, 2.8), ("ISA01", .2, 3.4), ("FXD12", .1, 4.6), ("NOT90", .08, 3.9), ("JNR01", .05, 3.0), ("SV1", .07, 1.2)]
BRANCHES = "0101 0112 0207 0310 0455 0521 0638 0702 0815 0933 1004 1120".split()

LEGACY_DDL = """
CREATE TABLE CUST_MSTR(CUST_NO TEXT,CUST_NM TEXT,DOB TEXT,SEX_CD TEXT,NATL_ID TEXT,PH_NO TEXT,EMAIL_ADDR TEXT,POST_CD TEXT,CUST_STAT TEXT,OPN_DT TEXT,KYC_FLG TEXT,TAX_RES_CTRY TEXT);
CREATE TABLE SAV_ACCT(ACCT_NO TEXT,CUST_NO TEXT,PROD_CD TEXT,ACCT_STAT TEXT,OPN_DT TEXT,CLS_DT TEXT,CUR_BAL REAL,CCY TEXT,INT_RT REAL,ACCR_INT REAL,LST_TXN_DT TEXT,JOINT_FLG TEXT,DORM_FLG TEXT,BRANCH_CD TEXT);
CREATE TABLE SAV_TXN(TXN_REF TEXT,ACCT_NO TEXT,TXN_DT TEXT,TXN_AMT REAL,DR_CR_IND TEXT,TXN_CD TEXT,RUN_BAL REAL);
"""
TARGET_DDL = """
CREATE TABLE PARTY(party_id TEXT PRIMARY KEY,full_name TEXT,given_name TEXT,family_name TEXT,date_of_birth TEXT,gender TEXT,national_id TEXT,mobile_e164 TEXT,email_address TEXT,postal_code TEXT,party_status TEXT NOT NULL,onboarding_date TEXT,kyc_status TEXT,tax_residency_country TEXT,risk_rating TEXT,fatca_status TEXT,marketing_consent INTEGER);
CREATE TABLE SAVINGS_ACCOUNT(account_id TEXT PRIMARY KEY,party_id TEXT NOT NULL REFERENCES PARTY(party_id),product_code TEXT NOT NULL,account_status TEXT NOT NULL,open_date TEXT NOT NULL,close_date TEXT,current_balance REAL NOT NULL,currency_code TEXT NOT NULL,interest_rate_pct REAL,accrued_interest REAL,last_activity_date TEXT,is_joint INTEGER,is_dormant INTEGER,branch_id TEXT,fscs_eligible INTEGER);
CREATE TABLE ACCOUNT_TXN(txn_id TEXT PRIMARY KEY,account_id TEXT NOT NULL REFERENCES SAVINGS_ACCOUNT(account_id),posting_date TEXT NOT NULL,amount REAL NOT NULL,direction TEXT NOT NULL,txn_type TEXT NOT NULL,balance_after REAL,channel TEXT);
CREATE TABLE EXCEPTION_QUEUE(target_table TEXT,source_key TEXT,reason TEXT);
"""


def _d(s): return dt.date.fromisoformat(s)
def _ymd(d): return d.strftime("%Y%m%d")


def generate(seed=20261206, n_cust=1500):
    R = random.Random(seed)
    L = lambda: chr(65 + R.randint(0, 25))

    def wpick(pairs):
        r, s = R.random(), 0
        for v, w, *rest in pairs:
            s += w
            if r < s: return (v, w, *rest)
        return (pairs[-1][0], pairs[-1][1], *pairs[-1][2:])

    used = set()
    def natl():
        while True:
            s = L() + L() + f"{R.randint(0, 999999):06d}" + L()
            if s not in used: used.add(s); return s

    def mk(i, base=None):
        g = base["_g"] if base else R.choice("MF")
        f = base["_f"] if base else R.choice(FM if g == "M" else FF)
        l = base["_l"] if base else R.choice(LAST)
        dob = base["_dob"] if base else dt.date(R.randint(1940, 2008), R.randint(1, 12), R.randint(1, 28))
        oy, om = R.randint(1999, 2026), R.randint(1, 12)
        if oy == 2026 and om > 11: om = R.randint(1, 11)
        opn = base["_open"] if base else dt.date(oy, om, R.randint(1, 28))
        r = R.random()
        d8 = _ymd(dob)
        dobs = (d8 if r < .70 else f"{d8[6:]}/{d8[4:6]}/{d8[:4]}" if r < .90 else d8[2:] if r < .96 else None if r < .975 else "00000000" if r < .99 else "99991231")
        r = R.random()
        nm = f"{l}, {f}" if r < .86 else f"{f} {l}" if r < .94 else f"{l}, {f}".lower() if r < .97 else f"{l}, {f}  "
        sx = ("MF"[g == "F"], "12"[g == "F"])
        r = R.random()
        sex = sx[0] if r < .55 else sx[1] if r < .90 else "U" if r < .94 else None if r < .97 else sx[0].lower()
        d = "77" + f"{R.randint(0, 99999999):08d}"; r = R.random()
        ph = None if r < .05 else "N/A" if r < .08 else f"0{d[:4]} {d[4:]}" if r < .55 else f"+44 {d[:4]} {d[4:]}" if r < .85 else d
        r = R.random()
        em = f"{f.lower()}.{''.join(c for c in l.lower() if c.isalpha())}{R.randint(1, 99)}@example.com"
        em = None if r < .12 else em.replace("@", "") if r < .15 else em
        r = R.random(); pc = f"{L()}{L()}{R.randint(1, 9)} {R.randint(1, 9)}{L()}{L()}"
        pc = None if r < .04 else pc.lower() if r < .10 else pc.replace(" ", "") if r < .15 else pc
        nid = base["NATL_ID"] if base else (None if R.random() < .02 else natl())
        if not base and nid and R.random() < .02: nid = nid[:7] + nid[8]
        return {"CUST_NO": f"{1000000 + i:010d}", "CUST_NM": nm, "DOB": dobs, "SEX_CD": sex, "NATL_ID": nid, "PH_NO": ph, "EMAIL_ADDR": em, "POST_CD": pc,
                "CUST_STAT": wpick([("A", .86), ("I", .07), ("C", .04), ("D", .01), ("S", .02)])[0], "OPN_DT": _ymd(opn),
                "KYC_FLG": wpick([("Y", .85), ("N", .06), ("P", .06), (None, .03)])[0],
                "TAX_RES_CTRY": wpick([("GB", .78), ("GBR", .07), ("UK", .08), ("US", .03), ("IE", .02), (None, .02)])[0],
                "_g": g, "_f": f, "_l": l, "_dob": dob, "_open": opn}

    cust = [mk(i) for i in range(n_cust)]
    base = list(cust)
    cust += [mk(n_cust + k, R.choice(base)) for k in range(30)]  # duplicate persons

    accts, txns, an, tn = [], [], 0, 0
    for c in base:
        na = 0 if R.random() < .1 else (1 if R.random() < .65 else (2 if R.random() < .7 else 3))
        for _ in range(na):
            prod = wpick([(p[0], p[1], p[2]) for p in PRODS]); rate = prod[2] + R.random() * .8
            closed = c["CUST_STAT"] == "C" or R.random() < .06
            opn = c["_open"] + dt.timedelta(days=-R.randint(30, 400) if R.random() < .02 else R.randint(0, 900))
            if opn > dt.date(2026, 10, 31): opn = min(c["_open"], dt.date(2026, 10, 15))
            if closed and opn + dt.timedelta(days=40) > AS_OF: closed = False
            frozen = (not closed) and R.random() < .012
            xstat = (not closed) and (not frozen) and R.random() < .02
            dormant = (not closed) and R.random() < .12 and opn < AS_OF - dt.timedelta(days=1000)
            end = min(opn + dt.timedelta(days=R.randint(30, 1500)), AS_OF) if closed else AS_OF
            if dormant: end = opn + dt.timedelta(days=R.randint(10, max(11, (AS_OF - dt.timedelta(days=760) - opn).days)))
            ccy = wpick([("GBP", .9), ("EUR", .06), ("USD", .04)])[0]
            an += 1; acct_no = "30" + f"{an:010d}"
            span = max(1, (end - opn).days)
            dts = sorted(opn + dt.timedelta(days=R.randint(0, span)) for _ in range(R.randint(2, 9)))
            bal, mine = 0, []
            for k, d in enumerate(dts):
                credit = k == 0 or bal < 300 or R.random() < .5
                amt = R.randint(100, 800000) if credit else R.randint(100, bal)
                bal += amt if credit else -amt; tn += 1
                mine.append({"TXN_REF": f"T{tn:09d}", "ACCT_NO": acct_no, "TXN_DT": _ymd(d), "TXN_AMT": amt / 100, "DR_CR_IND": "C" if credit else "D",
                             "TXN_CD": R.choice(["CSHD", "TFRI", "INT"] if credit else ["CHQD", "TFRO", "FEE", "STO"]), "RUN_BAL": bal / 100})
            if closed and R.random() >= .05 and bal > 0:
                tn += 1; mine.append({"TXN_REF": f"T{tn:09d}", "ACCT_NO": acct_no, "TXN_DT": _ymd(end), "TXN_AMT": bal / 100, "DR_CR_IND": "D", "TXN_CD": "TFRO", "RUN_BAL": 0}); bal = 0
            txns += mine
            cur = bal / 100
            if R.random() < .06: cur = round(bal + R.randint(-5000, 5000)) / 100
            if R.random() < .01: cur = -abs(cur or 12.5)
            stale = (AS_OF - dts[-1]).days > 730
            dorm = "Y" if stale else "N"
            if R.random() < .03: dorm = "N" if dorm == "Y" else "Y"
            if R.random() < .01: dorm = None
            irt = round(rate, 2)
            if R.random() < .12: irt = round(rate / 100, 4)
            accts.append({"ACCT_NO": acct_no, "CUST_NO": ("99" + str(R.randint(10000000, 99999999))) if R.random() < .01 else c["CUST_NO"], "PROD_CD": prod[0],
                          "ACCT_STAT": "C" if closed else "F" if frozen else "X" if xstat else ("D" if stale and R.random() < .7 else "A"),
                          "OPN_DT": _ymd(opn), "CLS_DT": _ymd(end) if closed and R.random() >= .12 else None, "CUR_BAL": cur, "CCY": ccy, "INT_RT": irt,
                          "ACCR_INT": 0 if closed else round(bal / 100 * rate / 100 * R.randint(1, 300) / 365, 2), "LST_TXN_DT": _ymd(dts[-1]),
                          "JOINT_FLG": "Y" if R.random() < .12 else "N", "DORM_FLG": dorm, "BRANCH_CD": R.choice(BRANCHES)})
    for _ in range(25):  # orphan transactions
        tn += 1
        txns.append({"TXN_REF": f"T{tn:09d}", "ACCT_NO": "30" + f"{R.randint(9000000, 9999999):010d}", "TXN_DT": _ymd(dt.date(2025, 1, 1) + dt.timedelta(days=R.randint(0, 600))),
                     "TXN_AMT": float(R.randint(5, 900)), "DR_CR_IND": R.choice("CD"), "TXN_CD": "FEE", "RUN_BAL": 0})
    return cust, accts, txns


def build(db_path, csv_dir=None, seed=20261206):
    db_path = pathlib.Path(db_path); db_path.parent.mkdir(parents=True, exist_ok=True)
    if db_path.exists(): db_path.unlink()
    cust, accts, txns = generate(seed)
    con = sqlite3.connect(db_path)
    con.executescript(LEGACY_DDL + TARGET_DDL)
    for table, rows in (("CUST_MSTR", cust), ("SAV_ACCT", accts), ("SAV_TXN", txns)):
        cols = [r[1] for r in con.execute(f"PRAGMA table_info({table})")]
        con.executemany(f"INSERT INTO {table} VALUES ({','.join('?' * len(cols))})", [[r[c] for c in cols] for r in rows])
        if csv_dir:
            pathlib.Path(csv_dir).mkdir(parents=True, exist_ok=True)
            with open(pathlib.Path(csv_dir) / f"{table}.csv", "w", newline="") as fh:
                w = csv.writer(fh); w.writerow(cols); w.writerows([[r[c] for c in cols] for r in rows])
    con.commit(); con.close()
    return {"CUST_MSTR": len(cust), "SAV_ACCT": len(accts), "SAV_TXN": len(txns)}
