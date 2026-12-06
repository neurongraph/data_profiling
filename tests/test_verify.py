"""Phase 9b: scenario verify passes on the recorded run and fails when any stage is broken."""
import copy, json, unittest
from unittest import mock
from smig import gen, verify as vf, workflow as wf


class Verify(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        if wf.DECISIONS.exists(): wf.DECISIONS.unlink()
        wf.run_all(accept_all=True)
        cls.files = {n: json.loads((gen.OUT / n).read_text()) for n in
                     ("scenario_manifest.json", "signals.json", "mapping_proposed.json", "reconciliation.json")}

    def tampered(self, name, fn):
        docs = copy.deepcopy(self.files); fn(docs[name])
        with mock.patch.object(vf, "_load", lambda n: docs[n]):
            return {r["scenario"]: r for r in vf.verify()["scenarios"]}

    def test_every_scenario_verifies(self):
        doc = vf.verify(); s = doc["summary"]
        self.assertEqual(s["verified"], s["scenarios"]); self.assertEqual(s["scenarios"], 17)
        self.assertEqual(s["detection_rate_injected"], 100.0)
        self.assertTrue(all(len(r["stages"]) == 4 for r in doc["scenarios"]))

    def test_a_missed_signal_fails_detection(self):
        def f(d): next(x for x in d["signals"] if x["scenario"] == "S01")["signal_value"] = 199
        r = self.tampered("signals.json", f)["S01"]
        self.assertFalse(r["verified"]); self.assertFalse(r["stages"]["detected"]["ok"])

    def test_a_wrong_category_fails_mapping(self):
        def f(d):
            m = next(x for x in d["mappings"] if x["target"] == "BA001.DTEBIR"); m["category"], m["flags"] = "Semantic candidate", []
        self.assertFalse(self.tampered("mapping_proposed.json", f)["S04"]["stages"]["mapped"]["ok"])

    def test_a_lost_row_fails_reconcile(self):
        def f(d): next(r for r in d["row_buckets"]["personalcustdetails"]["reasons"] if r["bucket"] == "collapsed")["rows"] -= 1
        self.assertFalse(self.tampered("reconciliation.json", f)["S01"]["stages"]["reconciled"]["ok"])

    def test_an_unexplained_null_fails_accounting(self):
        def f(d): next(v for v in d["value_outcomes"] if v["field"] == "BA001.NINNBR")["reasons"].popitem()
        self.assertFalse(self.tampered("reconciliation.json", f)["S05"]["stages"]["reconciled"]["ok"])

    def test_a_failed_control_fails_a_control_scenario(self):
        def f(d): next(c for c in d["controls"] if c["control"] == "H2 fixture outcomes")["status"] = "fail"
        self.assertFalse(self.tampered("reconciliation.json", f)["S15"]["stages"]["reconciled"]["ok"])

    def test_a_missing_injection_fails(self):
        def f(d): d["steps"] = [s for s in d["steps"] if s["scenario"] != "S11"]
        self.assertFalse(self.tampered("scenario_manifest.json", f)["S11"]["stages"]["injected"]["ok"])

    def test_export_carries_verify_for_the_presenter_only(self):
        rep = json.loads(wf.REPORT_JS.read_text().split("=", 1)[1].rstrip().rstrip(";"))
        self.assertEqual(rep["verify"]["verified"], 17)
        self.assertTrue(all(s["verify"]["verified"] for s in rep["scenarios"]))
        self.assertTrue(all("verify" not in f for f in rep["findings"]))


if __name__ == "__main__": unittest.main()
