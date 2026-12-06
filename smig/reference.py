"""Reference data shared by the profiler (phase 4) and the mapping rules (phase 5): validity rules,
ISO country codes, PII classes and the agreed code crosswalks. Nothing here knows about scenarios."""
import datetime as dt, re

ISO_3166_ALPHA2 = set("""AD AE AF AG AI AL AM AO AQ AR AS AT AU AW AX AZ BA BB BD BE BF BG BH BI BJ BL BM BN BO BQ BR BS BT BV BW BY BZ
CA CC CD CF CG CH CI CK CL CM CN CO CR CU CV CW CX CY CZ DE DJ DK DM DO DZ EC EE EG EH ER ES ET FI FJ FK FM FO FR GA GB GD GE GF GG
GH GI GL GM GN GP GQ GR GS GT GU GW GY HK HM HN HR HT HU ID IE IL IM IN IO IQ IR IS IT JE JM JO JP KE KG KH KI KM KN KP KR KW KY KZ
LA LB LC LI LK LR LS LT LU LV LY MA MC MD ME MF MG MH MK ML MM MN MO MP MQ MR MS MT MU MV MW MX MY MZ NA NC NE NF NG NI NL NO NP NR
NU NZ OM PA PE PF PG PH PK PL PM PN PR PS PT PW PY QA RE RO RS RU RW SA SB SC SD SE SG SH SI SJ SK SL SM SN SO SR SS ST SV SX SY SZ
TC TD TF TG TH TJ TK TL TM TN TO TR TT TV TW TZ UA UG UM US UY UZ VA VC VE VG VI VN VU WF WS YE YT ZA ZM ZW""".split())

DATE_MASKS = {"yyyy-MM-dd": "%Y-%m-%d", "dd-MM-yyyy": "%d-%m-%Y", "MMM-dd-yy": "%b-%d-%y", "yyyyMMdd": "%Y%m%d", "dd/MM/yyyy": "%d/%m/%Y"}
SENTINEL_DATES = {"1900-01-01", "9999-12-31", "0001-01-01"}

# HMRC screening: two prefix letters (D F I Q U V never; O never second), six digits, suffix A-D. Disallowed prefixes are listed.
NIN_RE = re.compile(r"^[A-CEGHJ-PR-TW-Z][A-CEGHJ-NPR-TW-Z]\d{6}[A-D]$")
NIN_BAD_PREFIX = {"BG", "GB", "KN", "NK", "NT", "TN", "ZZ"}
NIN_TEMP_RE = re.compile(r"^TN\d{6}[MF]$")
POSTCODE_OUTER_RE = re.compile(r"^[A-Z]{1,2}\d[A-Z\d]?$")
POSTCODE_INNER_RE = re.compile(r"^\d[A-Z]{2}$")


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


# ---- crosswalks: source value -> target code. A populated source value missing from the map is UNMAPPED.
CROSSWALKS = {
    "gender": {"target": "BA001.SEX", "map": {"M": "M", "Male": "M", "1": "M", "F": "F", "Female": "F", "2": "F", "U": "U"}},
    "marital_status": {"target": "BA001.MRTSTA", "map": {"S": "S", "Single": "S", "M": "M", "Married": "M", "D": "D", "Divorced": "D",
                                                          "W": "W", "Widowed": "W", "P": "C", "Civil Partner": "C"}},
    "m-ad-cntry": {"target": "BC001.COUISOCDE", "map": {"GB": "GB", "UK": "GB", "United Kingdom": "GB", "GBR": "GB"}},
}

# ---- validity screening per column: (description, predicate on a populated value)
VALIDITY = {
    "date_of_birth": ("strict yyyy-MM-dd date", strict_iso),
    "national_insurance_number": ("NIN screening pattern (prefix rules, 6 digits, suffix A-D)", nin_valid),
    "gender": ("code in the agreed gender crosswalk", lambda v: v in CROSSWALKS["gender"]["map"]),
    "marital_status": ("code in the agreed marital-status crosswalk", lambda v: v in CROSSWALKS["marital_status"]["map"]),
    "title": ("known title", lambda v: v in {"MR", "MRS", "MS", "MISS", "DR"}),
    "decision": ("IDV decision PASS / REFER / FAIL", lambda v: v in {"PASS", "REFER", "FAIL"}),
    "cdm_country_of_birth": ("ISO 3166 alpha-2", lambda v: v in ISO_3166_ALPHA2),
    "cdm_nationality": ("ISO 3166 alpha-2", lambda v: v in ISO_3166_ALPHA2),
    "cdm_secondary_nationality": ("ISO 3166 alpha-2", lambda v: v in ISO_3166_ALPHA2),
    "ets_country_of_birth": ("ISO 3166 alpha-2", lambda v: v in ISO_3166_ALPHA2),
    "ets_country_of_nationality_1": ("ISO 3166 alpha-2", lambda v: v in ISO_3166_ALPHA2),
    "ets_country_of_nationality_2": ("ISO 3166 alpha-2", lambda v: v in ISO_3166_ALPHA2),
    "m-ad-cntry": ("ISO 3166 alpha-2 as stored", lambda v: v in ISO_3166_ALPHA2),
    "m-ad-pc-outer": ("postcode outward code (upper case)", lambda v: bool(POSTCODE_OUTER_RE.match(str(v)))),
    "m-ad-pc-inner": ("postcode inward code", lambda v: bool(POSTCODE_INNER_RE.match(str(v)))),
    "m-ad-house-no": ("positive whole number (ADRBLDNBR is numeric)", lambda v: bool(re.fullmatch(r"[1-9]\d*", str(v)))),
    "m-ad-paf-ind": ("PAF indicator Y / N", lambda v: v in {"Y", "N"}),
    "DTEBIR": ("8-digit yyyyMMdd date", lambda v: parse_date(str(v), {"yyyyMMdd": "%Y%m%d"})[0] is not None),
    "SEX": ("target code M / F / U", lambda v: v in {"M", "F", "U"}),
    "MRTSTA": ("target code S / M / D / W / C", lambda v: v in {"S", "M", "D", "W", "C"}),
    "NINNBR": ("NIN screening pattern", nin_valid),
    "COUBIRISO": ("ISO 3166 alpha-2", lambda v: v in ISO_3166_ALPHA2),
    "COUISOCDE": ("ISO 3166 alpha-2", lambda v: v in ISO_3166_ALPHA2),
    "OUTCDE": ("postcode outward code", lambda v: bool(POSTCODE_OUTER_RE.match(str(v)))),
    "INNCDE": ("postcode inward code", lambda v: bool(POSTCODE_INNER_RE.match(str(v)))),
    "PAFIND": ("PAF indicator Y / N", lambda v: v in {"Y", "N"}),
}

# ---- PII classes: values are never shown, only shapes (patterns)
PII = {**{c: "key" for c in ("party_id", "cdm_party_id", "ets_party_id", "CUSNBR", "PARTY_ID")},
       **{c: "name" for c in ("first_name", "middle_name", "last_name", "NAMFST1", "NAMFST2", "NAMFST3", "NAMFAM1")},
       **{c: "dob" for c in ("date_of_birth", "DTEBIR")},
       **{c: "nin" for c in ("national_insurance_number", "NINNBR", "INCIDENTAL_PAN")},
       **{c: "postcode" for c in ("m-ad-pc-outer", "m-ad-pc-inner", "OUTCDE", "INNCDE")},
       **{c: "address" for c in ("m-ad-house-no", "m-ad-bldg-nam", "m-ad-sub-bldg-nam", "m-ad-local-1", "m-ad-local-2", "m-ad-dp-sfx",
                                 "m-ad-po-box", "m-ad-bfpo-num", "ADRBLDNAM", "ADRBLDNBR", "SUBBLDNAM", "ADRTHF", "DVYPNTSFX",
                                 "ADRBOXNBR", "ADRBFPNBR", "CMNPNTNBR")}}

# columns that would make record history assessable (effective dating or load sequencing); birth dates are business dates, not record dates
TEMPORAL_RE = re.compile(r"(effective|valid_from|valid_to|load|timestamp|version|sequence|_seq$|updated|created|as_of)", re.I)
