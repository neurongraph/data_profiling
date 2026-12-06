"""Phase 2 tests: segmentation inputs at the runbook grains, joint holdings, and the H2 fixture.
Builds the full dataset once (a few seconds)."""
import unittest
from smig import gen, segmentation as seg


class SegmentationInputs(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        seg.build(); cls.con = gen.connect(); cls.res = seg.validate_inputs(cls.con)

    @classmethod
    def tearDownClass(cls): cls.con.close()

    def test_all_input_checks_pass(self):
        self.assertEqual([r for r in self.res if r["status"] != "pass"], [])

    def test_month_end_helper(self):
        import datetime as dt
        self.assertEqual(seg.month_end(dt.date(2026, 11, 30), 9), dt.date(2026, 2, 28))
        self.assertEqual(seg.month_end(dt.date(2026, 11, 30), 11), dt.date(2025, 12, 31))

    def test_deterministic(self):
        a = self.con.execute("SELECT round(sum(current_balance_gbp),2) FROM business_data_profiling.segmentation_account_scenario").fetchone()
        seg.build(); con = gen.connect()
        b = con.execute("SELECT round(sum(current_balance_gbp),2) FROM business_data_profiling.segmentation_account_scenario").fetchone(); con.close()
        self.assertEqual(a, b)


if __name__ == "__main__": unittest.main()
