"""Phase 6 tests: H1-H6 carry honest status labels, agree with their scenarios' figures, and suppress small cells."""
import unittest
from smig import gen, segmentation as seg, profiling as pr, hypotheses as hy, scenarios as sc


class Hypotheses(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        seg.build(); cls.con = gen.connect(); seg.build_derived(cls.con)
        _, _, sigs = pr.run(cls.con); cls.sig = {s["scenario"]: s for s in sigs["signals"]}
        cls.doc = hy.run(cls.con); cls.h = {h["id"]: h for h in cls.doc["hypotheses"]}

    @classmethod
    def tearDownClass(cls): cls.con.close()

    def test_six_with_known_labels(self):
        self.assertEqual(list(self.h), ["H1", "H2", "H3", "H4", "H5", "H6"])
        for h in self.h.values(): self.assertIn(h["status_label"], sc.STATUS_LABELS)

    def test_tagged_scenarios_share_the_status(self):
        by = {s["id"]: s for s in sc.load()}
        for h in self.h.values():
            for sid in h["scenarios"]: self.assertEqual(by[sid]["status_label"], h["status_label"], f"{h['id']} {sid}")

    def test_h1_h4_agree_with_s14(self):
        v = self.sig["S14"]["subjects"][0]["values"]
        self.assertEqual(self.h["H1"]["figures"]["savings_uplift"], v["savings_uplift"])
        self.assertEqual(self.h["H4"]["figures"]["mortgage_uplift"], v["mortgage_uplift"])
        self.assertEqual((self.h["H1"]["figures"]["relationship_rows"], self.h["H1"]["figures"]["joint_accounts"]), (1800, 200))
        self.assertEqual(self.h["H4"]["figures"]["joint_mortgage_relationships"], 2 * self.h["H4"]["figures"]["joint_mortgages"])

    def test_h2_fixture(self):
        f = self.h["H2"]["figures"]
        self.assertEqual((f["match"], f["residual"], f["incomplete"]), (5, 1, 1))
        self.assertEqual([c["outcome"] for c in f["fixture"]].count("incomplete"), 1)
        self.assertIsNone(next(c for c in f["fixture"] if c["outcome"] == "incomplete")["residual"])

    def test_h3_suppresses_small_cells(self):
        for row in self.h["H3"]["figures"]["product_status"].values():
            for n in row.values(): self.assertTrue(n == 0 or n == "<10" or n >= 10, n)

    def test_h5_h6_from_profile(self):
        f5, f6 = self.h["H5"]["figures"], self.h["H6"]["figures"]
        self.assertGreater(f5["personal_address_raw_pairs"], f5["personal_address_key_pairs"])
        self.assertEqual(f6["address_distinct_records"], f6["address_rows"] - f6["address_exact_repeats"])
        self.assertEqual(f6["effective_dates_present"], "no")

    def test_statements_are_filled(self):
        for h in self.h.values(): self.assertNotIn("{", h["statement"]); self.assertTrue(h["source_note"] and h["next_step"])


if __name__ == "__main__": unittest.main()
