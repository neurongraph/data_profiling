"""The metadata the profiler is given before it reads any data, loaded from metadata/*.yaml (one file per set).

Every module reads these sets from here, so each fact has one home: edit the YAML, not the code. Files are read once,
at import, and checked: a structural problem (wrong type, unknown crosswalk, value set or date mask, a rule with no
check) stops with the file and the entry named. Checks that need code (each target transform exists, each business
rule has an implementation) live next to that code in smig/rules.py and smig/profiling.py.

    python -m smig.metadata        check every file and print what each set holds
"""
import pathlib, re, sys
import yaml

DIR = pathlib.Path(__file__).resolve().parent.parent / "metadata"
NAMES = ["source_dictionary", "target_dictionary", "key_roles", "lineage_scope", "crosswalks", "value_sets", "validity",
         "business_rules", "privacy", "segmentation"]
KINDS = {"key", "business", "consent", "target_only"}
CHECKS = {"date_mask", "nin", "crosswalk", "value_set", "in", "pattern"}
SEVERITIES = {"high", "medium", "low"}
OPS = {"==", "<", "<="}


def path(name): return DIR / f"{name}.yaml"
def rel(name): return f"metadata/{name}.yaml"


def read_all():
    out = {}
    for n in NAMES:
        try: out[n] = yaml.safe_load(path(n).read_text())
        except FileNotFoundError: raise SystemExit(f"metadata: {rel(n)} is missing")
        except yaml.YAMLError as e: raise SystemExit(f"metadata: {rel(n)} is not valid YAML: {e}")
    return out


def problems(md):
    """Structural problems across the files, as '<file>: <entry>: <what>' lines. Empty when everything holds."""
    bad = []
    def need(ok, name, where, what):
        if not ok: bad.append(f"{rel(name)}: {where}: {what}")
    is_str = lambda v: isinstance(v, str) and v != ""
    strs = lambda v: isinstance(v, list) and all(is_str(x) for x in v)
    for n in NAMES: need(isinstance(md.get(n), dict), n, "file", "must be a mapping")
    if bad: return bad
    for t, cols in md["source_dictionary"].items():
        need(isinstance(cols, dict) and all(is_str(c) and is_str(d) for c, d in cols.items()), "source_dictionary", t, "column: description, both text")
    for t, fields in md["target_dictionary"].items():
        for f, d in (fields or {}).items():
            w = f"{t}.{f}"
            if not isinstance(d, dict): need(False, "target_dictionary", w, "must be a mapping"); continue
            need(is_str(d.get("description")), "target_dictionary", w, "description is required text")
            keys = {"description", "type", "kind", "transform", "crosswalk", "combine"}
            need(set(d) <= keys, "target_dictionary", w, f"unknown keys {sorted(set(d) - keys)}")
            need("combine" not in d or (isinstance(d["combine"], dict) and len(d["combine"]) > 1 and all(is_str(a) and is_str(b) for a, b in d["combine"].items())),
                 "target_dictionary", w, "combine must map two or more source columns to a category")
            need(d.get("kind", "business") in KINDS, "target_dictionary", w, f"kind must be one of {sorted(KINDS)}")
            need(d.get("transform", "direct") is None or is_str(d.get("transform", "direct")), "target_dictionary", w, "transform must be a name or null")
    for t, keys in md["key_roles"].items(): need(strs(keys) and len(keys) > 1, "key_roles", t, "a list of two or more candidate key columns")
    for t, d in md["lineage_scope"].items():
        need(isinstance(d, dict) and strs(d.get("sources")) and d.get("anchor") in (d.get("sources") or []), "lineage_scope", t,
             "needs sources (a list of tables) and an anchor that is one of them")
        need(t in md["target_dictionary"], "lineage_scope", t, "is not a table in target_dictionary.yaml")
    for t in md["target_dictionary"]: need(t in md["lineage_scope"], "lineage_scope", t, "target table has no lineage scope")
    for k, d in md["crosswalks"].items():
        ok = isinstance(d, dict) and is_str(d.get("target")) and isinstance(d.get("map"), dict)
        need(ok and all(is_str(a) and is_str(b) for a, b in d["map"].items()), "crosswalks", k,
             "needs target and a map of source value -> target code, all text (quote codes such as '1' or 'NO')")
    vs = md["value_sets"]
    need(strs(vs.get("iso_3166_alpha2")) and all(re.fullmatch(r"[A-Z]{2}", c) for c in vs.get("iso_3166_alpha2") or []), "value_sets", "iso_3166_alpha2",
         "a list of two-letter codes (quote 'NO')")
    need(isinstance(vs.get("date_masks"), dict) and all(is_str(a) and is_str(b) and "%" in b for a, b in vs["date_masks"].items()), "value_sets", "date_masks",
         "mask name -> strptime format, both text")
    need(strs(vs.get("sentinel_dates")), "value_sets", "sentinel_dates", "a list of quoted dates")
    nin = vs.get("nin") or {}
    need(is_str(nin.get("pattern")) and is_str(nin.get("temporary_pattern")) and strs(nin.get("bad_prefixes")), "value_sets", "nin",
         "needs pattern, temporary_pattern and bad_prefixes")
    for c, r in md["validity"].items():
        if not isinstance(r, dict): need(False, "validity", c, "must be a mapping"); continue
        checks = set(r) & CHECKS
        need(is_str(r.get("description")), "validity", c, "description is required text")
        need(len(checks) == 1 and set(r) == checks | {"description"}, "validity", c, f"needs exactly one check of {sorted(CHECKS)}")
        if "date_mask" in r: need(r["date_mask"] in (vs.get("date_masks") or {}), "validity", c, f"date mask {r['date_mask']!r} is not in value_sets.yaml")
        if "crosswalk" in r: need(r["crosswalk"] in md["crosswalks"], "validity", c, f"crosswalk {r['crosswalk']!r} is not in crosswalks.yaml")
        if "value_set" in r: need(r["value_set"] == "iso_3166_alpha2", "validity", c, "value_set must name a list in value_sets.yaml (iso_3166_alpha2)")
        if "in" in r: need(strs(r["in"]), "validity", c, "in must be a list of text codes (quote 'Y', 'N', 'NO')")
        if "nin" in r: need(r["nin"] is True, "validity", c, "nin must be true")
        if "pattern" in r:
            try: re.compile(r["pattern"])
            except (re.error, TypeError) as e: need(False, "validity", c, f"pattern does not compile: {e}")
    for k, r in md["business_rules"].items():
        need(re.fullmatch(r"C\d{2}", str(k)) is not None, "business_rules", k, "ids look like C01")
        need(isinstance(r, dict) and is_str(r.get("rule")) and is_str(r.get("table")) and is_str(r.get("column"))
             and r.get("severity") in SEVERITIES and isinstance(r.get("review"), bool), "business_rules", k,
             f"needs rule, table, column, severity ({'/'.join(sorted(SEVERITIES))}) and review (true/false)")
    seen = {}
    for k, cols in md["privacy"].items():
        need(strs(cols), "privacy", k, "a list of column names")
        for c in cols or []:
            need(c not in seen, "privacy", c, f"is in both {seen.get(c)} and {k}"); seen[c] = k
    seg = md["segmentation"]
    need(strs(seg.get("dimensions")), "segmentation", "dimensions", "a list of band column names")
    for b, ladder in (seg.get("bands") or {}).items():
        ok = isinstance(ladder, list) and len(ladder) >= 2 and all(isinstance(s, list) and s and is_str(s[0]) for s in ladder)
        ok = ok and all(len(s) == 3 and s[1] in OPS and isinstance(s[2], (int, float)) and not isinstance(s[2], bool) for s in ladder[:-1]) and len(ladder[-1]) == 1
        need(ok, "segmentation", b, "steps are [label, op, number] with op ==, < or <=, and the last step is [label]")
    return bad


def load():
    md = read_all(); bad = problems(md)
    if bad: raise SystemExit("metadata problems:\n  " + "\n  ".join(bad))
    return md


MD = load()                                                       # read once at import; every module uses these


def changed_on_disk():
    """True when the files no longer hold what this process loaded (a long-running server must restart to pick them up)."""
    return read_all() != MD


def band(name, x):
    """The label of measure x on the named threshold ladder in segmentation.yaml."""
    for step in MD["segmentation"]["bands"][name]:
        if len(step) == 1: return step[0]
        label, op, bound = step
        if (op == "==" and x == bound) or (op == "<" and x < bound) or (op == "<=" and x <= bound): return label


def main():
    md = load()
    for n in NAMES:
        d = md[n]
        size = (sum(len(v) for v in d.values()) if n in ("source_dictionary", "target_dictionary", "privacy") else
                len(d.get("iso_3166_alpha2", [])) if n == "value_sets" else len(d.get("dimensions", [])) if n == "segmentation" else len(d))
        print(f"ok  {rel(n):34} {size} entries")
    return 0


if __name__ == "__main__": sys.exit(main())
