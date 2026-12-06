"""Phase 10: every agent skill names real commands, flags, output files, tables and fields (no stale prototype names)."""
import pathlib, re, sqlite3, subprocess, sys, unittest
from smig import gen, workflow as wf, scenarios as sc

ROOT = pathlib.Path(__file__).resolve().parent.parent
SKILLS = sorted((ROOT / ".claude" / "skills").glob("*/SKILL.md"))
EXPECTED = {"profile-source", "propose-mapping", "steward-review", "reconcile-load", "business-segmentation", "refresh-report", "design-scenario"}
WORKFLOW_STEPS = {"generate", "connect", "metadata", "segment", "profile", "propose", "hypotheses", "review", "load", "reconcile", "verify", "export", "report", "run-all"}
WORKFLOW_FLAGS = {"--accept-all", "--accept", "--reject", "--defer", "--comment", "--by", "--reset", "--seed"}
SCENARIO_CMDS = {"list", "check", "verify", "injectors", "signals"}
MODULES = {"workflow", "metadata", "scenarios", "serve", "segmentation", "hypotheses", "profiling", "rules"}
OUT_FILES = {"connection.json", "metadata.json", "profile.json", "checks.json", "signals.json", "mapping_proposed.json", "mapping_spec.csv", "hypotheses.json", "decisions.json",
             "audit.jsonl", "load_result.json", "reconciliation.json", "report.md", "segmentation_checks.json", "scenario_verify.json",
             "customer_savings_source.db", "customer_savings_l2.db", "business_data_profiling.db", "scenario_manifest.json"}
STALE = ["CUST_MSTR", "SAV_ACCT", "SAV_TXN", "migration.db", "approve-auto", "EXCEPTION_QUEUE", "planted"]


def parse(p):
    text = p.read_text(); m = re.match(r"---\n(.*?)\n---\n", text, re.S)
    meta = dict(line.split(": ", 1) for line in m.group(1).splitlines())
    return meta, text


class Skills(unittest.TestCase):
    def test_all_skills_present_with_frontmatter(self):
        self.assertEqual({p.parent.name for p in SKILLS}, EXPECTED)
        for p in SKILLS:
            meta, _ = parse(p)
            self.assertEqual(meta["name"], p.parent.name); self.assertGreater(len(meta["description"]), 80, p)
            self.assertIn("Use when", meta["description"], p)

    def test_no_stale_prototype_names(self):
        for p in SKILLS:
            text = parse(p)[1].replace("equals_planted", "")      # a scenario schema key, not wording
            for s in STALE: self.assertNotIn(s, text, f"{p.parent.name} mentions {s}")

    def test_commands_and_flags_exist(self):
        for p in SKILLS:
            _, text = parse(p)
            for mod, rest in re.findall(r"python -m smig\.(\w+)([^`\n]*)", text):
                self.assertIn(mod, MODULES, p)
                self.assertTrue((ROOT / "smig" / f"{mod}.py").exists())
                arg = rest.split()[0] if rest.split() and not rest.split()[0].startswith("-") else None
                if mod == "workflow" and arg: self.assertIn(arg, WORKFLOW_STEPS, f"{p.parent.name}: workflow {arg}")
                if mod == "scenarios" and arg: self.assertIn(arg, SCENARIO_CMDS, f"{p.parent.name}: scenarios {arg}")
                if mod == "workflow":
                    for f in re.findall(r"(--[a-z-]+)", rest): self.assertIn(f, WORKFLOW_FLAGS, f"{p.parent.name}: {f}")
            for step in re.findall(r"`(review|run-all) (--[a-z-]+)", text): self.assertIn(step[1], WORKFLOW_FLAGS)

    def test_output_files_are_real(self):
        for p in SKILLS:
            _, text = parse(p)
            for f in re.findall(r"out/([\w.]+)", text): self.assertIn(f, OUT_FILES, f"{p.parent.name}: out/{f}")
            for f in re.findall(r"`((?:smig|scenarios|tests)/[\w/.<>-]+)`", text):
                if "<" in f: continue
                self.assertTrue((ROOT / f).exists(), f"{p.parent.name}: {f}")

    def test_tables_fields_and_vocabulary_are_real(self):
        con = gen.connect()
        tables = {r[0] for s in (wf.SRC, wf.L2, wf.BDP) for r in con.execute(f"SELECT name FROM {s}.sqlite_master WHERE type='table'")}
        con.close()
        text = "\n".join(parse(p)[1] for p in SKILLS)
        for t in re.findall(r"`([a-z_0-9]+_(?:scenario|summary|queue|detail))`", text): self.assertIn(t, tables, t)
        for t in ["personalcustdetails", "prep_cust_details", "ets_idv_sample_file", "paf_address_cleansed"]: self.assertIn(t, tables)
        for tgt in re.findall(r"\b(B[AC]00[01]\.[A-Z_]+)\b", text): self.assertIn(tgt.split(".")[1], wf.rules.TARGETS[tgt.split(".")[0]], tgt)
        for cat in sc.TAXONOMY: self.assertIn(cat, parse(ROOT / ".claude/skills/propose-mapping/SKILL.md")[1])
        for lab in sc.STATUS_LABELS: self.assertIn(lab, parse(ROOT / ".claude/skills/business-segmentation/SKILL.md")[1])
        ds = parse(ROOT / ".claude/skills/design-scenario/SKILL.md")[1]
        for o in sc.OUTCOMES: self.assertIn(o, ds)

    def test_agent_prompts_have_a_skill(self):
        names = {p.parent.name for p in SKILLS}
        for key, skill in {"connect": "profile-source", "profile": "profile-source", "review": "steward-review", "load": "reconcile-load"}.items():
            self.assertIn(key, wf.AGENT_PROMPTS); self.assertIn(skill, names)

    def test_scenario_cli_commands_run(self):
        for cmd in ["list", "check", "injectors", "signals"]:
            r = subprocess.run([sys.executable, "-m", "smig.scenarios", cmd], cwd=ROOT, capture_output=True, text=True)
            self.assertEqual(r.returncode, 0, r.stdout + r.stderr)


if __name__ == "__main__": unittest.main()
