"""Step 1 - simulated FDMP-style source data (VM-aligned customer_savings_source) and the empty
CIS-aligned target (customer_savings_l2). Every value is synthetic and seeded; defects are planted
deliberately to mirror the patterns found in the delivery profile (repeated keys, exact repeats,
NULL vs blank, mixed date strings, ETS/CDM key and layer differences, address versions)."""
import random, sqlite3, csv, datetime as dt, pathlib

AS_OF = dt.date(2026, 11, 30)
N_PARTY = 1000
OUT = pathlib.Path("out")
DBS = {"customer_savings_source": OUT / "customer_savings_source.db",
       "customer_savings_l2": OUT / "customer_savings_l2.db",
       "business_data_profiling": OUT / "business_data_profiling.db"}

SOURCE = {
 "ets_idv_sample_file": ["party_id", "decision"],
 "personalcustdetails": ["party_id", "title", "first_name", "middle_name", "last_name", "date_of_birth", "gender", "marital_status", "national_insurance_number"],
 "prep_cust_details": ["ets_party_id", "cdm_party_id", "ets_country_of_birth", "cdm_country_of_birth", "ets_country_of_nationality_1", "cdm_nationality",
                       "ets_country_of_nationality_2", "cdm_secondary_nationality"],
 "paf_address_cleansed": ["party_id", "m-ad-house-no", "m-ad-bldg-nam", "m-ad-sub-bldg-nam", "m-ad-town", "m-ad-county", "m-ad-local-1", "m-ad-local-2",
                          "m-ad-cntry", "m-ad-pc-outer", "m-ad-pc-inner", "m-ad-paf-ind", "m-ad-dp-sfx", "m-ad-po-box", "m-ad-bfpo-num"]}
BASELINE = {  # CIS-shaped snapshots of the existing target-side data (origin customer_savings_dbt)
 "baseline_ba000": "CUSNBR CUSCAT IDCHKSTA INCIDENTAL_PAN LOAD_TIMESTAMP",
 "baseline_ba001": "PARTY_ID DTEBIR NAMFST1 NAMFST2 NAMFST3 NAMFAM1 NAMTTL SEX MRTSTA NINNBR COUBIRISO COUNAT1 COUNAT2 CUSINI DNPFACIND DNPINTIND NOTFAXIND NOTSMSMKT",
 "baseline_bc001": "PARTY_ID CMNPNTNBR OUTCDE INNCDE PAFIND ADRBFPNBR ADRBLDNAM ADRBLDNBR COUISOCDE ADRDPDTHF ADRTHF ADRTWN SUBBLDNAM DVYPNTSFX GEOTYPCPP ADRDCT ADRBOXNBR ADRDPDDCT"}
TARGET = {
 "BA000": "CUSNBR CUSCAT IDCHKSTA INCIDENTAL_PAN LOAD_TIMESTAMP",
 "BA001": "PARTY_ID DTEBIR NAMFST1 NAMFST2 NAMFST3 NAMFAM1 NAMTTL SEX MRTSTA NINNBR COUBIRISO COUNAT1 COUNAT2 CUSINI DNPFACIND DNPINTIND NOTFAXIND NOTSMSMKT",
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


def source_rows(R, parties):
    rows = {t: [] for t in SOURCE}
    # personalcustdetails ---------------------------------------------------------------------
    for p in parties:
        r = R.random(); d = p["dob"]
        dob = (d.isoformat() if r < .60 else d.strftime("%d-%m-%Y") if r < .80 else d.strftime("%b-%d-%y") if r < .88 else d.strftime("%Y%m%d") if r < .95
               else None if r < .97 else "1900-01-01" if r < .98 else "" if r < .99 else f"31-02-{d.year}")
        r = R.random()
        gcode = {"M": ("M", "Male", "1"), "F": ("F", "Female", "2")}[p["g"]]
        gender = gcode[0] if r < .45 else gcode[1] if r < .75 else gcode[2] if r < .88 else "U" if r < .92 else "X" if r < .94 else None if r < .97 else ""
        words = {"S": "Single", "M": "Married", "D": "Divorced", "W": "Widowed", "P": "Civil Partner"}
        r = R.random()
        mar = p["mar"] if r < .50 else words[p["mar"]] if r < .75 else "Separated" if r < .77 else None
        t = "MR" if p["g"] == "M" else ("MRS" if p["mar"] in "MW" else R.choice(["MS", "MISS"]))
        if R.random() < .04: t = "DR"
        r = R.random()
        title = t if r < .60 else t.title() if r < .80 else t.lower() + "." if r < .85 else None if r < .95 else ""
        r = R.random()
        middle = None if r < .55 else "" if r < .61 else p["middle"]
        r = R.random()
        if r < .15: nin = None
        else:
            core = R.choice(NIN_A) + R.choice(NIN_B) + f"{R.randint(0, 999999):06d}"; suf = R.choice("ABCD"); r2 = R.random()
            nin = (core + suf if r2 < .70 else f"{core[:2]} {core[2:4]} {core[4:6]} {core[6:]} {suf}" if r2 < .85 else core[:2] + "****" + core[6:] + suf if r2 < .95
                   else "GB" + core[2:] + suf if r2 < .98 else "TN" + d.strftime("%d%m%y") + p["g"])
        rec = {"party_id": p["party_id"], "title": title, "first_name": p["first"], "middle_name": middle, "last_name": p["last"], "date_of_birth": dob,
               "gender": gender, "marital_status": mar, "national_insurance_number": nin}
        rows["personalcustdetails"].append(rec)
        if R.random() < .09: rows["personalcustdetails"] += [dict(rec) for _ in range(R.randint(1, 3))]          # exact repeats
        elif R.random() < .012: rows["personalcustdetails"].append({**rec, "marital_status": "Married" if mar != "Married" else "Single"})  # conflicting version
    # ets_idv_sample_file -------------------------------------------------------------------
    for p in parties:
        if R.random() < .12: continue
        dec = R.choices(["PASS", "REFER", "FAIL", "", None], [.80, .10, .03, .04, .03])[0]
        rows["ets_idv_sample_file"].append({"party_id": p["party_id"], "decision": dec})
        if R.random() < .05: rows["ets_idv_sample_file"].append({"party_id": p["party_id"], "decision": R.choice(["PASS", "REFER", "FAIL"])})
    for _ in range(8): rows["ets_idv_sample_file"].append({"party_id": f"{7200000000 + R.randint(1, 99999)}", "decision": "PASS"})
    # prep_cust_details ---------------------------------------------------------------------
    ets_ids = []
    for p in parties:
        if R.random() < .01: continue
        ets = None if R.random() < .03 else (R.choice(ets_ids) if ets_ids and R.random() < .01 else f"ETS{R.randint(1000000, 9999999)}")
        if ets: ets_ids.append(ets)
        def ets_val(c): r = R.random(); return None if r < .02 else "" if r < .03 else R.choice(c[2])
        def cdm_val(c, raw):
            if raw in (None, "") or raw == "Republic of Ireland": return None
            return "UK" if (c[0] == "GB" and R.random() < .01) else c[0]
        e_cob = ets_val(p["cob"]); e_nat = ets_val(p["nat"]); e_nat2 = R.choice(p["nat2"][2]) if p["nat2"] else None
        rec = {"ets_party_id": ets, "cdm_party_id": p["party_id"], "ets_country_of_birth": e_cob, "cdm_country_of_birth": cdm_val(p["cob"], e_cob),
               "ets_country_of_nationality_1": e_nat, "cdm_nationality": cdm_val(p["nat"], e_nat),
               "ets_country_of_nationality_2": e_nat2, "cdm_secondary_nationality": p["nat2"][0] if p["nat2"] else None}
        rows["prep_cust_details"].append(rec)
        if R.random() < .02: rows["prep_cust_details"].append(dict(rec))
    # paf_address_cleansed ------------------------------------------------------------------
    def address(p):
        reg = p["region"]; area = R.choice(reg[2]); r = R.random()
        hn = str(R.randint(1, 220))
        hn = ("0" + str(R.randint(1, 9))) if r < .03 else (hn + R.choice("AB")) if r < .08 else "" if r < .12 else hn
        out = f"{area}{R.randint(1, 20)}"; out = out.lower() if R.random() < .04 else out
        r = R.random()
        cntry = "GB" if r < .60 else "UK" if r < .80 else "United Kingdom" if r < .92 else "GBR" if r < .97 else None
        town = R.choice(reg[3]); town = town.title() if R.random() < .04 else town
        return {"party_id": p["party_id"], "m-ad-house-no": hn, "m-ad-bldg-nam": "" if R.random() < .88 else R.choice(["ROSE COURT", "THE MALTINGS", "KINGS HOUSE"]),
                "m-ad-sub-bldg-nam": None if R.random() < .80 else f"FLAT {R.randint(1, 30)}", "m-ad-town": town,
                "m-ad-county": reg[4] if R.random() < .70 else None, "m-ad-local-1": f"{town.upper()} {R.choice(['NORTH', 'SOUTH', 'CENTRAL', 'EAST'])}" if R.random() < .55 else None,
                "m-ad-local-2": R.choice(["OLD TOWN", "PARK VIEW", "RIVERSIDE"]) if R.random() < .15 else None, "m-ad-cntry": cntry, "m-ad-pc-outer": out,
                "m-ad-pc-inner": None if R.random() < .02 else f"{R.randint(1, 9)}{chr(65 + R.randint(0, 25))}{chr(65 + R.randint(0, 25))}",
                "m-ad-paf-ind": R.choices(["Y", "N", ""], [.85, .08, .07])[0], "m-ad-dp-sfx": None if R.random() < .10 else f"{R.randint(1, 9)}{R.choice('ABCDEFGHJ')}",
                "m-ad-po-box": f"PO BOX {R.randint(1, 900)}" if R.random() < .02 else None, "m-ad-bfpo-num": str(R.randint(100, 999)) if R.random() < .005 else None}
    for p in parties:
        a = address(p); rows["paf_address_cleansed"].append(a)
        if R.random() < .12: rows["paf_address_cleansed"].append(address(p))       # second version, no effective dates
        if R.random() < .06: rows["paf_address_cleansed"].append(dict(a))          # exact repeat load
    for _ in range(10):
        a = address(R.choice(parties)); a["party_id"] = f"{7300000000 + R.randint(1, 99999)}"; rows["paf_address_cleansed"].append(a)
    return rows


STREETS = ["HIGH STREET", "STATION ROAD", "CHURCH LANE", "MILL ROAD", "PARK AVENUE", "VICTORIA ROAD", "KINGS ROAD", "QUEENS DRIVE"]


def baseline_rows(R, parties):
    """Existing CIS-side snapshots: repeated keys, all-NULL / all-blank columns, exact address repeats."""
    rows = {t: [] for t in BASELINE}
    for p in parties:
        if R.random() < .05: continue                                  # not yet a CIS customer
        cat = R.choices(["R01", "P02", "S03", "X09"], [.80, .15, .035, .015])[0]
        ba000 = {"CUSNBR": p["party_id"], "CUSCAT": cat, "IDCHKSTA": R.choices(["V", "P", "F"], [.9, .07, .03])[0],
                 "INCIDENTAL_PAN": None, "LOAD_TIMESTAMP": "2026-09-23 02:14:00"}
        rows["baseline_ba000"] += [dict(ba000) for _ in range(1 + (R.randint(1, 2) if R.random() < .3 else 0))]
        mar = p["mar"] if R.random() < .97 else R.choice("SMDW")       # baseline slightly stale
        ba001 = {"PARTY_ID": p["party_id"], "DTEBIR": int(p["dob"].strftime("%Y%m%d")), "NAMFST1": p["first"].upper(),
                 "NAMFST2": p["middle"].upper() if R.random() < .4 else None, "NAMFST3": None, "NAMFAM1": p["last"].upper(),
                 "NAMTTL": ("MR" if p["g"] == "M" else "MRS" if p["mar"] in "MW" else "MS"), "SEX": p["g"] if R.random() < .98 else "U",
                 "MRTSTA": (mar if mar != "P" else "C") if R.random() < .25 else None,
                 "NINNBR": (R.choice(NIN_A) + R.choice(NIN_B) + f"{R.randint(0, 999999):06d}" + R.choice("ABCD")) if R.random() < .12 else None,
                 "COUBIRISO": p["cob"][0] if R.random() < .55 else None, "COUNAT1": None, "COUNAT2": None,
                 "CUSINI": "", "DNPFACIND": "", "DNPINTIND": "", "NOTFAXIND": "", "NOTSMSMKT": ""}
        rows["baseline_ba001"] += [dict(ba001) for _ in range(1 + (R.randint(1, 4) if R.random() < .4 else 0))]
        if R.random() < .10: continue                                  # no address on file
        reg = p["region"]
        def bc():
            return {"PARTY_ID": p["party_id"], "CMNPNTNBR": None, "OUTCDE": f"{R.choice(reg[2])}{R.randint(1, 20)}",
                    "INNCDE": f"{R.randint(1, 9)}{chr(65 + R.randint(0, 25))}{chr(65 + R.randint(0, 25))}", "PAFIND": "Y", "ADRBFPNBR": None,
                    "ADRBLDNAM": "", "ADRBLDNBR": R.randint(1, 220), "COUISOCDE": "GB", "ADRDPDTHF": None, "ADRTHF": R.choice(STREETS),
                    "ADRTWN": R.choice(reg[3]), "SUBBLDNAM": f"FLAT {R.randint(1, 30)}" if R.random() < .2 else None,
                    "DVYPNTSFX": f"{R.randint(1, 9)}{R.choice('ABCDEFGHJ')}", "GEOTYPCPP": None,
                    "ADRDCT": reg[4] if R.random() < .12 else None, "ADRBOXNBR": None, "ADRDPDDCT": None}
        a = bc(); rows["baseline_bc001"].append(a)
        if R.random() < .25: rows["baseline_bc001"].append(dict(a))
        if R.random() < .10: rows["baseline_bc001"].append(bc())
    return rows


def build(seed=20261206):
    OUT.mkdir(exist_ok=True)
    for p in DBS.values():
        if p.exists(): p.unlink()
    R = random.Random(seed)
    parties = make_parties(R); rows = source_rows(R, parties); base = baseline_rows(R, parties)
    con = connect()
    for t, cols in SOURCE.items():
        con.execute(f"CREATE TABLE customer_savings_source.{t} ({', '.join(q(c) + ' TEXT' for c in cols)})")
        con.executemany(f"INSERT INTO customer_savings_source.{t} VALUES ({','.join('?' * len(cols))})", [[r[c] for c in cols] for r in rows[t]])
        (OUT / "source_csv").mkdir(exist_ok=True)
        with open(OUT / "source_csv" / f"{t}.csv", "w", newline="") as fh:
            w = csv.writer(fh); w.writerow(cols); w.writerows([[r[c] for c in cols] for r in rows[t]])
    for t, cols in BASELINE.items():
        cl = cols.split()
        con.execute(f"CREATE TABLE customer_savings_source.{t} ({', '.join(c + (' INTEGER' if c in ('DTEBIR', 'ADRBLDNBR') else ' TEXT') for c in cl)})")
        con.executemany(f"INSERT INTO customer_savings_source.{t} VALUES ({','.join('?' * len(cl))})", [[r[c] for c in cl] for r in base[t]])
    for t, cols in TARGET.items():
        con.execute(f"CREATE TABLE customer_savings_l2.{t} ({', '.join(c + (' INTEGER' if c in ('DTEBIR', 'ADRBLDNBR') else ' TEXT') for c in cols.split())})")
    con.execute("CREATE TABLE business_data_profiling.exception_queue (target_table TEXT, source_table TEXT, reason TEXT, action TEXT, rows INTEGER)")
    con.commit()
    con.commit(); con.close()
    return parties, {**{t: len(r) for t, r in rows.items()}, **{t: len(r) for t, r in base.items()}}
