"""Phase 10b - render demo_script.md from docs/demo_script.template.md, the scenario files and report_data.js.

    python -m smig.demo_script            (also run by `python -m smig.workflow export`)

Figures come only from the exported, aggregate-only report, so the script cannot disagree with the page. Only the presenter's
prompt for each finding (demo.prompt) is read from the scenario files. Template syntax: {{a.b}} substitutes a value;
{{#each list}} ... {{/each}} repeats for each item, with {{.field}} for the item's fields. Rendering fails on any unknown name.
"""
import json, pathlib, re
from . import scenarios as sc, reference as ref

ROOT = pathlib.Path(__file__).resolve().parent.parent
TEMPLATE = ROOT / "docs" / "demo_script.template.md"
OUTPUT = ROOT / "demo_script.md"
REPORT_JS = ROOT / "report_data.js"
# page tab key -> (label, run stage the tab needs); tests/validate_ui.js checks these against the page's own TABS
# stages: 0 new, 1 ready (connected, metadata read), 2 profiled, 3 proposed, 4 reviewed, 5 reconciled
TABS = {"setup": ("Setup", 0), "profile": ("Profile", 2), "mapping": ("Mapping & review", 3), "segmentation": ("Segmentation", 2),
        "hypotheses": ("Hypotheses", 3), "reconcile": ("Load & reconcile", 5), "readout": ("Readout", 5), "scenarios": ("Scenario coverage", 2)}
PAST = {"accept": "accepted", "reject": "rejected", "defer": "deferred"}
# cue forms the browser check walks, in order of appearance
CUE = re.compile(r"\*\*([^*]+)\*\* tab|`([^`]+)` (button|checkbox)|`(#[a-z]+(?:/[^`]*)?)`")


def n(v): return f"{v:,}" if isinstance(v, int) else str(v)
def join(xs): xs = list(xs); return ", ".join(xs[:-1]) + " and " + xs[-1] if len(xs) > 1 else "".join(xs)


def load_report(path=REPORT_JS):
    t = path.read_text(); return json.loads(t[t.index("{"):t.rindex("}") + 1])


def context(rep, scenarios):
    st, k, rc = rep["setup"], rep["readout"]["kpis"], rep["reconcile"]
    prompts = {s["id"]: s["demo"]["prompt"] for s in scenarios}
    maps = rep["mapping"]["mappings"]
    findings = []
    for f in sorted(rep["findings"], key=lambda x: x["order"]):
        tab = f["ui"].split("/")[0]
        findings.append({**f, "tab_label": TABS[tab][0], "prompt": prompts[f["scenario"]],
                         "targets": join(f["mapping"].get("targets", [])) or "no target field", "category": f["mapping"].get("category") or "n/a"})
    bad = [f["scenario"] for f in findings if TABS[f["ui"].split("/")[0]][1] > 3]
    if bad: raise ValueError(f"findings {bad} open on a tab that is locked until after the load; move their demo.ui")
    dec = k["decisions"]
    return {
        "schemas": st["schemas"], "prompts": st["prompts"], "kpi": {x: n(v) for x, v in k.items() if not isinstance(v, dict)},
        "n_source": len(st["source"]), "n_meta": len(st["metadata"]), "n_profiled": len(rep["profile"]["tables"]),
        "source": [{"table": t["table"], "rows": n(t["rows"]), "feeds": join(t["feeds"])} for t in st["source"]],
        "baseline": [{"table": t["table"], "rows": n(t["rows"])} for t in st["baseline"]],
        "targets": join(t["table"] for t in st["target"]), "meta": join(m["name"] for m in st["metadata"]),
        "findings": findings,
        "n_mapped": sum(1 for m in maps if m["source"]), "n_nosource": sum(1 for m in maps if not m["source"]),
        "categories": join(f"{c} {v}" for c, v in sorted(k["mappings_by_category"].items(), key=lambda x: -x[1])),
        "decisions": join(f"{v} {PAST[d]}" for d, v in sorted(dec.items())),
        "loaded": join(f"{n(v)} rows into {t}" for t, v in k["target_rows"].items()),
        "buckets": [{"table": t, **{x: n(b[x]) for x in ("source_rows", "loaded", "collapsed", "held", "rejected")}} for t, b in rc["row_buckets"].items()],
        "controls": {x: n(v) for x, v in k["controls"].items()},
        "headline": f"{k['findings']} findings in the source data; every source row accounted for, {rc['summary']['unexplained']} unexplained",
        "hypotheses": [{"id": h["id"], "status_label": h["status_label"], "question": h["question"]} for h in rep["hypotheses"]],
        "verify": {x: n(v) for x, v in rep["verify"].items()},
    }


def _get(ctx, path):
    v = ctx
    for p in path.split("."):
        if not isinstance(v, dict) or p not in v: raise KeyError(f"unknown template name {{{{{path}}}}}")
        v = v[p]
    if isinstance(v, (dict, list)): raise KeyError(f"{{{{{path}}}}} is not a value")
    return str(v)


def render(template, ctx):
    def each(m):
        items = ctx.get(m.group(1))
        if not isinstance(items, list): raise KeyError(f"unknown list {m.group(1)}")
        return "".join(re.sub(r"\{\{\.(\w+)\}\}", lambda f: _get(it, f.group(1)), m.group(2)) for it in items)
    out = re.sub(r"\{\{#each (\w+)\}\}(.*?)\{\{/each\}\}", each, template, flags=re.S)
    out = re.sub(r"\{\{([\w.]+)\}\}", lambda m: _get(ctx, m.group(1)), out)
    if "{{" in out or "}}" in out: raise ValueError("unfilled placeholder in the demo script")
    return out


def cues(text):
    """Ordered cues for the browser walk: ("tab", label) | ("button", label) | ("checkbox", label) | ("link", "#tab/item")."""
    out = []
    for m in CUE.finditer(text):
        if m.group(1): out.append(("tab", m.group(1)))
        elif m.group(2): out.append((m.group(3), m.group(2)))
        else: out.append(("link", m.group(4)))
    return out


def scan_items(text):
    """The script as the PII scan should see prose: the whole text (patterns), every word token, and adjacent token pairs
    (full postcodes, names), so a stored identifier value appearing anywhere in a sentence is caught. The reference sentinel
    dates are published constants named in rule text, not anyone's value (the browser scanner exempts them too)."""
    toks = [t.strip(".") for t in re.findall(r"[\w'@.+-]+", text)]
    toks = [t for t in toks if t not in ref.SENTINEL_DATES]
    return {"text": text, "tokens": toks, "pairs": [f"{a} {b}" for a, b in zip(toks, toks[1:])]}


def build(rep=None, scenarios=None):
    rep = rep or load_report(); scenarios = scenarios or sc.load()
    if rep["run"]["stage"] != "reconciled": raise ValueError("the demo script needs a reconciled run in report_data.js (run-all --accept-all)")
    text = render(TEMPLATE.read_text(), context(rep, scenarios))
    labels = {v[0] for v in TABS.values()}
    unknown = [c for c in cues(text) if (c[0] == "tab" and c[1] not in labels) or (c[0] == "link" and c[1][1:].split("/")[0] not in TABS)]
    if unknown: raise ValueError(f"demo script names unknown tabs or links: {unknown}")
    return text


def run():
    text = build(); OUTPUT.write_text(text); return text


def main():
    text = run(); c = cues(text)
    print(f"wrote {OUTPUT.name}: {sum(1 for x in c if x[0] == 'link')} deep links, {sum(1 for x in c if x[0] != 'link')} tab and control cues")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
