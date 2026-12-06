"""Phase 2-3 tests: segmentation inputs at the runbook grains, joint holdings, and the H2 fixture.
Builds the full dataset and derived profiles once (a few seconds)."""
import unittest
from smig import gen, segmentation as seg


class SegmentationInputs(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        seg.build(); cls.con = gen.connect(); seg.build_derived(cls.con); cls.res = seg.validate_inputs(cls.con); cls.derived = seg.validate_derived(cls.con)

    @classmethod
    def tearDownClass(cls): cls.con.close()

    def test_all_input_checks_pass(self):
        self.assertEqual([r for r in self.res if r["status"] != "pass"], [])

    def test_all_derived_checks_pass_or_are_explained(self):
        self.assertEqual([r for r in self.derived if r["status"] == "fail"], [])
        self.assertTrue(all(r.get("why") for r in self.derived if r["status"] == "note"))

    def test_months_between_matches_databricks(self):
        import datetime as dt
        d = dt.date.fromisoformat
        for a, b, want in (("2026-05-31", "2026-11-30", 6), ("2026-05-30", "2026-11-29", 5), ("2026-01-31", "2026-02-28", 1), ("2026-01-15", "2026-02-14", 0)):
            self.assertEqual(seg.months_between(d(a), d(b)), want, (a, b))

    def test_sql_tenure_equals_python_reference(self):
        import datetime as dt
        rows = self.con.execute("SELECT customer_onboard_date, customer_tenure_months FROM business_data_profiling.customer_segmentation_scenario").fetchall()
        self.assertEqual([r for r in rows if seg.months_between(dt.date.fromisoformat(r[0]), seg.AS_OF) != r[1]], [])

    def test_summary_never_shows_small_cells(self):
        self.assertEqual(self.con.execute("SELECT count(*) FROM business_data_profiling.customer_segment_summary WHERE customer_count < 10").fetchone()[0], 0)

    def test_month_end_helper(self):
        import datetime as dt
        self.assertEqual(seg.month_end(dt.date(2026, 11, 30), 9), dt.date(2026, 2, 28))
        self.assertEqual(seg.month_end(dt.date(2026, 11, 30), 11), dt.date(2025, 12, 31))

    def test_deterministic(self):
        a = self.con.execute("SELECT round(sum(current_balance_gbp),2) FROM business_data_profiling.segmentation_account_scenario").fetchone()
        seg.build(); con = gen.connect(); seg.build_derived(con)
        b = con.execute("SELECT round(sum(current_balance_gbp),2) FROM business_data_profiling.segmentation_account_scenario").fetchone(); con.close()
        self.assertEqual(a, b)


if __name__ == "__main__": unittest.main()
