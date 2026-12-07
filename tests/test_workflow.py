"""Phase 7 tests: the steward gate, the load buckets, reconciliation with 0 unexplained, and an aggregate-only export
that the PII scan would refuse if an identifier slipped in."""
import copy, hashlib, json, unittest
from smig import gen, workflow as wf


def report():
    txt = wf.REPORT_JS.read_text()
    return json.loads(txt[txt.index("=") + 1:].rstrip().rstrip(";"))


class Gate(unittest.TestCase):
    def test_plain_run_all_stops_at_the_gate(self):
        if wf.DECISIONS.exists(): wf.DECISIONS.unlink()
        self.assertEqual(wf.run_all(accept_all=False), wf.GATE_EXIT)
        self.assertIsNone(wf.step_load())                                   # load refuses while decisions are pending
        self.assertEqual(wf.run_state()["stage"], "proposed")               # regenerating clears the previous run's load and reconcile

    def test_single_decision_and_lapse(self):
        if wf.DECISIONS.exists(): wf.DECISIONS.unlink()
        wf.run_all(accept_all=False)
        n = len(wf.gate_status()[0])
        wf.record("BA001.SEX", "accept", "tester", "ok")
        self.assertEqual(len(wf.gate_status()[0]), n - 1)
        d = json.loads(wf.DECISIONS.read_text()); d["decisions"]["BA001.SEX"]["fingerprint"] = "other.column|Code / type mapping"
        wf.DECISIONS.write_text(json.dumps(d))
        self.assertEqual(len(wf.gate_status()[0]), n)                       # a decision lapses when the proposal changes


class FullRun(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        if wf.DECISIONS.exists(): wf.DECISIONS.unlink()
        cls.rc = wf.run_all(accept_all=True)
        cls.rec = json.loads((gen.OUT / "reconciliation.json").read_text()); cls.rep = report()

    def test_finishes_with_zero_unexplained(self):
        self.assertEqual(self.rc, 0); self.assertEqual(self.rec["summary"]["unexplained"], 0)
        self.assertEqual([c for c in self.rec["controls"] if c["status"] == "explained" and not c["explanation"]], [])

    def test_parallel_run_covers_contact_fields(self):
        pr_ = {p["field"]: p for p in self.rec["parallel_run"]}
        nulled = next(v for v in self.rec["value_outcomes"] if v["field"] == "BA001.CONTNBR")["nullified"]
        for f in ("CONTNBR", "CONTYP"):
            self.assertEqual(pr_[f]["agree"], pr_[f]["compared"], f)             # every number the migration loads matches CIS
            self.assertGreater(pr_[f]["migrated_null_baseline_has_value"], 0, f)  # S18: CIS holds a number the migration leaves empty
            self.assertLessEqual(pr_[f]["migrated_null_baseline_has_value"], nulled, f)
            self.assertIn("category the target does not accept", pr_[f]["explanation"])

    def test_row_identity_per_source_table(self):
        for t, b in self.rec["row_buckets"].items():
            self.assertEqual(b["source_rows"], b["loaded"] + b["collapsed"] + b["held"] + b["rejected"], t)

    def test_buckets_reflect_the_scenarios(self):
        b = self.rec["row_buckets"]
        self.assertEqual(b["personalcustdetails"]["collapsed"], 200)              # S01
        self.assertEqual(b["ets_idv_sample_file"]["rejected"], 8)                 # S10 orphans
        self.assertTrue(any(r["reason"].startswith("conflicting versions: marital_status") for r in b["personalcustdetails"]["reasons"]))  # S02

    def test_low_confidence_is_deferred_not_loaded(self):
        v = next(x for x in self.rec["value_outcomes"] if x["field"] == "BA000.IDCHKSTA")
        self.assertEqual(v["unmapped"], self.rec["target_rows"]["BA000"])

    def test_exception_queue_holds_counts_only(self):
        con = gen.connect()
        cols = [d[1] for d in con.execute("PRAGMA business_data_profiling.table_info(exception_queue)")]
        self.assertEqual(cols, ["target_table", "source_table", "reason", "action", "rows"]); con.close()

    def test_export_sections_and_suppression(self):
        self.assertEqual(set(self.rep), {"meta", "setup", "run", "readout", "profile", "findings", "mapping", "segmentation", "hypotheses", "status_labels", "reconcile", "scenarios", "verify"})
        self.assertEqual(self.rep["run"]["stage"], "reconciled")
        cross = self.rep["segmentation"]["cross_dimension"]
        self.assertEqual(len(self.rep["segmentation"]["combinations"]), 8)
        for c in cross:
            if c["suppressed"]: self.assertIsNone(c["entity_count"]); self.assertIsNone(c["mean_metric_value"])
            else: self.assertGreaterEqual(c["entity_count"], 10)
        for d in self.rep["segmentation"]["dimensions"].values():
            for b in d: self.assertTrue(b["count"] is None or b["count"] == 0 or b["count"] >= 10)

    def test_export_is_clean_and_the_scan_bites(self):
        con = gen.connect(); ids = wf._identifiers(con)
        party = con.execute("SELECT party_id FROM customer_savings_source.personalcustdetails LIMIT 1").fetchone()[0]
        nin = con.execute("SELECT national_insurance_number FROM customer_savings_source.personalcustdetails WHERE national_insurance_number LIKE '_________' LIMIT 1").fetchone()[0]
        con.close()
        self.assertEqual(wf.pii_scan(self.rep, ids), [])
        for leak in (party, nin, "LS12 3AB", "1961-04-02"):
            bad = copy.deepcopy(self.rep); bad["readout"]["checks"].append({"note": leak})
            self.assertTrue(wf.pii_scan(bad, ids), leak)
        bad = copy.deepcopy(self.rep); bad["profile"]["tables"]["personalcustdetails"]["columns"][8]["patterns"][0]["pattern"] = nin
        self.assertTrue(wf.pii_scan(bad, ids))                                   # a real value in a pattern field is still caught

    def test_export_is_deterministic(self):
        h = hashlib.sha256(wf.REPORT_JS.read_bytes()).hexdigest()
        wf.step_export()
        self.assertEqual(hashlib.sha256(wf.REPORT_JS.read_bytes()).hexdigest(), h)

    def test_setup_lists_schemas_and_metadata(self):
        s = self.rep["setup"]
        self.assertEqual([t["table"] for t in s["target"]], ["BA000", "BA001", "BC001"])
        self.assertEqual(sum(len(t["fields"]) for t in s["target"]), 43)
        self.assertEqual(len(s["source"]), 4); self.assertEqual(len(s["baseline"]), 3)
        ids = {m["id"] for m in s["metadata"]}
        self.assertTrue({"source_dictionary", "target_dictionary", "key_roles", "crosswalks", "business_rules"} <= ids)
        self.assertEqual(next(m for m in s["metadata"] if m["id"] == "business_rules")["count"], 18)
        self.assertEqual(set(s["prompts"]), {"connect", "profile", "review", "load"})

    def test_report_written(self):
        md = (gen.OUT / "report.md").read_text()
        self.assertIn("0 unexplained", md); self.assertIn("## Decision asks", md)


if __name__ == "__main__": unittest.main()
