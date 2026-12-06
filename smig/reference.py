"""Reference data shared by the profiler (phase 4) and the mapping rules (phase 5): validity rules,
ISO country codes, PII classes and the agreed code crosswalks, loaded from metadata/*.yaml (smig/metadata.py).
Nothing here knows about scenarios."""
import datetime as dt, re
from .metadata import MD

_VS = MD["value_sets"]
ISO_3166_ALPHA2 = set(_VS["iso_3166_alpha2"])
DATE_MASKS = dict(_VS["date_masks"])                            # the one list of declared masks: parsing and the injectors both use it
SENTINEL_DATES = set(_VS["sentinel_dates"])

# HMRC screening: two prefix letters (D F I Q U V never; O never second), six digits, suffix A-D. Disallowed prefixes are listed.
NIN_RE = re.compile(_VS["nin"]["pattern"])
NIN_BAD_PREFIX = set(_VS["nin"]["bad_prefixes"])
NIN_TEMP_RE = re.compile(_VS["nin"]["temporary_pattern"])


def blank(v): return v is None or (isinstance(v, str) and v.strip() == "")


AS_OF = dt.date(2026, 11, 30)


def parse_date(v, masks=DATE_MASKS):
    """Return (date, mask) for the first mask that parses v, else (None, None).
    Two-digit years (MMM-dd-yy) use a birth-date century rule: a result after the as-of date moves back 100 years
    (Python's default pivot reads '55' as 2055)."""
    if blank(v): return None, None
    s = str(v).strip()
    for name, fmt in masks.items():
        try: d = dt.datetime.strptime(s, fmt).date()
        except ValueError: continue
        if "%y" in fmt and d > AS_OF: d = d.replace(year=d.year - 100)
        return d, name
    return None, None


def strict_iso(v):
    return parse_date(v, {"yyyy-MM-dd": "%Y-%m-%d"})[0] is not None


def nin_valid(v):
    s = str(v)
    return bool(NIN_RE.match(s)) and s[:2] not in NIN_BAD_PREFIX


# ---- crosswalks: source value -> target code. A populated source value missing from the map is UNMAPPED. (metadata/crosswalks.yaml)
CROSSWALKS = {k: {"target": v["target"], "map": dict(v["map"])} for k, v in MD["crosswalks"].items()}


# ---- validity screening per column: (description, predicate on a populated value). (metadata/validity.yaml)
def _check(rule):
    if "date_mask" in rule: m = rule["date_mask"]; return lambda v: parse_date(v, {m: DATE_MASKS[m]})[0] is not None
    if "nin" in rule: return nin_valid
    if "crosswalk" in rule: codes = CROSSWALKS[rule["crosswalk"]]["map"]; return lambda v: v in codes
    if "value_set" in rule: codes = set(_VS[rule["value_set"]]); return lambda v: v in codes
    if "in" in rule: codes = set(rule["in"]); return lambda v: v in codes
    pat = re.compile(rule["pattern"]); return lambda v: bool(pat.fullmatch(str(v)))


VALIDITY = {c: (r["description"], _check(r)) for c, r in MD["validity"].items()}

# ---- PII classes: values are never shown, only shapes (patterns). (metadata/privacy.yaml)
PII = {c: k for k, cols in MD["privacy"].items() for c in cols}

# columns that would make record history assessable (effective dating or load sequencing); birth dates are business dates, not record dates
TEMPORAL_RE = re.compile(r"(effective|valid_from|valid_to|load|timestamp|version|sequence|_seq$|updated|created|as_of)", re.I)
