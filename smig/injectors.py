"""Injector library: the only way demo defects enter the data (SPEC §3.2).

Each injector mutates in-memory rows of one table and returns a manifest entry recording exactly
what it planted (ground truth for `scenario verify`). Injectors run in two phases so results stay
exact: VALUE injectors first (they change cells in place), then ROW injectors (they add rows,
copying already-formatted values, so exact repeats remain exact).

Selection rules
- `unit = "rows"`: `rate` is the share of eligible rows; a cell already changed by an earlier
  injector for the same column is not eligible again.
- `unit = "keys"`: `rate` is the share of eligible distinct keys; a key already used by another
  row injector on the same table is not eligible again.
"""
import datetime as dt

# column holding the business key of each table that row injectors group by
TABLE_KEYS = {"personalcustdetails": "party_id", "ets_idv_sample_file": "party_id", "prep_cust_details": "cdm_party_id",
              "paf_address_cleansed": "party_id", "baseline_ba000": "CUSNBR", "baseline_ba001": "PARTY_ID", "baseline_bc001": "PARTY_ID"}
from .reference import DATE_MASKS                               # the declared masks (metadata/value_sets.yaml): an injector can only plant those
COUNTRY_VARIANTS = {"GB": ["United Kingdom", "UK", "England", "Scotland", "Wales", "GBR"], "IE": ["Ireland", "IRL", "Republic of Ireland"],
                    "IN": ["India", "IND"], "PL": ["Poland", "POL"], "NG": ["Nigeria", "NGA"], "PK": ["Pakistan", "PAK"],
                    "US": ["United States", "USA"], "FR": ["France", "FRA"]}


class Ctx:
    """Shared state across all scenarios of one generation run."""
    def __init__(self, rows):
        self.rows = rows                      # {table: [dict, ...]}
        self.touched_cells = {}               # (table, column) -> set(row index)
        self.touched_keys = {}                # table -> set(key)

    def cells(self, table, col): return self.touched_cells.setdefault((table, col), set())
    def keys(self, table): return self.touched_keys.setdefault(table, set())


def _blank(v): return v is None or (isinstance(v, str) and v.strip() == "")


def _eligible_rows(ctx, table, col, need_value=True):
    done = ctx.cells(table, col)
    return [i for i, r in enumerate(ctx.rows[table]) if i not in done and (not need_value or not _blank(r.get(col)))]


def _pick(R, items, rate=None, count=None):
    items = sorted(items) if items and not isinstance(next(iter(items)), dict) else list(items)
    n = count if count is not None else round(len(items) * rate)
    return R.sample(items, min(n, len(items)))


def _eligible_keys(ctx, table):
    k = TABLE_KEYS[table]; used = ctx.keys(table)
    return sorted({r[k] for r in ctx.rows[table] if not _blank(r.get(k)) and r[k] not in used})


def _first_row_per_key(ctx, table):
    k = TABLE_KEYS[table]; out = {}
    for r in ctx.rows[table]: out.setdefault(r[k], r)
    return out


# ------------------------------------------------------------------ VALUE injectors (phase A)
def null_vs_blank(R, ctx, table, rate, column, null_rate=0.0, blank_rate=0.0):
    idx = _eligible_rows(ctx, table, column)
    R.shuffle(idx); n_null = round(len(idx) * null_rate); n_blank = round(len(idx) * blank_rate)
    for i in idx[:n_null]: ctx.rows[table][i][column] = None
    for i in idx[n_null:n_null + n_blank]: ctx.rows[table][i][column] = ""
    ctx.cells(table, column).update(idx[:n_null + n_blank])
    return {"values_changed": n_null + n_blank, "nulls": n_null, "blanks": n_blank}


def mixed_date_formats(R, ctx, table, rate, column, formats, sentinel=None, sentinel_rate=0.0, invalid_rate=0.0):
    """Re-render ISO dates under several masks; optional sentinel and impossible dates. `rate` is unused (shares come from `formats`)."""
    idx = _eligible_rows(ctx, table, column); R.shuffle(idx)
    counts, pos = {}, 0
    for mask, share in formats.items():
        n = round(len(idx) * share)
        for i in idx[pos:pos + n]:
            d = dt.date.fromisoformat(ctx.rows[table][i][column]); ctx.rows[table][i][column] = d.strftime(DATE_MASKS[mask])
        counts[mask] = n; pos += n
    n_s = round(len(idx) * sentinel_rate); n_i = round(len(idx) * invalid_rate)
    for i in idx[pos:pos + n_s]: ctx.rows[table][i][column] = sentinel
    for i in idx[pos + n_s:pos + n_s + n_i]: ctx.rows[table][i][column] = f"31-02-{ctx.rows[table][i][column][:4]}"
    ctx.cells(table, column).update(idx[:pos + n_s + n_i])
    return {"values_changed": pos + n_s + n_i, "by_mask": counts, "sentinels": n_s, "invalid": n_i,
            "strict_fail_planted": pos - counts.get("yyyy-MM-dd", 0) + n_i}


def code_variants(R, ctx, table, rate, column, variants, add_values=None):
    """Replace canonical codes with variant spellings (`rate` of rows), then inject extra codes (`add_values`: {code: share})."""
    idx = _eligible_rows(ctx, table, column); R.shuffle(idx)
    n = round(len(idx) * rate); changed = 0
    for i in idx[:n]:
        v = ctx.rows[table][i][column]
        if v in variants: ctx.rows[table][i][column] = R.choice(variants[v]); changed += 1
    pos, added = n, {}
    for code, share in (add_values or {}).items():
        k = round(len(idx) * share)
        for i in idx[pos:pos + k]: ctx.rows[table][i][column] = code
        added[code] = k; pos += k
    ctx.cells(table, column).update(idx[:pos])
    return {"values_changed": changed + sum(added.values()), "variants": changed, "added_codes": added}


def invalid_pattern(R, ctx, table, rate, column, kind, prefix="GB"):
    """kind: spaced (NIN 2-2-2-2-1 groups) | bad_prefix | temporary (TN + ddmmyy + sex) | lowercase | strip_space."""
    idx = _pick(R, _eligible_rows(ctx, table, column), rate)
    for i in idx:
        r = ctx.rows[table][i]; v = r[column]
        if kind == "spaced": r[column] = f"{v[:2]} {v[2:4]} {v[4:6]} {v[6:8]} {v[8:]}"
        elif kind == "bad_prefix": r[column] = prefix + v[2:]
        elif kind == "temporary": r[column] = "TN" + f"{R.randint(1, 28):02d}{R.randint(1, 12):02d}{R.randint(40, 99)}" + R.choice("MF")
        elif kind == "lowercase": r[column] = v.lower()
        elif kind == "strip_space": r[column] = v.replace(" ", "")
        else: raise ValueError(f"unknown kind {kind}")
    ctx.cells(table, column).update(idx)
    return {"values_changed": len(idx), "kind": kind}


def masked_values(R, ctx, table, rate, column, keep_start=2, keep_end=3, mask_char="*"):
    idx = _pick(R, _eligible_rows(ctx, table, column), rate)
    for i in idx:
        v = ctx.rows[table][i][column]; ctx.rows[table][i][column] = v[:keep_start] + mask_char * (len(v) - keep_start - keep_end) + v[-keep_end:]
    ctx.cells(table, column).update(idx)
    return {"values_changed": len(idx)}


def missing_key(R, ctx, table, rate, column):
    idx = _pick(R, _eligible_rows(ctx, table, column), rate)
    for i in idx: ctx.rows[table][i][column] = None
    ctx.cells(table, column).update(idx)
    return {"values_changed": len(idx)}


def key_collision(R, ctx, table, rate, column):
    """Give some rows another row's key value (two parties share one ETS id)."""
    elig = _eligible_rows(ctx, table, column); idx = _pick(R, elig, rate)
    donors = [i for i in elig if i not in set(idx)]
    for i in idx: ctx.rows[table][i][column] = ctx.rows[table][R.choice(donors)][column]
    ctx.cells(table, column).update(idx)
    return {"values_changed": len(idx)}


def layer_divergence(R, ctx, table, rate, raw_column, norm_column, norm_fail_rate=0.0, norm_wrong=None, norm_wrong_rate=0.0):
    """Raw (ETS) layer gets free-text spellings of the ISO code held in the normalised (CDM) layer; some CDM values fail or are wrong."""
    idx = _eligible_rows(ctx, table, raw_column); R.shuffle(idx)
    n = round(len(idx) * rate)
    for i in idx[:n]:
        iso = ctx.rows[table][i][norm_column]
        if iso in COUNTRY_VARIANTS: ctx.rows[table][i][raw_column] = R.choice(COUNTRY_VARIANTS[iso])
    nf = round(len(idx) * norm_fail_rate); nw = round(len(idx) * norm_wrong_rate); wrong = 0
    for i in idx[n:n + nf]: ctx.rows[table][i][norm_column] = None
    for i in idx[n + nf:n + nf + nw]:
        v = ctx.rows[table][i][norm_column]
        if norm_wrong and v in norm_wrong: ctx.rows[table][i][norm_column] = norm_wrong[v]; wrong += 1
    ctx.cells(table, raw_column).update(idx[:n]); ctx.cells(table, norm_column).update(idx[n:n + nf + nw])
    return {"values_changed": n + nf + wrong, "raw_variants": n, "norm_failed": nf, "norm_wrong": wrong}


def type_risk(R, ctx, table, rate, column, leading_zero=0.0, alphanumeric=0.0, blank=0.0):
    """Numeric-looking text column gains leading zeros, alphanumeric suffixes and blanks (risky for a numeric target)."""
    idx = _eligible_rows(ctx, table, column); R.shuffle(idx)
    a, b, c = (round(len(idx) * s) for s in (leading_zero, alphanumeric, blank))
    for i in idx[:a]: ctx.rows[table][i][column] = "0" + str(R.randint(1, 9))
    for i in idx[a:a + b]: ctx.rows[table][i][column] = ctx.rows[table][i][column] + R.choice("AB")
    for i in idx[a + b:a + b + c]: ctx.rows[table][i][column] = ""
    ctx.cells(table, column).update(idx[:a + b + c])
    return {"values_changed": a + b + c, "leading_zero": a, "alphanumeric": b, "blank": c}


def value_set_gap(R, ctx, table, rate, source_values, code_map):
    """Reference-data fixture: writes <table> (label -> code) and its value list; labels absent from code_map are the gap."""
    values_table = table.replace("_code_map", "_values")
    ctx.rows[values_table] = [{"source_value": v} for v in source_values]
    ctx.rows[table] = [{"source_value": k, "target_code": v} for k, v in code_map.items()]
    gap = [v for v in source_values if v not in code_map]
    return {"rows_added": len(source_values) + len(code_map), "unmapped_labels": gap, "values_changed": len(gap)}


def category_shift(R, ctx, table, rate, from_column, to_column, require_blank=(), landline_share=0.0):
    """Move a value into another category's column (a mobile recorded as an 'other' number). Eligible rows have `from_column`
    populated and `to_column` and every `require_blank` column empty, so the moved value is the row's only one.
    `landline_share` of the moved values become landline-shaped numbers (01 / 02 and 9 digits)."""
    idx = [i for i in _eligible_rows(ctx, table, from_column) if i not in ctx.cells(table, to_column)
           and _blank(ctx.rows[table][i].get(to_column)) and all(_blank(ctx.rows[table][i].get(c)) for c in require_blank)]
    idx = _pick(R, idx, rate); R.shuffle(idx)
    n_land = round(len(idx) * landline_share)
    for j, i in enumerate(idx):
        r = ctx.rows[table][i]
        r[to_column] = f"0{R.choice('12')}{R.randint(0, 999999999):09d}" if j < n_land else r[from_column]
        r[from_column] = None
    ctx.cells(table, from_column).update(idx); ctx.cells(table, to_column).update(idx)
    return {"values_changed": len(idx), "moved": len(idx), "landline_shaped": n_land, "mobile_shaped": len(idx) - n_land}


# ------------------------------------------------------------------ ROW injectors (phase B)
def conflicting_version(R, ctx, table, rate, column, values):
    """For chosen keys, add a second row identical except `column` takes a different value from `values`."""
    keys = _pick(R, _eligible_keys(ctx, table), rate); first = _first_row_per_key(ctx, table)
    for k in keys:
        r = first[k]; alt = [v for v in values if v != r[column]] or values
        ctx.rows[table].append({**r, column: R.choice(alt)})
    ctx.keys(table).update(keys)
    return {"keys": keys, "rows_added": len(keys)}


def multi_version_no_effective_date(R, ctx, table, rate, vary):
    """For chosen keys, add a second, different row (columns in `vary` borrow values from other rows). No effective dates exist."""
    keys = _pick(R, _eligible_keys(ctx, table), rate); first = _first_row_per_key(ctx, table); pool = ctx.rows[table][:]
    added = 0
    for k in keys:
        new = dict(first[k])
        for c in vary:
            for _ in range(10):
                v = R.choice(pool)[c]
                if v != new[c]: new[c] = v; break
        if new != first[k]: ctx.rows[table].append(new); added += 1
    ctx.keys(table).update(keys)
    return {"keys": keys, "rows_added": added}


def exact_repeat_rows(R, ctx, table, rate, min_copies=1, max_copies=1):
    keys = _pick(R, _eligible_keys(ctx, table), rate); first = _first_row_per_key(ctx, table); added = 0
    for k in keys:
        n = R.randint(min_copies, max_copies); ctx.rows[table] += [dict(first[k]) for _ in range(n)]; added += n
    ctx.keys(table).update(keys)
    return {"keys": keys, "rows_added": added}


def orphan_keys(R, ctx, table, rate, count, key_prefix):
    """Add `count` rows copied from random rows but carrying keys that exist in no parent table."""
    k = TABLE_KEYS[table]; src = R.sample(ctx.rows[table], count); new_keys = []
    for i, r in enumerate(src):
        nk = f"{key_prefix}{R.randint(10 ** (9 - len(key_prefix)), 10 ** (10 - len(key_prefix)) - 1)}"
        new_keys.append(nk); ctx.rows[table].append({**r, k: nk})
    ctx.keys(table).update(new_keys)
    return {"keys": new_keys, "rows_added": count}


# name -> (function, phase, unit, required params, optional params, description)
INJECTORS = {
 "null_vs_blank": (null_vs_blank, "A", "rows", ["column"], ["null_rate", "blank_rate"], "Set a share of values to NULL and a share to empty string"),
 "mixed_date_formats": (mixed_date_formats, "A", "rows", ["column", "formats"], ["sentinel", "sentinel_rate", "invalid_rate"], "Store ISO dates as strings in several masks, plus sentinels and impossible dates"),
 "code_variants": (code_variants, "A", "rows", ["column", "variants"], ["add_values"], "Spell canonical codes several ways and add extra (possibly unmapped) codes"),
 "invalid_pattern": (invalid_pattern, "A", "rows", ["column", "kind"], ["prefix"], "Break a format pattern: spaced, bad_prefix, temporary, lowercase, strip_space"),
 "masked_values": (masked_values, "A", "rows", ["column"], ["keep_start", "keep_end", "mask_char"], "Mask the middle of values at source"),
 "missing_key": (missing_key, "A", "rows", ["column"], [], "Blank out a key column"),
 "key_collision": (key_collision, "A", "rows", ["column"], [], "Make some keys collide with another row's key"),
 "layer_divergence": (layer_divergence, "A", "rows", ["raw_column", "norm_column"], ["norm_fail_rate", "norm_wrong", "norm_wrong_rate"], "Raw layer free text vs normalised ISO layer, with some normalisation failures"),
 "type_risk": (type_risk, "A", "rows", ["column"], ["leading_zero", "alphanumeric", "blank"], "Leading zeros, alphanumeric and blank values in a numeric-looking column"),
 "category_shift": (category_shift, "A", "rows", ["from_column", "to_column"], ["require_blank", "landline_share"], "Move values into another category's column (e.g. a mobile kept as an 'other' number)"),
 "value_set_gap": (value_set_gap, "A", "rows", ["source_values", "code_map"], [], "Reference-data label/code tables with labels that have no code"),
 "conflicting_version": (conflicting_version, "B", "keys", ["column", "values"], [], "Second row for a key that disagrees on one attribute"),
 "multi_version_no_effective_date": (multi_version_no_effective_date, "B", "keys", ["vary"], [], "Second, different row per key with no effective dates"),
 "exact_repeat_rows": (exact_repeat_rows, "B", "keys", [], ["min_copies", "max_copies"], "Exact full-row copies of a key's row"),
 "orphan_keys": (orphan_keys, "B", "keys", ["count", "key_prefix"], [], "Rows whose key has no parent record"),
}
ROW_ORDER = ["conflicting_version", "multi_version_no_effective_date", "exact_repeat_rows", "orphan_keys"]
