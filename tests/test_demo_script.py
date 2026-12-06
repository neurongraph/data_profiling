"""Phase 10b: demo_script.md is rendered from the scenarios and the export, is current, fully filled, and agrees with report_data.js."""
import copy, re, unittest
from smig import demo_script as ds, scenarios as sc, workflow as wf, gen, segmentation as seg


class DemoScript(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        seg.build()                                                     # the PII scan reads identifiers from the generated databases
        cls.rep = ds.load_report(); cls.scen = sc.load(); cls.text = ds.build(cls.rep, cls.scen)

    def test_committed_script_is_current(self):
        self.assertEqual(ds.OUTPUT.read_text(), self.text, "demo_script.md is stale: run python -m smig.workflow export")

    def test_no_unfilled_placeholders(self):
        self.assertNotIn("{{", self.text); self.assertNotIn("}}", self.text)
        self.assertNotRegex(self.text, r"\{[a-z_]+\}")                 # insight placeholders all filled by the profiler

    def test_findings_in_demo_order_with_figures_from_the_export(self):
        titles = re.findall(r"^### (\d+)\. (.+)$", self.text, re.M)
        want = [(str(s["demo"]["order"]), s["title"]) for s in sorted(self.scen, key=lambda s: s["demo"]["order"])]
        self.assertEqual(titles, want)
        for f in self.rep["findings"]:
            for part in (f["insight"], f["decision_ask"], "`#" + f["ui"] + "`"): self.assertIn(part, self.text, f["scenario"])
        for s in self.scen: self.assertIn(s["demo"]["prompt"], self.text)

    def test_flow_order_setup_run_findings_review_load(self):
        heads = re.findall(r"^## (\d)\.", self.text, re.M)
        self.assertEqual(heads, ["0", "1", "2", "3", "4", "5", "6", "7"])
        pos = [self.text.index(x) for x in ("`Connect & read metadata` button", "`Run profiling` button", "### 1.", "`Accept remaining (demo)` button", "`Load & reconcile` button", "`Open the readout` button", "`Reset the demo` button")]
        self.assertEqual(pos, sorted(pos))

    def test_headline_and_controls_match_the_export(self):
        k, rc = self.rep["readout"]["kpis"], self.rep["reconcile"]["summary"]
        self.assertIn(f"{k['findings']} findings in the source data; every source row accounted for, {rc['unexplained']} unexplained", self.text)
        self.assertIn(f"{rc['controls']} controls: {rc['pass']} pass, {rc['explained']} explained, **{rc['unexplained']} unexplained**", self.text)
        for t, b in self.rep["reconcile"]["row_buckets"].items():
            self.assertIn(f"{t}: {b['source_rows']:,} rows = {b['loaded']:,} loaded + {b['collapsed']:,} collapsed + {b['held']:,} held + {b['rejected']:,} rejected", self.text)

    def test_cues_name_known_tabs_and_links(self):
        cues = ds.cues(self.text); labels = {v[0] for v in ds.TABS.values()}
        self.assertEqual(sum(1 for c in cues if c[0] == "link"), len(self.rep["findings"]))
        for kind, v in cues:
            if kind == "tab": self.assertIn(v, labels)
            if kind == "link": self.assertIn(v[1:].split("/")[0], ds.TABS)

    def test_unknown_template_name_and_unreconciled_run_are_refused(self):
        with self.assertRaises(KeyError): ds.render("{{nope}}", {})
        rep = copy.deepcopy(self.rep); rep["run"]["stage"] = "proposed"
        with self.assertRaises(ValueError): ds.build(rep, self.scen)
        rep = copy.deepcopy(self.rep); rep["findings"][0]["ui"] = "readout"
        with self.assertRaises(ValueError): ds.build(rep, self.scen)

    def test_passes_the_pii_scan(self):
        con = gen.connect(); ids = wf._identifiers(con); con.close()
        self.assertEqual(wf.pii_scan({"demo_script": ds.scan_items(self.text)}, ids), [])
        for v in (sorted(i for i in ids if " " in i)[:1] + sorted(i for i in ids if i.isdigit())[:1]):   # the scan bites, mid-sentence
            self.assertTrue(wf.pii_scan({"demo_script": ds.scan_items(self.text.replace("Say:", f"Say: see {v}, ", 1))}, ids), "missed a value")


if __name__ == "__main__": unittest.main()
