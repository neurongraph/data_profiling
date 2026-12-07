"""Step 1 - simulated FDMP-style source data (VM-aligned customer_savings_source), CIS baseline
snapshots, and the empty CIS-aligned target (customer_savings_l2). Every value is synthetic and seeded.
The generator writes a CLEAN base; every defect the demo shows is planted afterwards by a scenario file
(scenarios/*.toml) through smig/injectors.py, and recorded in out/scenario_manifest.json."""
import random, sqlite3, csv, datetime as dt, pathlib

AS_OF = dt.date(2026, 11, 30)
N_PARTY = 1000
OUT = pathlib.Path("out")
DBS = {"customer_savings_source": OUT / "customer_savings_source.db",
       "customer_savings_l2": OUT / "customer_savings_l2.db",
       "business_data_profiling": OUT / "business_data_profiling.db"}

SOURCE = {
 "ets_idv_sample_file": ["party_id", "decision"],
 "personalcustdetails": ["party_id", "title", "first_name", "middle_name", "last_name", "date_of_birth", "gender", "marital_status", "national_insurance_number",
                         "work_phone", "mobile_phone", "other_phone"],
 "prep_cust_details": ["ets_party_id", "cdm_party_id", "ets_country_of_birth", "cdm_country_of_birth", "ets_country_of_nationality_1", "cdm_nationality",
                       "ets_country_of_nationality_2", "cdm_secondary_nationality"],
 "paf_address_cleansed": ["party_id", "m-ad-house-no", "m-ad-bldg-nam", "m-ad-sub-bldg-nam", "m-ad-town", "m-ad-county", "m-ad-local-1", "m-ad-local-2",
                          "m-ad-cntry", "m-ad-pc-outer", "m-ad-pc-inner", "m-ad-paf-ind", "m-ad-dp-sfx", "m-ad-po-box", "m-ad-bfpo-num"]}
BASELINE = {  # CIS-shaped snapshots of the existing target-side data (origin customer_savings_dbt)
 "baseline_ba000": "CUSNBR CUSCAT IDCHKSTA INCIDENTAL_PAN LOAD_TIMESTAMP",
 "baseline_ba001": "PARTY_ID DTEBIR NAMFST1 NAMFST2 NAMFST3 NAMFAM1 NAMTTL SEX MRTSTA NINNBR COUBIRISO COUNAT1 COUNAT2 CUSINI DNPFACIND DNPINTIND NOTFAXIND NOTSMSMKT "
                   "CONTNBR CONTYP",
 "baseline_bc001": "PARTY_ID CMNPNTNBR OUTCDE INNCDE PAFIND ADRBFPNBR ADRBLDNAM ADRBLDNBR COUISOCDE ADRDPDTHF ADRTHF ADRTWN SUBBLDNAM DVYPNTSFX GEOTYPCPP ADRDCT ADRBOXNBR ADRDPDDCT"}
TARGET = {
 "BA000": "CUSNBR CUSCAT IDCHKSTA INCIDENTAL_PAN LOAD_TIMESTAMP",
 "BA001": "PARTY_ID DTEBIR NAMFST1 NAMFST2 NAMFST3 NAMFAM1 NAMTTL SEX MRTSTA NINNBR COUBIRISO COUNAT1 COUNAT2 CUSINI DNPFACIND DNPINTIND NOTFAXIND NOTSMSMKT "
          "CONTNBR CONTYP",
 "BC001": "PARTY_ID CMNPNTNBR OUTCDE INNCDE PAFIND ADRBFPNBR ADRBLDNAM ADRBLDNBR COUISOCDE ADRDPDTHF ADRTHF ADRTWN SUBBLDNAM DVYPNTSFX GEOTYPCPP ADRDCT ADRBOXNBR ADRDPDDCT"}

FM = "James Oliver William Henry George Thomas Arthur Daniel Samuel Rajesh Mohammed Liam Noah Owen Ethan Callum Hugo Isaac Finley Adam".split()
FF = "Olivia Amelia Isla Emily Poppy Sophie Grace Chloe Priya Fatima Lucy Ella Hannah Maya Zara Imogen Holly Niamh Aisha Rose".split()
LAST = ("Smith Jones Taylor Brown Williams Wilson Johnson Davies Patel Robinson Wright Thompson Evans Walker White Roberts Green Hall Wood Jackson "
        "O'Brien Khan Singh Clarke Hughes Edwards Collins Morgan Bell Kelly MacLeod Nowak Okafor Murphy").split()
COUNTRIES = [("GB", .82, ["United Kingdom", "UK", "England", "Scotland", "Wales", "GBR", "GB"]), ("IE", .03, ["Ireland", "IRL", "Republic of Ireland"]),
             ("IN", .04, ["India", "IND"]), ("PL", .03, ["Poland", "POL"]), ("NG", .02, ["Nigeria", "NGA"]), ("PK", .02, ["Pakistan", "PAK"]),
             ("US", .02, ["United States", "USA"]), ("FR", .02, ["France", "FRA"])]
REGIONS = [  # region, weight, postcode areas, towns, county
 ("London", .16, ["E", "N", "SW", "SE", "W", "NW"], ["LONDON"], "GREATER LONDON"),
 ("South East", .14, ["GU", "RG", "BN", "ME", "OX"], ["GUILDFORD", "READING", "BRIGHTON", "MAIDSTONE", "OXFORD"], "SURREY"),
 ("South West", .09, ["BS", "EX", "PL", "BA"], ["BRISTOL", "EXETER", "PLYMOUTH", "BATH"], "DEVON"),
 ("East of England", .09, ["CB", "NR", "IP", "CM"], ["CAMBRIDGE", "NORWICH", "IPSWICH", "CHELMSFORD"], "NORFOLK"),
 ("Midlands", .15, ["B", "CV", "NG", "LE", "DE"], ["BIRMINGHAM", "COVENTRY", "NOTTINGHAM", "LEICESTER", "DERBY"], "WEST MIDLANDS"),
 ("North West", .11, ["M", "L", "PR", "WA"], ["MANCHESTER", "LIVERPOOL", "PRESTON", "WARRINGTON"], "LANCASHIRE"),
 ("North East & Yorkshire", .11, ["LS", "NE", "S", "YO"], ["LEEDS", "NEWCASTLE", "SHEFFIELD", "YORK"], "WEST YORKSHIRE"),
 ("Scotland", .08, ["EH", "G", "AB", "DD"], ["EDINBURGH", "GLASGOW", "ABERDEEN", "DUNDEE"], "LOTHIAN"),
 ("Wales", .05, ["CF", "SA", "LL"], ["CARDIFF", "SWANSEA", "BANGOR"], "GLAMORGAN"),
 ("Northern Ireland", .02, ["BT"], ["BELFAST"], "ANTRIM")]
NIN_A, NIN_B = "ABCEGHJKLMNOPRSTWXYZ", "ABCEGHJKLMNPRSTWXYZ"
from .reference import NIN_BAD_PREFIX                           # never issued (metadata/value_sets.yaml); the clean base must not contain them


def nin_prefix(R):
    while True:
        p = R.choice(NIN_A) + R.choice(NIN_B)
        if p not in NIN_BAD_PREFIX: return p


def connect():
    """One connection with the three schemas attached, so SQL reads like the Databricks runbook."""
    OUT.mkdir(exist_ok=True)
    con = sqlite3.connect(":memory:")
    for schema, path in DBS.items(): con.execute(f"ATTACH DATABASE '{path}' AS {schema}")
    return con


def q(c): return f'"{c}"'


def make_parties(R):
    def wpick(pairs):
        r, s = R.random(), 0
        for p in pairs:
            s += p[1]
            if r < s: return p
        return pairs[-1]
    parties = []
    for i in range(N_PARTY):
        g = R.choice("MF")
        dob = dt.date(R.randint(1940, 2008), R.randint(1, 12), R.randint(1, 28))
        age = (AS_OF - dob).days / 365.25
        mar = "S" if age < 24 else wpick([("M", .55), ("S", .2), ("D", .1), ("W", .08 if age > 60 else .01), ("P", .04)])[0]
        region = wpick(REGIONS)
        cob = wpick(COUNTRIES); nat = cob if R.random() < .85 else wpick(COUNTRIES)
        parties.append(dict(party_id=f"{7100000001 + i}", g=g, first=R.choice(FM if g == "M" else FF), middle=R.choice(FM if g == "M" else FF),
                            last=R.choice(LAST), dob=dob, mar=mar, region=region, cob=cob, nat=nat, nat2=wpick(COUNTRIES) if R.random() < .08 else None))
    return parties


def phones(party_id):
    """Clean telephone numbers for one party, from their own seeded stream (so adding them leaves every other generated
    value unchanged): a mobile for most, a work number for some, never an 'other' number (scenario S18 plants those)."""
    P = random.Random(f"phone:{party_id}")
    mobile = f"07{P.randint(0, 999999999):09d}" if P.random() < .85 else None
    work = f"0{P.choice('123')}{P.randint(0, 999999999):09d}" if P.random() < .40 else None
    return {"work_phone": work, "mobile_phone": mobile, "other_phone": None}


def baseline_contact(party_id):
    """What CIS holds today: one number, mobile first, then work, with its category. Derived from the party's clean numbers,
    so a mobile that the new source now files as 'other' (scenario S18) is still a MOB number in the baseline."""
    ph = phones(party_id)
    if ph["mobile_phone"]: return {"CONTNBR": ph["mobile_phone"], "CONTYP": "MOB"}
    if ph["work_phone"]: return {"CONTNBR": ph["work_phone"], "CONTYP": "WRK"}
    return {"CONTNBR": None, "CONTYP": None}


def source_rows(R, parties):
    """CLEAN VM source rows: one row per party per table, valid formats, canonical codes.
    Every defect shown in the demo is planted afterwards by a scenario (scenarios/*.toml)."""
    rows = {t: [] for t in SOURCE}
    for p in parties:
        t = "MR" if p["g"] == "M" else ("MRS" if p["mar"] in "MW" else R.choice(["MS", "MISS"]))
        if R.random() < .04: t = "DR"
        rows["personalcustdetails"].append({
            "party_id": p["party_id"], "title": t, "first_name": p["first"], "middle_name": p["middle"], "last_name": p["last"],
            "date_of_birth": p["dob"].isoformat(), "gender": p["g"], "marital_status": p["mar"],
            "national_insurance_number": nin_prefix(R) + f"{R.randint(0, 999999):06d}" + R.choice("ABCD"), **phones(p["party_id"])})
        if R.random() < .88:                                   # not every party has been through IDV (coverage, not a defect)
            rows["ets_idv_sample_file"].append({"party_id": p["party_id"], "decision": R.choices(["PASS", "REFER", "FAIL"], [.86, .11, .03])[0]})
        name = lambda c: c[2][0]                               # canonical English name in the raw (ETS) layer
        rows["prep_cust_details"].append({
            "ets_party_id": f"ETS{3000001 + int(p['party_id']) - 7100000001}", "cdm_party_id": p["party_id"],
            "ets_country_of_birth": name(p["cob"]), "cdm_country_of_birth": p["cob"][0],
            "ets_country_of_nationality_1": name(p["nat"]), "cdm_nationality": p["nat"][0],
            "ets_country_of_nationality_2": name(p["nat2"]) if p["nat2"] else None, "cdm_secondary_nationality": p["nat2"][0] if p["nat2"] else None})
        reg = p["region"]; town = R.choice(reg[3])
        rows["paf_address_cleansed"].append({
            "party_id": p["party_id"], "m-ad-house-no": str(R.randint(1, 220)), "m-ad-bldg-nam": R.choice(["ROSE COURT", "THE MALTINGS", "KINGS HOUSE"]),
            "m-ad-sub-bldg-nam": f"FLAT {R.randint(1, 30)}" if R.random() < .2 else None, "m-ad-town": town,
            "m-ad-county": reg[4] if R.random() < .70 else None,
            "m-ad-local-1": f"{town} {R.choice(['NORTH', 'SOUTH', 'CENTRAL', 'EAST'])}" if R.random() < .55 else None,
            "m-ad-local-2": R.choice(["OLD TOWN", "PARK VIEW", "RIVERSIDE"]) if R.random() < .15 else None, "m-ad-cntry": "GB",
            "m-ad-pc-outer": f"{R.choice(reg[2])}{R.randint(1, 20)}", "m-ad-pc-inner": f"{R.randint(1, 9)}{chr(65 + R.randint(0, 25))}{chr(65 + R.randint(0, 25))}",
            "m-ad-paf-ind": R.choices(["Y", "N"], [.92, .08])[0], "m-ad-dp-sfx": f"{R.randint(1, 9)}{R.choice('ABCDEFGHJ')}" if R.random() < .9 else None,
            "m-ad-po-box": f"PO BOX {R.randint(1, 900)}" if R.random() < .02 else None, "m-ad-bfpo-num": str(R.randint(100, 999)) if R.random() < .005 else None})
    return rows


STREETS = ["HIGH STREET", "STATION ROAD", "CHURCH LANE", "MILL ROAD", "PARK AVENUE", "VICTORIA ROAD", "KINGS ROAD", "QUEENS DRIVE"]


def baseline_rows(R, parties):
    """CLEAN CIS-side snapshots, one row per key. They keep the delivery's *shape* (single LOAD_TIMESTAMP,
    INCIDENTAL_PAN / NAMFST3 / COUNAT unpopulated, indicator flags as empty strings, sparse optional fields);
    repeated rows are planted by scenario S16."""
    rows = {t: [] for t in BASELINE}
    for p in parties:
        if R.random() < .05: continue                                  # not yet a CIS customer
        rows["baseline_ba000"].append({"CUSNBR": p["party_id"], "CUSCAT": R.choices(["R01", "P02", "S03", "X09"], [.80, .15, .035, .015])[0],
                                       "IDCHKSTA": R.choices(["V", "P", "F"], [.9, .07, .03])[0], "INCIDENTAL_PAN": None, "LOAD_TIMESTAMP": "2026-09-23 02:14:00"})
        rows["baseline_ba001"].append({"PARTY_ID": p["party_id"], "DTEBIR": int(p["dob"].strftime("%Y%m%d")), "NAMFST1": p["first"].upper(),
            "NAMFST2": p["middle"].upper() if R.random() < .4 else None, "NAMFST3": None, "NAMFAM1": p["last"].upper(),
            "NAMTTL": "MR" if p["g"] == "M" else "MRS" if p["mar"] in "MW" else "MS", "SEX": p["g"],
            "MRTSTA": ("C" if p["mar"] == "P" else p["mar"]) if R.random() < .25 else None,
            "NINNBR": (nin_prefix(R) + f"{R.randint(0, 999999):06d}" + R.choice("ABCD")) if R.random() < .12 else None,
            "COUBIRISO": p["cob"][0] if R.random() < .55 else None, "COUNAT1": None, "COUNAT2": None,
            "CUSINI": "", "DNPFACIND": "", "DNPINTIND": "", "NOTFAXIND": "", "NOTSMSMKT": "", **baseline_contact(p["party_id"])})
        if R.random() < .10: continue                                  # no address on file
        reg = p["region"]
        rows["baseline_bc001"].append({"PARTY_ID": p["party_id"], "CMNPNTNBR": None, "OUTCDE": f"{R.choice(reg[2])}{R.randint(1, 20)}",
            "INNCDE": f"{R.randint(1, 9)}{chr(65 + R.randint(0, 25))}{chr(65 + R.randint(0, 25))}", "PAFIND": "Y", "ADRBFPNBR": None,
            "ADRBLDNAM": "", "ADRBLDNBR": R.randint(1, 220), "COUISOCDE": "GB", "ADRDPDTHF": None, "ADRTHF": R.choice(STREETS),
            "ADRTWN": R.choice(reg[3]), "SUBBLDNAM": f"FLAT {R.randint(1, 30)}" if R.random() < .2 else None,
            "DVYPNTSFX": f"{R.randint(1, 9)}{R.choice('ABCDEFGHJ')}", "GEOTYPCPP": None,
            "ADRDCT": reg[4] if R.random() < .12 else None, "ADRBOXNBR": None, "ADRDPDDCT": None})
    return rows


def _write(con, schema, table, cols, rows, types=None):
    types = types or {}
    con.execute(f"CREATE TABLE {schema}.{table} ({', '.join(q(c) + ' ' + types.get(c, 'TEXT') for c in cols)})")
    con.executemany(f"INSERT INTO {schema}.{table} VALUES ({','.join('?' * len(cols))})", [[r.get(c) for c in cols] for r in rows])


def build(seed=20261206, scenario_dir=None):
    """Clean base -> plant every scenario through the injector library -> write the three schemas.
    Returns (parties, row counts, manifest). The manifest (ground truth) is also written to out/scenario_manifest.json."""
    import json
    from . import scenarios as sc
    OUT.mkdir(exist_ok=True)
    for p in DBS.values():
        if p.exists(): p.unlink()
    R = random.Random(seed)
    parties = make_parties(R)
    rows = {**source_rows(R, parties), **baseline_rows(R, parties)}
    clean = {t: len(r) for t, r in rows.items()}
    manifest = sc.apply(rows, sc.load(scenario_dir or sc.SCENARIO_DIR), seed)
    (OUT / "scenario_manifest.json").write_text(json.dumps({"seed": seed, "clean_rows": clean, "steps": manifest}, indent=1, default=str))
    con = connect(); (OUT / "source_csv").mkdir(exist_ok=True)
    num = {"DTEBIR": "INTEGER", "ADRBLDNBR": "INTEGER"}
    for t, rs in rows.items():
        cols = SOURCE.get(t) or (BASELINE[t].split() if t in BASELINE else list(rs[0]))
        _write(con, "customer_savings_source", t, cols, rs, num)
        with open(OUT / "source_csv" / f"{t}.csv", "w", newline="") as fh:
            w = csv.writer(fh); w.writerow(cols); w.writerows([[r.get(c) for c in cols] for r in rs])
    for t, cols in TARGET.items(): _write(con, "customer_savings_l2", t, cols.split(), [], num)
    con.execute("CREATE TABLE business_data_profiling.exception_queue (target_table TEXT, source_table TEXT, reason TEXT, action TEXT, rows INTEGER)")
    con.commit(); con.close()
    return parties, {t: len(r) for t, r in rows.items()}, manifest
