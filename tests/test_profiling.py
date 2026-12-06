"""Phase 4 tests: the profiler surfaces every scenario from the data alone, insight text fills completely,
grain counts agree with what was planted, and no identifier value reaches the profiling outputs."""
import json, random, unittest
from smig import gen, segmentation as seg, profiling as pr, reference as ref, scenarios as sc


class Profiling(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        _, _, cls.manifest = seg.build(); cls.con = gen.connect(); seg.build_derived(cls.con)
        cls.prof, cls.chks, cls.sigs = pr.run(cls.con)
        cls.by = {s["scenario"]: s for s in cls.sigs["signals"]}
        cls.planted = staticmethod(lambda sid, step=1: next(m for m in cls.manifest if m["scenario"] == sid and m["step"] == step))

    @classmethod
    def tearDownClass(cls): cls.con.close()

    def test_every_scenario_detected_and_filled(self):
        self.assertEqual(len(self.by), len(sc.load()))
        self.assertEqual([s["scenario"] for s in self.sigs["signals"] if not s["detected"]], [])
        self.assertEqual({s["scenario"]: s["unfilled"] for s in self.sigs["signals"] if s["unfilled"]}, {})

    def test_grain_counts_equal_planted(self):
        g = self.prof["tables"]
        self.assertEqual(g["personalcustdetails"]["grain"]["exact_repeat_rows"], self.planted("S01")["rows_added"])
        self.assertEqual(g["personalcustdetails"]["grain"]["conflicting_keys"], self.planted("S02")["rows_added"])
        self.assertEqual(g["paf_address_cleansed"]["grain"]["conflicting_keys"], len(self.planted("S03", 1)["keys"]))
        self.assertEqual(g["paf_address_cleansed"]["grain"]["exact_repeat_rows"], self.planted("S03", 2)["rows_added"])
        for step, t in ((1, "baseline_ba000"), (2, "baseline_ba001"), (3, "baseline_bc001")):
            self.assertEqual(g[t]["grain"]["exact_repeat_rows"], self.planted("S16", step)["rows_added"], t)

    def test_nin_categories_cover_every_value(self):
        v = self.by["S05"]["subjects"][0]["values"]
        self.assertEqual(v["pattern_pass"] + v["spaced"] + v["masked"] + v["invalid_prefix"] + v["temporary"], v["nonnull"])

    def test_layer_tiebreak_picks_cdm(self):
        self.assertTrue(self.by["S08"]["subjects"][0]["values"]["chosen_column"].startswith("cdm_"))

    def test_freshness_has_no_effective_dates(self):
        self.assertFalse(self.prof["tables"]["paf_address_cleansed"]["freshness"]["history_assessable"])
        self.assertIn("One load timestamp", self.prof["tables"]["baseline_ba000"]["freshness"]["verdict"])

    def test_pii_columns_show_shapes_only(self):
        for t in self.prof["tables"].values():
            for c in t["columns"]:
                if c["pii"]: self.assertNotIn("top_values", c, c["column"])

    def test_no_identifier_values_in_outputs(self):
        _, rows = pr.Profiler(self.con).rows("personalcustdetails")
        ids = {str(r[c]) for r in rows for c in ("party_id", "national_insurance_number", "first_name", "last_name", "date_of_birth")
               if not ref.blank(r[c]) and len(str(r[c])) >= 4}
        for name in ("profile", "checks", "signals"):
            strings = set()
            def walk(o):
                if isinstance(o, dict): [walk(v) for v in o.values()]
                elif isinstance(o, list): [walk(v) for v in o]
                elif isinstance(o, str): strings.add(o)
            walk(json.loads((gen.OUT / f"{name}.json").read_text()))
            self.assertEqual(strings & ids, set(), name)

    def test_runbook_bc001_fan_out_is_explained(self):
        b = self.prof["baseline_checks"]["BC001_to_BA001"]
        self.assertGreater(b["address_rows"], b["bc001_rows"]); self.assertIn("note", b)

    def test_checks_have_counts_not_keys(self):
        for c in self.chks["checks"]:
            self.assertEqual(set(c), {"id", "rule", "table", "column", "severity", "count", "denominator", "status"})


class Reference(unittest.TestCase):
    def test_two_digit_year_century_rule(self):
        self.assertEqual(str(ref.parse_date("Mar-12-55")[0]), "1955-03-12")
        self.assertEqual(str(ref.parse_date("Mar-12-05")[0]), "2005-03-12")

    def test_clean_base_nins_are_valid(self):
        R = random.Random(3); rows = gen.source_rows(R, gen.make_parties(R))
        self.assertTrue(all(ref.nin_valid(r["national_insurance_number"]) for r in rows["personalcustdetails"]))


if __name__ == "__main__": unittest.main()
