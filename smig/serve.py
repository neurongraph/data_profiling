"""Live demo mode: serve the report page and let its buttons run the real workflow steps (standard library only).

    python -m smig.serve [--port 8765]          then open http://127.0.0.1:8765/

The page detects /api/state and switches from replay to live mode. Steward decisions made in the page are written to
out/decisions.json through workflow.record, so the steward gate genuinely blocks the load until every proposal is decided.
Every report the server returns is built by workflow.build_report and passes the same PII scan as the export.
Binds to 127.0.0.1 only: it runs code on request and is meant for a presenter's own machine.

    GET  /api/state                          run state + aggregate report
    POST /api/run       {"step": "..."}      connect | metadata | segment | profile | propose | hypotheses | load | reconcile
    POST /api/decision  {"target", "decision", "comment", "by"}
    POST /api/accept-remaining               demo shortcut: accept what is pending (Low confidence is deferred)
    POST /api/reset                          regenerate the data and clear every run output and decision
"""
import argparse, contextlib, functools, io, json, os, threading
from http.server import SimpleHTTPRequestHandler, ThreadingHTTPServer
from . import gen, workflow as wf

DERIVED = ["connection.json", "metadata.json", "segmentation_checks.json", "profile.json", "checks.json", "signals.json", "mapping_proposed.json", "mapping_spec.csv",
           "hypotheses.json", "reconciliation.json", "scenario_verify.json", "report.md", "decisions.json"]
DOWNSTREAM = ["reconciliation.json", "scenario_verify.json", "report.md"]               # stale once a decision changes
LOCK = threading.Lock()                                         # one step at a time


def _clear_targets():
    con = gen.connect()
    for t in gen.TARGET: con.execute(f'DELETE FROM {wf.L2}."{t}"')
    con.commit(); con.close()


def invalidate_load():
    for n in DOWNSTREAM:
        if (wf.OUT / n).exists(): (wf.OUT / n).unlink()
    _clear_targets()


def reset():
    wf.step_generate()
    for n in DERIVED:
        if (wf.OUT / n).exists(): (wf.OUT / n).unlink()
    wf.audit("reset", by="live demo")


def run_step(step):
    st = wf.run_state()
    if step == "connect": wf.step_connect()
    elif step == "metadata":
        if not st["connected"]: raise ValueError("connect to the databases first")
        wf.step_metadata()
    elif step in ("segment", "profile", "propose", "hypotheses", "load", "reconcile") and st["stage"] == "new":
        raise ValueError("connect and read the metadata first")
    elif step == "segment": wf.step_segment()
    elif step == "profile": wf.step_profile()
    elif step == "propose": wf.step_propose()
    elif step == "hypotheses": wf.step_hypotheses()
    elif step == "load":
        if wf.step_load() is None: raise ValueError("the steward gate is not clear: decide every pending mapping first")
    elif step == "reconcile": wf.step_reconcile(); wf.step_verify(); wf.step_report()
    else: raise ValueError(f"unknown step {step}")


def state():
    con = gen.connect()
    try:
        rep = wf.build_report(con); hits = wf.pii_scan(rep, wf._identifiers(con))
    finally: con.close()
    if hits: raise RuntimeError(f"report refused: {len(hits)} PII scan hit(s)")
    return rep


class Handler(SimpleHTTPRequestHandler):
    def log_message(self, fmt, *args): pass

    def end_headers(self):                                   # the page and report_data.js change with every pull: revalidate,
        if not self.path.startswith("/api/"): self.send_header("Cache-Control", "no-cache")   # never reuse a stale copy
        super().end_headers()

    def _send(self, code, obj):
        body = json.dumps(obj, ensure_ascii=False, default=str).encode()
        self.send_response(code); self.send_header("Content-Type", "application/json"); self.send_header("Cache-Control", "no-store")
        self.send_header("Content-Length", str(len(body))); self.end_headers()
        try: self.wfile.write(body)
        except (BrokenPipeError, ConnectionResetError): pass                # the browser went away mid-response

    def do_GET(self):
        if self.path.split("?")[0] == "/api/state":
            try:
                with LOCK: return self._send(200, {"live": True, "report": state()})
            except Exception as e: return self._send(500, {"error": str(e)})
        if self.path.startswith("/out/"): return self._send(404, {"error": "not served"})   # databases and run files stay local
        return super().do_GET()

    def do_POST(self):
        path = self.path.split("?")[0]
        n = int(self.headers.get("Content-Length") or 0); body = json.loads(self.rfile.read(n) or b"{}") if n else {}
        log = io.StringIO()
        try:
            with LOCK, contextlib.redirect_stdout(log):
                if path == "/api/run": run_step(body.get("step"))
                elif path == "/api/decision":
                    if body.get("decision") not in ("accept", "reject", "defer"): raise ValueError("decision must be accept, reject or defer")
                    wf.record(body["target"], body["decision"], body.get("by") or "steward (live page)", body.get("comment") or ""); invalidate_load()
                elif path == "/api/accept-remaining": wf.step_review(accept_all=True); invalidate_load()
                elif path == "/api/reset": reset()
                else: return self._send(404, {"error": "unknown endpoint"})
                rep = state()
            return self._send(200, {"live": True, "log": log.getvalue(), "report": rep})
        except (ValueError, KeyError) as e: return self._send(400, {"error": str(e), "log": log.getvalue()})
        except SystemExit as e: return self._send(400, {"error": str(e), "log": log.getvalue()})
        except Exception as e: return self._send(500, {"error": f"{type(e).__name__}: {e}", "log": log.getvalue()})


def main(argv=None):
    ap = argparse.ArgumentParser(prog="python -m smig.serve"); ap.add_argument("--port", type=int, default=8765)
    ap.add_argument("--reset", action="store_true", help="start from freshly generated data with no run outputs")
    a = ap.parse_args(argv)
    os.chdir(wf.ROOT.resolve())
    if a.reset or not all(p.exists() for p in gen.DBS.values()): reset()
    srv = ThreadingHTTPServer(("127.0.0.1", a.port), functools.partial(Handler, directory="."))
    print(f"live demo on http://127.0.0.1:{a.port}/  (Ctrl+C to stop)")
    try: srv.serve_forever()
    except KeyboardInterrupt: pass


if __name__ == "__main__": main()
