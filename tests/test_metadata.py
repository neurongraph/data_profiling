"""The metadata lives in metadata/*.yaml: every file loads and checks clean, the checks catch the usual YAML mistakes,
and the declared date masks have one home that parsing and the injectors share."""
import copy, unittest
import yaml
from smig import metadata as md, reference as ref, injectors as inj, gen, rules, profiling as pr, workflow as wf


class Metadata(unittest.TestCase):
    def test_every_file_loads_and_checks_clean(self):
        self.assertEqual(md.problems(md.read_all()), [])
        self.assertFalse(md.changed_on_disk())

    def test_each_metadata_set_names_its_file(self):
        con = gen.connect(); meta = wf.build_metadata(wf.build_connection(con)); con.close()
        self.assertEqual(sorted(m["file"] for m in meta), sorted(md.rel(n) for n in md.NAMES))
        for m in meta: self.assertTrue((md.DIR.parent / m["file"]).exists(), m["file"])

    def test_checks_catch_common_mistakes(self):
        bad = copy.deepcopy(md.MD)
        bad["value_sets"]["iso_3166_alpha2"].append(yaml.safe_load("NO"))                     # unquoted NO reads as false
        bad["crosswalks"]["gender"]["map"][yaml.safe_load("1")] = "M"                           # unquoted 1 reads as a number
        bad["validity"]["gender"] = yaml.safe_load("{description: a, b, crosswalk: gender}")   # a comma splits a flow mapping
        bad["validity"]["title"] = {"description": "x", "crosswalk": "no_such_crosswalk"}
        bad["business_rules"]["C01"]["severity"] = "urgent"
        bad["segmentation"]["bands"]["tenure_band"][-1] = ["GT_10Y", "<", 999]
        out = "\n".join(md.problems(bad))
        for where in ("iso_3166_alpha2", "crosswalks.yaml: gender", "validity.yaml: gender", "no_such_crosswalk", "C01", "tenure_band"):
            self.assertIn(where, out)

    def test_date_masks_have_one_home(self):
        self.assertIs(inj.DATE_MASKS, ref.DATE_MASKS); self.assertEqual(ref.DATE_MASKS, md.MD["value_sets"]["date_masks"])
        self.assertIs(gen.NIN_BAD_PREFIX, ref.NIN_BAD_PREFIX)

    def test_target_fields_name_known_rules_and_business_rules_are_implemented(self):
        for t, fs in rules.TARGETS.items():
            for f, d in fs.items():
                if d["transform"]: self.assertIn(d["transform"], rules.TRANSFORMS, f"{t}.{f}")
        con = gen.connect(); ids = [c["id"] for c in pr.Profiler(con).checks()["checks"]]; con.close()
        self.assertEqual(ids, list(md.MD["business_rules"]))

    def test_bands_follow_the_ladders(self):
        self.assertEqual([md.band("balance_band", x) for x in (0, 999, 1000, 100000)], ["ZERO", "LT_1K", "1K_5K", "GT_100K"])
        self.assertEqual([md.band("activity_band", x) for x in (0, 12, 13, 261)], ["INACTIVE", "LOW", "MEDIUM", "VERY_HIGH"])


if __name__ == "__main__": unittest.main()
