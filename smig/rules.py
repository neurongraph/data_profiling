"""Phase 5 - target data dictionary, transformation-rule library and the mapping engine (SPEC §1.3.4, §2.4).

The engine proposes, it never decides: every row goes to the steward gate. For each target field it
  1. scores source candidates by meaning (target dictionary text vs source dictionary text, within the sources
     that feed that target table), excluding ordinal clashes and layer words (ETS / CDM);
  2. classifies the field with the delivery taxonomy, first match wins:
     no candidate -> Open mapping (target-only) / Unmapped;  key field -> Key role decision / Candidate / key review;
     ETS vs CDM tie -> Layer / code review (tie broken on profile validity);  near-tie -> Ambiguous;
     weak match -> Low confidence;  crosswalk -> Code / type mapping;  type change -> Type conversion;  else Semantic candidate;
  3. raises review flags from profile evidence (repeated / conflicting keys, values fixed by the rule);
  4. applies the transformation to the data to measure yield (loaded / transformed / nullified) and confidence.

    python -m smig.rules        # writes out/mapping_proposed.json and out/mapping_spec.csv (reads out/profile.json)
"""
import csv, json, re
from collections import Counter
from . import gen, reference as ref
from .reference import blank, parse_date
from .metadata import MD

# ------------------------------------------------------------------ metadata (metadata/*.yaml, loaded by smig/metadata.py)
SOURCE_DICTIONARY = {t: dict(cols) for t, cols in MD["source_dictionary"].items()}       # reviewed descriptions per source column
KEY_ROLES = {t: list(v) for t, v in MD["key_roles"].items()}                             # tables carrying more than one candidate party key
TARGET_SOURCES = {t: list(d["sources"]) for t, d in MD["lineage_scope"].items()}         # lineage scope from the source/target slide
ANCHOR = {t: d["anchor"] for t, d in MD["lineage_scope"].items()}
# target data dictionary: kind key | business | consent | target_only; transform: a name in TRANSFORMS (None = no rule until a source is agreed)
TARGETS = {t: {f: {"description": d["description"], "type": d.get("type", "STRING"), "kind": d.get("kind", "business"),
                   "transform": d.get("transform", "direct"), "crosswalk": d.get("crosswalk"), "combine": d.get("combine")} for f, d in fields.items()}
           for t, fields in MD["target_dictionary"].items()}
TARGET_CRITERIA = {"MIN_SCORE": 0.35, "CONFIDENT": 0.60, "AMBIGUITY_GAP": 0.25}

# ------------------------------------------------------------------ semantic scoring
STOP = {"customer", "address", "code", "the", "of", "for", "a", "an", "or", "and", "by", "do", "not", "line", "layer", "ets", "raw", "cdm",
        "normalised", "status", "key", "nin"}
ORDINAL = {"first": 1, "1": 1, "second": 2, "2": 2, "middle": 2, "third": 3, "3": 3}


def tokens(text): return {w for w in re.split(r"[^a-z0-9]+", text.lower()) if w and w not in STOP}


def score(target_text, source_text):
    a, b = tokens(target_text), tokens(source_text)
    oa, ob = {ORDINAL[w] for w in a if w in ORDINAL}, {ORDINAL[w] for w in b if w in ORDINAL}
    if oa and ob and oa != ob: return 0.0                                     # "third forename" is never "first forename"
    a, b = {w for w in a if w not in ORDINAL} | ({f"#{x}" for x in oa}), {w for w in b if w not in ORDINAL} | ({f"#{x}" for x in ob})
    if not ob: a = {w for w in a if not w.startswith("#")}
    if not oa: b = {w for w in b if not w.startswith("#")}
    return round(2 * len(a & b) / (len(a) + len(b)), 2) if a and b else 0.0


# ------------------------------------------------------------------ transformation rules: python fn -> (value, outcome, reason) + Databricks SQL
IDV_PROPOSED = {"PASS": "V", "REFER": "P", "FAIL": "F"}                       # proposed only: distribution-matched to baseline IDCHKSTA, semantics unconfirmed
CROSSWALK_MAPS = {**{k: v["map"] for k, v in ref.CROSSWALKS.items()}, "idv_decision": IDV_PROPOSED}


def t_direct(v): return v, "loaded", None


def t_upper(v):
    if blank(v): return v, "loaded", None
    u = str(v).strip().upper()
    return u, ("loaded" if u == v else "transformed"), None


def t_dob(v):
    if v is None: return None, "loaded", None
    if blank(v): return None, "nullified", "blank date"
    if str(v).strip() in ref.SENTINEL_DATES: return None, "nullified", "sentinel date"
    d, mask = parse_date(v)
    if d is None: return None, "nullified", "unparseable date"
    return int(d.strftime("%Y%m%d")), ("loaded" if mask == "yyyy-MM-dd" else "transformed"), None


def t_nin(v):
    if blank(v): return v, "loaded", None
    s = str(v)
    if ref.nin_valid(s): return s, "loaded", None
    c = s.replace(" ", "").upper()
    if ref.nin_valid(c): return c, "transformed", None
    reason = ("masked at source" if "*" in s else "temporary number" if ref.NIN_TEMP_RE.match(s) else
              "disallowed prefix" if s[:2] in ref.NIN_BAD_PREFIX else "fails screening pattern")
    return None, "nullified", reason


def t_crosswalk(name):
    m = CROSSWALK_MAPS[name]
    def f(v):
        if v is None: return None, "loaded", None
        if blank(v): return None, "nullified", "blank code"
        if v not in m: return None, "nullified", f"no agreed target code for '{v}'"
        return m[v], ("loaded" if m[v] == v else "transformed"), None
    return f


def t_iso(v):
    if blank(v): return None, "loaded", None
    if v in ref.ISO_3166_ALPHA2: return v, "loaded", None
    alt = ref.CROSSWALKS["m-ad-cntry"]["map"].get(v)
    return (alt, "transformed", None) if alt else (None, "nullified", "not an ISO 3166 code")


def t_house(v):
    if v is None: return None, "loaded", None
    s = str(v).strip()
    if s == "": return None, "nullified", "blank house number"
    if re.fullmatch(r"[1-9]\d*", s): return int(s), "loaded", None
    if re.fullmatch(r"0\d+", s): return int(s), "transformed", "leading zero dropped by numeric target"
    return None, "nullified", "alphanumeric house number"


def t_pick(target, part):
    """Several category columns -> one value: take the first populated column, in the target's `combine` priority order, whose
    category the crosswalk accepts. part = number (the value itself) or category (its target code). A party whose only values sit
    in categories the target does not accept loads NULL with an exception; nothing is guessed."""
    combine, accepted = list(target["combine"].items()), CROSSWALK_MAPS[target["crosswalk"]]
    def f(vals):
        filled = [(cat, v) for (c, cat), v in zip(combine, vals) if not blank(v)]
        if not filled: return None, "loaded", None
        for cat, v in filled:
            if cat in accepted: return (v, "loaded", None) if part == "number" else (accepted[cat], "transformed", None)
        return None, "nullified", "only " + "/".join(sorted({c for c, _ in filled})) + " number: category not accepted by the target"
    return f


def mobile_recoverable(target, vals):
    """The proposed (not applied) rule: a party with no accepted-category number whose unaccepted number is mobile-shaped."""
    _, o, _ = t_pick(target, "number")(vals)
    return o == "nullified" and any(not blank(v) and ref.VALIDITY["mobile_phone"][1](v) for v in vals)


TRANSFORMS = {  # name: (python, Databricks SQL template with {c} = source column, rule text)
    "direct": (t_direct, "{c}", "Carry the value as is; preserve NULL and blank distinctly."),
    "upper": (t_upper, "upper(trim({c}))", "Trim and upper-case; preserve NULL and blank."),
    "dob_yyyymmdd": (t_dob, """CAST(date_format(
  CASE WHEN d > DATE'2026-11-30' THEN add_months(d, -1200) ELSE d END, 'yyyyMMdd') AS INT)
  -- d = coalesce(try_to_date({c},'yyyy-MM-dd'), try_to_date({c},'dd-MM-yyyy'), try_to_date({c},'MMM-dd-yy'),
  --              try_to_date({c},'yyyyMMdd'), try_to_date({c},'dd/MM/yyyy')), with NULLIF({c}, '1900-01-01')""",
                     "Parse with the declared masks (format-aware), apply the two-digit-year century rule, write yyyyMMdd; "
                     "sentinels and unparseable values load as NULL with an exception, never guessed."),
    "nin": (t_nin, """CASE WHEN upper(replace({c}, ' ', '')) RLIKE '^[A-CEGHJ-PR-TW-Z][A-CEGHJ-NPR-TW-Z][0-9]{{6}}[A-D]$'
          AND substr(upper(replace({c}, ' ', '')), 1, 2) NOT IN ('BG','GB','KN','NK','NT','TN','ZZ')
     THEN upper(replace({c}, ' ', '')) END""",
            "Remove spaces and upper-case; values that still fail screening (masked, temporary, disallowed prefix) load as NULL with an exception."),
    "crosswalk": (None, "m.target_code  -- LEFT JOIN {xw} m ON m.source_code = {c}",
                  "Map through the agreed code lookup; codes with no agreed target value load as NULL with an exception."),
    "idv_status": (t_crosswalk("idv_decision"), "m.target_code  -- LEFT JOIN idv_decision_mapping m ON m.source_code = {c}  (PROPOSED)",
                   "Candidate status mapping only (PASS->V, REFER->P, FAIL->F, matched on value distribution); do not apply until decision semantics are confirmed."),
    "iso_country": (t_iso, "CASE WHEN {c} IN (SELECT iso2 FROM iso_3166) THEN {c} ELSE m.target_code END  -- LEFT JOIN country_mapping m",
                    "Take the evidence-chosen layer; valid ISO 3166 codes load, known spellings map, anything else loads NULL with an exception."),
    "contact_number": (None, "{pick}",
                       "Load one number per customer: the first populated column in priority order whose category the target accepts; "
                       "numbers in other columns are not loaded, and a customer with only an unaccepted category loads NULL with an exception."),
    "contact_type": (None, "{pick}",
                     "Category of the chosen number through the agreed contact_category lookup; NULL with an exception where the customer's "
                     "only number is in a category the target does not accept."),
    "house_number": (t_house, "CASE WHEN {c} RLIKE '^[0-9]+$' THEN CAST({c} AS INT) END",
                     "Cast to INTEGER only where the value is all digits; leading zeros are dropped (flagged); alphanumeric values load NULL with an exception."),
}
_bad = [f"{t}.{f}: transform {d['transform']!r}" for t, fs in TARGETS.items() for f, d in fs.items() if d["transform"] and d["transform"] not in TRANSFORMS]
_bad += [f"{t}.{f}: crosswalk {d['crosswalk']!r}" for t, fs in TARGETS.items() for f, d in fs.items() if d["crosswalk"] and d["crosswalk"] not in CROSSWALK_MAPS]
if _bad: raise SystemExit("metadata/target_dictionary.yaml names rules that do not exist:\n  " + "\n  ".join(_bad))


LOOKUP_TABLES = {"gender": "gender_code_mapping", "marital_status": "marital_status_mapping", "m-ad-cntry": "country_code_mapping"}


def transform_fn(target):
    tr, xw = target["transform"], target["crosswalk"]
    if target.get("combine"): return t_pick(target, "number" if tr == "contact_number" else "category")
    return t_crosswalk(xw) if tr == "crosswalk" else TRANSFORMS[tr][0]


def source_value(target, row, col):
    """What the transform reads: one source column, or the tuple of a combined field's columns in priority order."""
    return tuple(row[c] for c in target["combine"]) if target.get("combine") else row[col]


def sql_for(target, col):
    tr = target["transform"]
    if target.get("combine"):
        acc = CROSSWALK_MAPS[target["crosswalk"]]
        whens = [f"WHEN nullif(trim(`{c}`), '') IS NOT NULL THEN " + (f"`{c}`" if tr == "contact_number" else f"'{acc[cat]}'")
                 for c, cat in target["combine"].items() if cat in acc]
        skipped = ", ".join(f"{c} ({cat})" for c, cat in target["combine"].items() if cat not in acc)
        return "CASE " + "\n     ".join(whens) + f" END  -- not loaded: {skipped}"
    return TRANSFORMS[tr][1].format(c=f"`{col}`", xw=LOOKUP_TABLES.get(target["crosswalk"], ""))


# ------------------------------------------------------------------ engine
def _profile_col(profile, table, col):
    return next(c for c in profile["tables"][table]["columns"] if c["column"] == col)


def _layer_pair(a, b):
    return a["table"] == b["table"] and {a["column"][:4], b["column"][:4]} == {"ets_", "cdm_"}


def propose(con=None, profile=None):
    con = con or gen.connect()
    profile = profile or json.loads((gen.OUT / "profile.json").read_text())
    rows = {t: [dict(zip([d[0] for d in cur.description], r)) for r in cur.fetchall()]
            for t in SOURCE_DICTIONARY for cur in [con.execute(f'SELECT * FROM customer_savings_source."{t}"')]}
    out = []
    for ttable, fields in TARGETS.items():
        uses_key_roles = False
        for tcol, tdef in fields.items():
            cands = sorted(({"table": st, "column": sc, "score": score(tdef["description"], sdesc)}
                            for st in TARGET_SOURCES[ttable] for sc, sdesc in SOURCE_DICTIONARY[st].items()),
                           key=lambda c: (-c["score"], TARGET_SOURCES[ttable].index(c["table"])))
            cands = [c for c in cands if c["score"] >= TARGET_CRITERIA["MIN_SCORE"]]
            m = {"target": f"{ttable}.{tcol}", "target_table": ttable, "target_field": tcol, "description": tdef["description"],
                 "target_type": tdef["type"], "candidates": cands[:4], "source": None, "category": None, "flags": [], "evidence": [],
                 "rule": None, "sql": None, "crosswalk": tdef["crosswalk"], "outcomes": None, "confidence": None, "status": None}
            top = cands[0] if cands else None; second = cands[1] if len(cands) > 1 else None
            if tdef["combine"]:
                m["candidates"] = [{"table": ANCHOR[ttable], "column": c, "score": score(tdef["description"], SOURCE_DICTIONARY[ANCHOR[ttable]][c])}
                                   for c in tdef["combine"]]
                m["source"] = m["candidates"][0]; m["sources"] = list(tdef["combine"])
                m["category"] = "Code / type mapping"; m["rule"] = TRANSFORMS[tdef["transform"]][2]
                m["evidence"].append(f"{len(tdef['combine'])} source columns feed one field (declared in the target dictionary): "
                                     + ", ".join(f"{c} = {cat}" for c, cat in tdef["combine"].items()) + "; the target accepts "
                                     + ", ".join(f"{cat} as {code}" for cat, code in CROSSWALK_MAPS[tdef["crosswalk"]].items()) + ".")
            elif not cands:
                m["category"] = "Open mapping" if tdef["kind"] == "target_only" else "Unmapped"
                m["rule"] = ("Do not invent defaults; obtain an approved source or derivation." if tdef["kind"] == "target_only" else
                             "Leave unresolved; do not infer consent or communication preference from contact-method fields." if tdef["kind"] == "consent" else
                             "Leave unresolved: no source column carries this meaning in the reviewed inventory.")
                m["evidence"].append("No source candidate scored above the threshold in " + ", ".join(TARGET_SOURCES[ttable]) + ".")
            elif tdef["kind"] == "key":
                anchor = next(c for c in cands if c["table"] == ANCHOR[ttable]); m["source"] = anchor
                m["category"] = "Candidate / key review"; m["rule"] = "Candidate direct key mapping; preserve repeated rows and qualify the key before joining."
            elif second and _layer_pair(top, second) and top["score"] == second["score"]:
                validity = {c["column"]: _profile_col(profile, c["table"], c["column"]).get("validity", {}).get("pass_pct", 0) for c in (top, second)}
                chosen = max((top, second), key=lambda c: validity[c["column"]]); other = second if chosen is top else top
                m["source"] = chosen; m["category"] = "Layer / code review"; m["rule"] = TRANSFORMS[tdef["transform"]][2]
                m["evidence"].append(f"Both layers match by name ({top['score']}). Profile settles it: {chosen['column']} is "
                                     f"{validity[chosen['column']]}% valid ISO 3166 codes vs {validity[other['column']]}% for {other['column']}.")
                uses_key_roles = uses_key_roles or chosen["table"] in KEY_ROLES
            elif second and top["score"] - second["score"] < TARGET_CRITERIA["AMBIGUITY_GAP"]:
                m["category"] = "Ambiguous"
                m["rule"] = "Do not choose a source without data-dictionary or SME confirmation."
                m["evidence"].append("Several plausible candidates: " + ", ".join(f"{c['column']} ({c['score']})" for c in cands[:3]) + ".")
            else:
                m["source"] = top
                if top["score"] < TARGET_CRITERIA["CONFIDENT"]: m["category"] = "Low confidence"
                elif tdef["crosswalk"]: m["category"] = "Code / type mapping"
                elif tdef["type"].startswith("INTEGER"): m["category"] = "Type conversion"
                else: m["category"] = "Semantic candidate"
                m["rule"] = TRANSFORMS[tdef["transform"]][2]
                uses_key_roles = uses_key_roles or top["table"] in KEY_ROLES
            out.append(m)
        if uses_key_roles:                                                    # the target table joins a source with two key roles
            for m in out:
                if m["target_table"] == ttable and TARGETS[ttable][m["target_field"]]["kind"] == "key":
                    m["category"] = "Key role decision"
                    m["rule"] = ("Load PARTY_ID from personalcustdetails.party_id and join prep_cust_details on the evidence-chosen key role; "
                                 "never coalesce ETS and CDM keys.")
    for m in out: _measure(m, profile, rows)
    return out


def _measure(m, profile, rows):
    tdef = TARGETS[m["target_table"]][m["target_field"]]
    if m["category"] == "Key role decision":
        g = profile["tables"]["prep_cust_details"]; j = next(x for x in profile["joins"] if x["join"] == "personal_prep_cdm")
        prep = rows["prep_cust_details"]; ets = Counter(r["ets_party_id"] for r in prep if not blank(r["ets_party_id"]))
        m["evidence"].append(f"cdm_party_id matches {j['left_match_pct']}% of personalcustdetails keys ({g['grain']['distinct_keys']} distinct); "
                             f"ets_party_id has {len(ets):,} distinct values, {sum(blank(r['ets_party_id']) for r in prep)} missing and "
                             f"{sum(1 for n in ets.values() if n > 1)} shared by more than one party. Chosen join key: cdm_party_id.")
        m["join_key"] = "prep_cust_details.cdm_party_id"
    src = m["source"]
    if not src: m["status"] = "no_source" if m["category"] in ("Unmapped", "Open mapping") else "needs_decision"; return
    g = profile["tables"][src["table"]]["grain"]; pc = _profile_col(profile, src["table"], src["column"])
    if tdef["kind"] == "key":
        m["evidence"].append(f"{src['table']}: {g['rows']:,} rows / {g['distinct_keys']:,} keys; {g['repeating_keys']} keys repeat "
                             f"({g['exact_repeat_rows']} exact copies, {g['conflicting_keys']} conflicting). Matching key counts do not establish equal grain.")
        if g["repeating_keys"]: m["flags"].append("Candidate / key review")
    if src["column"] in g["conflicting_attributes"]:
        m["flags"].append("Candidate / key review")
        m["evidence"].append(f"{g['conflicting_attributes'][src['column']]} keys carry conflicting {src['column']} values across repeated rows.")
    m["evidence"].append(f"Profile: {pc['populated']:,}/{pc['rows']:,} populated, {pc['nulls']} NULL, {pc['blanks']} blank"
                         + (f"; validity ({pc['validity']['rule']}) {pc['validity']['pass_pct']}%" if "validity" in pc else "") + ".")
    if tdef["transform"]:
        fn = transform_fn(tdef); res = Counter(); reasons = Counter()
        for r in rows[src["table"]]:
            _, o, why = fn(source_value(tdef, r, src["column"])); res[o] += 1
            if why and o == "nullified": reasons[why] += 1
        if tdef["combine"]:
            vals = [source_value(tdef, r, None) for r in rows[src["table"]]]
            multi = sum(1 for v in vals if sum(not blank(x) for x in v) > 1)
            rec = sum(mobile_recoverable(tdef, v) for v in vals)
            m["evidence"].append(f"{multi:,} source rows carry more than one number: one is chosen and the others are not migrated.")
            m["evidence"].append(f"Proposed rule, not applied until the steward approves it: where the only number is in an unaccepted "
                                 f"category and it is UK-mobile-shaped (07 / +447 and 9 digits), load it as MOB. It would recover {rec:,} of "
                                 f"{res['nullified']:,} rows; the other {res['nullified'] - rec:,} stay NULL with an exception.")
            m["proposed_rule"] = {"rule": "unaccepted-only mobile-shaped number -> MOB", "recovers": rec, "of": res["nullified"]}
        m["outcomes"] = {"loaded": res["loaded"], "transformed": res["transformed"], "nullified": res["nullified"], "nullified_reasons": dict(reasons)}
        m["sql"] = sql_for(tdef, src["column"])
        if res["transformed"] and m["category"] != "Code / type mapping": m["flags"].append("Code / type mapping")
        pop = max(1, pc["populated"] if not tdef["combine"] else
                  sum(1 for r in rows[src["table"]] if any(not blank(x) for x in source_value(tdef, r, None))))
        yield_ = min(1.0, (pop - res["nullified"]) / pop)
        conf = round(0.6 * src["score"] + 0.4 * yield_, 2)
        if m["category"] == "Low confidence": conf = min(conf, 0.59)
        m["confidence"] = {"score": conf, "band": "High" if conf >= .8 else "Medium" if conf >= .6 else "Low", "name_score": src["score"], "yield": round(yield_, 3)}
    m["flags"] = sorted(set(m["flags"]) - {m["category"]})
    m["status"] = "needs_decision" if m["category"] in ("Key role decision", "Candidate / key review", "Low confidence") or m["flags"] else "proposed"


# ------------------------------------------------------------------ worked fixtures (SPEC §1.3.5)
def fixtures(con):
    dates = [("2026-01-15", "yyyy-MM-dd"), ("15-01-2026", "dd-MM-yyyy"), ("Jan-15-26", "MMM-dd-yy")]
    strict = sum(ref.strict_iso(v) for v, _ in dates)
    aware = sum(parse_date(v, {m: ref.DATE_MASKS[m]})[0] is not None for v, m in dates)
    vals = [r[0] for r in con.execute("SELECT source_value FROM customer_savings_source.demo_region_values")]
    cmap = dict(con.execute("SELECT source_value, target_code FROM customer_savings_source.demo_region_code_map").fetchall())
    return {"date_formats": {"values": len(dates), "masks": [m for _, m in dates], "strict_pass": strict, "strict_fail": len(dates) - strict,
                             "per_row_mask_pass": aware, "note": "One strict mask passes 1 of 3; declared per-row masks pass 3 of 3."},
            "region_value_set": {"source_values": len(vals), "target_codes": len(set(cmap.values())), "symmetric_difference": len(set(vals) ^ set(cmap.values())),
                                 "mapped": sum(v in cmap for v in vals), "unmapped": [v for v in vals if v not in cmap],
                                 "note": "Labels and codes share no values; only the explicit map connects them, and one label has no code."}}


def run(con=None):
    con = con or gen.connect()
    maps = propose(con)
    from . import scenarios as sc
    tags = {}
    for s in sc.load():
        for t in s.get("mapping", {}).get("targets", []): tags.setdefault(t, []).append(s["id"])
    for m in maps: m["scenarios"] = tags.get(m["target"], [])
    doc = {"provenance": {"data_status": "SIMULATED_SCENARIO", "note": "Candidate lineage from dictionary text and profile evidence; "
                                                                        "a candidate mapping is not a claim of row-level equivalence."},
           "criteria": TARGET_CRITERIA, "mappings": maps, "fixtures": fixtures(con),
           "summary": dict(Counter(m["category"] for m in maps))}
    (gen.OUT / "mapping_proposed.json").write_text(json.dumps(doc, indent=1, default=str))
    with open(gen.OUT / "mapping_spec.csv", "w", newline="") as fh:
        w = csv.writer(fh)
        w.writerow(["target", "source", "category", "flags", "confidence", "status", "rule", "databricks_sql", "scenarios"])
        for m in maps:
            w.writerow([m["target"], f"{m['source']['table']}.{m['source']['column']}" if m["source"] else "", m["category"], "; ".join(m["flags"]),
                        (m["confidence"] or {}).get("band", ""), m["status"], m["rule"], m["sql"] or "", " ".join(m["scenarios"])])
    return doc


if __name__ == "__main__":
    doc = run()
    for m in doc["mappings"]:
        src = f"{m['source']['table'][:12]}.{m['source']['column']}" if m["source"] else "-"
        o = m["outcomes"] or {}
        print(f"{m['target']:18} {m['category']:24} {src:38} {(m['confidence'] or {}).get('band', ''):6} {m['status']:14}"
              f" L{o.get('loaded', '')}/T{o.get('transformed', '')}/N{o.get('nullified', '')}  {', '.join(m['flags'])}")
    print("\n", doc["summary"])
