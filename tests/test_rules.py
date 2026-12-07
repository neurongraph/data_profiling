"""Phase 5 tests: the mapping engine reproduces the delivery taxonomy from dictionary text and profile evidence,
agrees with every scenario's lineage category, and its transformation rules return the right outcomes."""
import json, unittest
from smig import gen, segmentation as seg, profiling as pr, rules, scenarios as sc

EXPECTED = {  # delivery lineage table, field by field
    "BA000.CUSNBR": "Candidate / key review", "BA000.CUSCAT": "Open mapping", "BA000.IDCHKSTA": "Low confidence",
    "BA000.INCIDENTAL_PAN": "Open mapping", "BA000.LOAD_TIMESTAMP": "Open mapping",
    "BA001.PARTY_ID": "Key role decision", "BA001.DTEBIR": "Type conversion", "BA001.NAMFST1": "Semantic candidate",
    "BA001.NAMFST2": "Semantic candidate", "BA001.NAMFST3": "Unmapped", "BA001.NAMFAM1": "Semantic candidate", "BA001.NAMTTL": "Semantic candidate",
    "BA001.SEX": "Code / type mapping", "BA001.MRTSTA": "Code / type mapping", "BA001.NINNBR": "Semantic candidate",
    "BA001.COUBIRISO": "Layer / code review", "BA001.COUNAT1": "Layer / code review", "BA001.COUNAT2": "Layer / code review",
    "BA001.CUSINI": "Open mapping", **{f"BA001.{f}": "Unmapped" for f in ("DNPFACIND", "DNPINTIND", "NOTFAXIND", "NOTSMSMKT")},
    "BA001.CONTNBR": "Code / type mapping", "BA001.CONTYP": "Code / type mapping",
    "BC001.PARTY_ID": "Candidate / key review", "BC001.CMNPNTNBR": "Unmapped", "BC001.OUTCDE": "Semantic candidate", "BC001.INNCDE": "Semantic candidate",
    "BC001.PAFIND": "Semantic candidate", "BC001.ADRBFPNBR": "Semantic candidate", "BC001.ADRBLDNAM": "Semantic candidate",
    "BC001.ADRBLDNBR": "Type conversion", "BC001.COUISOCDE": "Code / type mapping", "BC001.ADRDPDTHF": "Unmapped", "BC001.ADRTHF": "Unmapped",
    "BC001.ADRTWN": "Semantic candidate", "BC001.SUBBLDNAM": "Semantic candidate", "BC001.DVYPNTSFX": "Semantic candidate",
    "BC001.GEOTYPCPP": "Unmapped", "BC001.ADRDCT": "Ambiguous", "BC001.ADRBOXNBR": "Semantic candidate", "BC001.ADRDPDDCT": "Ambiguous"}


class Engine(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        seg.build(); cls.con = gen.connect(); seg.build_derived(cls.con); pr.run(cls.con)
        cls.doc = rules.run(cls.con); cls.by = {m["target"]: m for m in cls.doc["mappings"]}

    @classmethod
    def tearDownClass(cls): cls.con.close()

    def test_covers_every_target_field(self):
        self.assertEqual(set(self.by), set(sc.TARGET_FIELDS))

    def test_categories_match_delivery(self):
        self.assertEqual({t: m["category"] for t, m in self.by.items()}, EXPECTED)

    def test_scenario_category_is_raised_on_each_target(self):
        for s in sc.load():
            for t in s.get("mapping", {}).get("targets", []):
                m = self.by[t]
                self.assertIn(s["mapping"]["category"], [m["category"]] + m["flags"], f"{s['id']} {t}")
                self.assertIn(s["id"], m["scenarios"])

    def test_layer_tiebreak_chooses_cdm_on_evidence(self):
        for t in ("BA001.COUBIRISO", "BA001.COUNAT1", "BA001.COUNAT2"):
            self.assertTrue(self.by[t]["source"]["column"].startswith("cdm_"), t)
            self.assertIn("Profile settles it", " ".join(self.by[t]["evidence"]))

    def test_key_role_decision_never_coalesces(self):
        m = self.by["BA001.PARTY_ID"]
        self.assertEqual(m["join_key"], "prep_cust_details.cdm_party_id"); self.assertIn("never coalesce", m["rule"])

    def test_no_source_means_no_rule_sql(self):
        for m in self.doc["mappings"]:
            if m["category"] in ("Unmapped", "Open mapping", "Ambiguous"):
                self.assertIsNone(m["source"]); self.assertIsNone(m["sql"])

    def test_outcomes_account_for_every_source_row(self):
        for m in self.doc["mappings"]:
            if m["outcomes"]:
                rows = len(pr.Profiler(self.con).rows(m["source"]["table"])[1])
                self.assertEqual(m["outcomes"]["loaded"] + m["outcomes"]["transformed"] + m["outcomes"]["nullified"], rows, m["target"])

    def test_nin_nullified_reasons(self):
        r = self.by["BA001.NINNBR"]["outcomes"]["nullified_reasons"]
        self.assertEqual(set(r), {"masked at source", "temporary number", "disallowed prefix"})

    def test_sql_templates_render(self):
        for m in self.doc["mappings"]:
            if m["sql"]: self.assertNotIn("{", m["sql"].replace("{6}", ""), m["target"])

    def test_fixtures(self):
        f = self.doc["fixtures"]
        self.assertEqual((f["date_formats"]["strict_pass"], f["date_formats"]["per_row_mask_pass"]), (1, 3))
        self.assertEqual(f["region_value_set"]["unmapped"], ["Northern Ireland"])

    def test_contact_pick(self):
        num, typ = rules.TARGETS["BA001"]["CONTNBR"], rules.TARGETS["BA001"]["CONTYP"]
        cases = {  # (mobile, work, other) -> (number outcome, category)
            ("07123456789", "02012345678", None): ("07123456789", "MOB"),
            (None, "02012345678", "07999999999"): ("02012345678", "WRK"),
            ("", None, None): (None, None),
            (None, None, "07999999999"): (None, None)}
        for vals, (n, c) in cases.items():
            self.assertEqual((rules.transform_fn(num)(vals)[0], rules.transform_fn(typ)(vals)[0]), (n, c), vals)
        self.assertEqual(rules.transform_fn(num)((None, None, "07999999999"))[1], "nullified")
        self.assertTrue(rules.mobile_recoverable(num, (None, None, "07999999999")))
        self.assertFalse(rules.mobile_recoverable(num, (None, None, "01632960000")))
        self.assertFalse(rules.mobile_recoverable(num, ("07123456789", None, "07999999999")))
        m = self.by["BA001.CONTNBR"]
        self.assertEqual(m["sources"], ["mobile_phone", "work_phone", "other_phone"])
        self.assertLessEqual(m["proposed_rule"]["recovers"], m["proposed_rule"]["of"])
        self.assertNotIn("other_phone", m["sql"].split("--")[0])

    def test_phone_descriptions_do_not_map_consent_fields(self):
        for f in ("DNPFACIND", "DNPINTIND", "NOTFAXIND", "NOTSMSMKT"): self.assertIsNone(self.by[f"BA001.{f}"]["source"])

    def test_spec_csv_written(self):
        import csv
        with open(gen.OUT / "mapping_spec.csv", newline="") as fh: rows = list(csv.DictReader(fh))
        self.assertEqual(len(rows), len(EXPECTED)); self.assertEqual({r["target"] for r in rows}, set(EXPECTED))


class Transforms(unittest.TestCase):
    def test_dob(self):
        self.assertEqual(rules.t_dob("1955-03-12"), (19550312, "loaded", None))
        self.assertEqual(rules.t_dob("Mar-12-55")[:2], (19550312, "transformed"))
        self.assertEqual(rules.t_dob("1900-01-01")[1:], ("nullified", "sentinel date"))
        self.assertEqual(rules.t_dob("31-02-1980")[1], "nullified")

    def test_nin(self):
        self.assertEqual(rules.t_nin("AB 12 34 56 C")[:2], ("AB123456C", "transformed"))
        self.assertEqual(rules.t_nin("AB*****56C")[2], "masked at source")

    def test_house_number(self):
        self.assertEqual(rules.t_house("07")[:2], (7, "transformed"))
        self.assertEqual(rules.t_house("12A")[1], "nullified")

    def test_crosswalk(self):
        f = rules.t_crosswalk("gender")
        self.assertEqual(f("Male")[:2], ("M", "transformed")); self.assertEqual(f("X")[1], "nullified"); self.assertEqual(f("M")[1], "loaded")

    def test_ordinal_clash_scores_zero(self):
        self.assertEqual(rules.score("Third given forename", "Customer first given forename"), 0.0)


if __name__ == "__main__": unittest.main()
