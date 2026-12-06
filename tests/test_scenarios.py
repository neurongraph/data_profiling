"""Phase 0 tests: scenario files validate, `check` catches authoring mistakes, and injectors plant
exactly what their manifest says. Run: python -m unittest discover -s tests -v"""
import copy, datetime as dt, random, re, unittest
from collections import Counter
from smig import scenarios as sc, injectors as inj


def clean_rows(n=300, seed=1):
    """Minimal *clean* source rows (no defects) shaped like the VM tables."""
    R = random.Random(seed); rows = {"personalcustdetails": [], "ets_idv_sample_file": [], "prep_cust_details": [], "paf_address_cleansed": []}
    for i in range(n):
        pid = str(7100000001 + i); g = R.choice("MF")
        rows["personalcustdetails"].append({"party_id": pid, "title": "MR" if g == "M" else "MS", "first_name": "ALEX", "middle_name": "SAM", "last_name": "SMITH",
            "date_of_birth": dt.date(R.randint(1950, 2005), R.randint(1, 12), R.randint(1, 28)).isoformat(), "gender": g, "marital_status": R.choice("SMDWP"),
            "national_insurance_number": "AB" + f"{R.randint(0, 999999):06d}" + "C"})
        rows["ets_idv_sample_file"].append({"party_id": pid, "decision": R.choice(["PASS", "REFER", "FAIL"])})
        iso = R.choice(["GB", "IE", "IN"]); name = {"GB": "United Kingdom", "IE": "Ireland", "IN": "India"}[iso]
        rows["prep_cust_details"].append({"ets_party_id": f"ETS{1000000 + i}", "cdm_party_id": pid, "ets_country_of_birth": name, "cdm_country_of_birth": iso,
            "ets_country_of_nationality_1": name, "cdm_nationality": iso, "ets_country_of_nationality_2": None, "cdm_secondary_nationality": None})
        rows["paf_address_cleansed"].append({"party_id": pid, "m-ad-house-no": str(R.randint(1, 200)), "m-ad-bldg-nam": "KINGS HOUSE", "m-ad-sub-bldg-nam": None,
            "m-ad-town": "LEEDS", "m-ad-county": "WEST YORKSHIRE", "m-ad-local-1": None, "m-ad-local-2": None, "m-ad-cntry": "GB",
            "m-ad-pc-outer": f"LS{R.randint(1, 20)}", "m-ad-pc-inner": f"{R.randint(1, 9)}AB", "m-ad-paf-ind": "Y", "m-ad-dp-sfx": "1A",
            "m-ad-po-box": None, "m-ad-bfpo-num": None})
    return rows


def exact_repeat_count(rows):
    c = Counter(tuple(sorted(r.items())) for r in rows)
    return sum(v - 1 for v in c.values())


class StarterCatalogue(unittest.TestCase):
    def setUp(self):
        self.sc = sc.load()

    def test_catalogue_valid(self):
        res = sc.check(self.sc)
        self.assertEqual(len(res), len(self.sc))
        self.assertEqual({k: v for k, v in res.items() if v}, {})

    def test_demo_order_is_contiguous(self):
        self.assertEqual(sorted(s["demo"]["order"] for s in self.sc), list(range(1, len(self.sc) + 1)))


class CheckCatchesMistakes(unittest.TestCase):
    def broken(self, **changes):
        s = copy.deepcopy(next(x for x in sc.load() if x["id"] == "S01"))
        for path, val in changes.items():
            node = s; keys = path.split("__")
            for k in keys[:-1]: node = node[k]
            node[keys[-1]] = val
        return sc.check([s])["S01"]

    def test_unknown_injector(self): self.assertTrue(any("unknown injector" in p for p in self.broken(data__steps=[{"inject": "explode", "table": "customer_savings_source.personalcustdetails", "params": {}}])))
    def test_unknown_column(self): self.assertTrue(any("not in" in p for p in self.broken(data__steps=[{"inject": "missing_key", "rate": .1, "table": "customer_savings_source.personalcustdetails", "params": {"column": "nope"}}])))
    def test_bad_placeholder(self): self.assertTrue(any("placeholder" in p for p in self.broken(insight__text="{made_up}")))
    def test_bad_target(self): self.assertTrue(any("BA000/BA001/BC001" in p for p in self.broken(mapping__targets=["BA001.NOPE"])))
    def test_bad_outcome(self): self.assertTrue(any("reconcile.outcome" in p for p in self.broken(reconcile__outcome="vanished")))
    def test_bad_rate(self): self.assertTrue(any("rate" in p for p in self.broken(data__steps=[{"inject": "exact_repeat_rows", "rate": 5, "table": "customer_savings_source.personalcustdetails", "params": {}}])))
    def test_duplicate_order(self):
        a, b = copy.deepcopy(sc.load()[:2]); b["demo"]["order"] = a["demo"]["order"]
        self.assertTrue(any("already used" in p for p in sc.check([a, b])[b["id"]]))


class Injection(unittest.TestCase):
    def setUp(self):
        self.rows = clean_rows(); self.man = sc.apply(self.rows, sc.load())
        self.by = lambda sid, step=1: next(m for m in self.man if m["scenario"] == sid and m["step"] == step)

    def test_every_step_has_a_manifest_entry(self):
        steps = sum(len(s["data"].get("steps", [])) for s in sc.load())
        self.assertEqual(len(self.man), steps)

    def test_deterministic(self):
        rows2 = clean_rows(); man2 = sc.apply(rows2, sc.load())
        self.assertEqual(self.rows, rows2); self.assertEqual([m["planted"] for m in self.man], [m["planted"] for m in man2])

    def test_repeats_stay_exact_after_value_injectors(self):
        # value injectors run first, so every planted repeat is still a byte-identical copy
        self.assertEqual(exact_repeat_count(self.rows["personalcustdetails"]), self.by("S01")["rows_added"])
        self.assertEqual(exact_repeat_count(self.rows["paf_address_cleansed"]), self.by("S03", 2)["rows_added"])

    def test_conflicts_and_versions_use_distinct_keys(self):
        s01, s02 = set(self.by("S01")["keys"]), set(self.by("S02")["keys"])
        self.assertFalse(s01 & s02)
        self.assertFalse(set(self.by("S03", 1)["keys"]) & set(self.by("S03", 2)["keys"]))

    def test_conflicting_version_differs_only_in_column(self):
        k = self.by("S02")["keys"][0]; rs = [r for r in self.rows["personalcustdetails"] if r["party_id"] == k]
        self.assertEqual(len(rs), 2); diff = {c for c in rs[0] if rs[0][c] != rs[1][c]}
        self.assertEqual(diff, {"marital_status"})

    def test_null_vs_blank_counts(self):
        m = self.by("S09"); col = [r["middle_name"] for r in self.rows["personalcustdetails"][:300]]
        self.assertEqual(col.count(None), m["nulls"]); self.assertEqual(col.count(""), m["blanks"])

    def test_date_masks_parse_back(self):
        m = self.by("S04", 2); fmts = {k: v for k, v in inj.DATE_MASKS.items()}
        vals = [r["date_of_birth"] for r in self.rows["personalcustdetails"][:300]]
        iso = sum(1 for v in vals if v and re.fullmatch(r"\d{4}-\d{2}-\d{2}", v) and v != "1900-01-01")
        self.assertGreaterEqual(iso, m["by_mask"]["yyyy-MM-dd"])
        self.assertEqual(sum(1 for v in vals if v == "1900-01-01"), m["sentinels"])
        self.assertEqual(sum(1 for v in vals if v and v.startswith("31-02-")), m["invalid"])

    def test_orphans_have_no_parent(self):
        parents = {r["party_id"] for r in self.rows["personalcustdetails"]}
        self.assertTrue(all(k not in parents for k in self.by("S10", 3)["keys"]))
        self.assertEqual(len(self.by("S10", 3)["keys"]), 8)

    def test_layer_divergence_keeps_iso_in_cdm(self):
        m = self.by("S08"); self.assertGreater(m["raw_variants"], 0)
        cdm = [r["cdm_country_of_birth"] for r in self.rows["prep_cust_details"]]
        self.assertEqual(cdm.count(None), m["norm_failed"])

    def test_value_set_gap_tables(self):
        self.assertEqual(self.by("S12")["unmapped_labels"], ["Northern Ireland"])
        self.assertEqual(len(self.rows["demo_region_values"]), 10); self.assertEqual(len(self.rows["demo_region_code_map"]), 9)


if __name__ == "__main__": unittest.main()
