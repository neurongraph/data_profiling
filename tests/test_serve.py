"""Phase 8b: the live demo server. Partial reports appear stage by stage, a decision invalidates the load,
and the gate refuses a load while proposals are pending."""
import json, threading, unittest, urllib.request, urllib.error
from http.server import ThreadingHTTPServer
from functools import partial
from smig import serve, workflow as wf


class Live(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        serve.reset()
        cls.srv = ThreadingHTTPServer(("127.0.0.1", 0), partial(serve.Handler, directory="."))
        cls.base = f"http://127.0.0.1:{cls.srv.server_address[1]}"
        threading.Thread(target=cls.srv.serve_forever, daemon=True).start()

    @classmethod
    def tearDownClass(cls):
        cls.srv.shutdown(); wf.run_all(accept_all=True)                  # leave the recorded run in place for the other tests

    def call(self, path, body=None):
        req = urllib.request.Request(self.base + path, data=None if body is None else json.dumps(body).encode(),
                                     headers={"Content-Type": "application/json"}, method="GET" if body is None else "POST")
        try:
            with urllib.request.urlopen(req) as r: return r.status, json.loads(r.read())
        except urllib.error.HTTPError as e: return e.code, json.loads(e.read())

    def test_stage_by_stage(self):
        code, j = self.call("/api/state"); self.assertEqual(code, 200)
        self.assertEqual(j["report"]["run"]["stage"], "new"); self.assertNotIn("profile", j["report"])
        s = j["report"]["setup"]; self.assertEqual((s["source"], s["target"], s["metadata"]), ([], [], []))   # nothing read before connect
        code, j = self.call("/api/run", {"step": "profile"}); self.assertEqual(code, 400)            # profiling needs a connection
        code, j = self.call("/api/run", {"step": "metadata"}); self.assertEqual(code, 400)           # metadata is checked against the schemas
        code, j = self.call("/api/run", {"step": "connect"}); self.assertEqual(code, 200, j)
        self.assertEqual(j["report"]["run"]["stage"], "new"); self.assertEqual(len(j["report"]["setup"]["source"]), 4)
        self.assertEqual(j["report"]["setup"]["metadata"], [])
        code, j = self.call("/api/run", {"step": "metadata"}); self.assertEqual(code, 200, j)
        self.assertEqual(j["report"]["run"]["stage"], "ready"); self.assertEqual(len(j["report"]["setup"]["metadata"]), 10)
        self.assertTrue(all(t["rows"] == 0 for t in j["report"]["setup"]["target"]))
        for step in ("segment", "profile"): code, j = self.call("/api/run", {"step": step}); self.assertEqual(code, 200, j)
        self.assertEqual(j["report"]["run"]["stage"], "profiled"); self.assertIn("profile", j["report"]); self.assertNotIn("mapping", j["report"])
        for step in ("propose", "hypotheses"): code, j = self.call("/api/run", {"step": step})
        self.assertEqual(j["report"]["run"]["stage"], "proposed"); self.assertGreater(j["report"]["run"]["pending"], 0)
        code, j = self.call("/api/run", {"step": "load"}); self.assertEqual(code, 400)        # gate refuses
        code, j = self.call("/api/decision", {"target": "BA001.SEX", "decision": "accept", "comment": "ok"}); self.assertEqual(code, 200)
        self.assertEqual(next(m for m in j["report"]["mapping"]["mappings"] if m["target"] == "BA001.SEX")["decision"], "accept")
        code, j = self.call("/api/accept-remaining", {}); self.assertEqual(j["report"]["run"]["stage"], "reviewed")
        for step in ("load", "reconcile"): code, j = self.call("/api/run", {"step": step}); self.assertEqual(code, 200, j)
        self.assertEqual(j["report"]["run"]["stage"], "reconciled"); self.assertEqual(j["report"]["reconcile"]["summary"]["unexplained"], 0)
        code, j = self.call("/api/decision", {"target": "BA001.SEX", "decision": "reject"})
        self.assertEqual(j["report"]["run"]["stage"], "reviewed")                           # a changed decision invalidates the load
        self.assertTrue(all(t["rows"] == 0 for t in j["report"]["setup"]["target"]))

    def test_page_is_revalidated(self):                                    # a cached old page cannot read a newer server's stages
        for path in ("/", "/index.html", "/report_data.js"):
            with urllib.request.urlopen(self.base + path) as r: self.assertEqual(r.headers["Cache-Control"], "no-cache", path)

    def test_run_files_are_not_served(self):
        try: urllib.request.urlopen(self.base + "/out/customer_savings_source.db"); self.fail("served")
        except urllib.error.HTTPError as e: self.assertEqual(e.code, 404)


if __name__ == "__main__": unittest.main()
