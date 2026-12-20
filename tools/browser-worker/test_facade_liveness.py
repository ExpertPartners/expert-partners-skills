"""Exercise facade lifecycle through real subprocess pipes, without a browser."""

import json
import os
from pathlib import Path
import select
import subprocess
import sys
import tempfile
import time
import unittest


SCRIPTS = (
    Path(__file__).resolve().parents[2]
    / "plugins/operating-doctrine/skills/browser-automation/scripts"
)


class FacadeLivenessTests(unittest.TestCase):
    def launch(self, idle=0.3):
        root = tempfile.TemporaryDirectory()
        self.addCleanup(root.cleanup)
        hook = Path(root.name) / "hook.py"
        hook.write_text("def decide(*args): return None\n")
        script = """
import json, sys, threading
sys.path.insert(0, sys.argv[1])
import browser_jobs as b
r=b.Route({'state_dir':sys.argv[2], 'headless_hook':sys.argv[3]})
def call(name, arguments):
    if name == 'start':
        with r.lock:
            r.open_control()
            r.jobs['fixture']={'status':'ready','client':None,'lock':threading.RLock()}
    elif name == 'finish':
        r.jobs['fixture']['status']='finished'
    return {}
r.call=call
# No real allocation occurs. Shutdown still closes its own control listener.
r.finish=lambda job: None
r.tools=lambda: {"tools":[{"name":"fixture"}]}
park = sys.argv[4] == "standby"
if park:
    from pathlib import Path
    with (Path(sys.argv[2]) / "starts").open("a") as f:
        f.write("x")
idle = 30 if park else None if sys.argv[4] == 'default' else float(sys.argv[4])
if idle is None:
    # Run the facade clock 1000x fast so the real default limit, whatever it is, passes.
    import time as _time, types
    b.time = types.SimpleNamespace(**{k: getattr(_time, k) for k in dir(_time) if not k.startswith('_')})
    b.time.monotonic = lambda: _time.monotonic() * 1000
b.serve(r, **({} if idle is None else {'idle_seconds': idle}), poll_seconds=0.02, standby=(0.15, sys.argv) if park else None)
"""
        fixture = Path(root.name) / "fixture.py"
        fixture.write_text(script)
        proc = subprocess.Popen(
            [sys.executable, str(fixture), str(SCRIPTS), root.name, str(hook), str(idle)],
            stdin=subprocess.PIPE,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
        )
        self.addCleanup(self.stop, proc)
        return proc, Path(root.name)

    @staticmethod
    def stop(proc):
        if proc.poll() is None:
            proc.terminate()
            try:
                proc.wait(timeout=3)
            except subprocess.TimeoutExpired:
                proc.kill()
                proc.wait(timeout=3)
        for stream in (proc.stdin, proc.stdout, proc.stderr):
            if stream and not stream.closed:
                try:
                    stream.close()
                except BrokenPipeError:
                    # A child that already exited leaves buffered stdin unflushable.
                    pass

    def send(self, proc, method="ping", name=None):
        message = {"jsonrpc": "2.0", "id": 1, "method": method}
        if name:
            message["params"] = {"name": name, "arguments": {}}
        proc.stdin.write(json.dumps(message).encode() + b"\n")
        proc.stdin.flush()
        ready, _, _ = select.select([proc.stdout], [], [], 2)
        self.assertTrue(ready, "facade did not answer")
        self.assertIn("result", json.loads(proc.stdout.readline()))

    def test_discovery_standby_keeps_pipes_and_never_parks_an_allocated_job(self):
        proc, root = self.launch("standby")
        self.send(proc, "initialize")
        self.send(proc, "tools/list")
        time.sleep(0.5)
        self.assertEqual((root / "starts").read_text(), "x")
        self.send(proc, "tools/list")
        self.assertEqual((root / "starts").read_text(), "xx")
        self.send(proc, "tools/call", "start")
        time.sleep(0.5)
        self.send(proc, "ping")
        self.assertTrue(list(root.glob("*.sock")))
        self.send(proc, "tools/call", "finish")
        time.sleep(0.5)
        self.send(proc, "ping")
        self.assertEqual((root / "starts").read_text(), "xx")
        proc.stdin.close()
        self.assertEqual(proc.wait(timeout=3), 0)

    def test_standby_preserves_partial_request_and_handles_eof(self):
        proc, root = self.launch("standby")
        self.send(proc, "initialize")
        proc.stdin.write(b'{"jsonrpc":"2.0",')
        proc.stdin.flush()
        time.sleep(0.5)
        proc.stdin.write(b'"id":7,"method":"ping"}\n')
        proc.stdin.flush()
        self.assertTrue(select.select([proc.stdout], [], [], 3)[0])
        self.assertEqual(json.loads(proc.stdout.readline())["id"], 7)
        self.assertEqual((root / "starts").read_text(), "x")
        time.sleep(0.5)
        proc.stdin.close()
        self.assertEqual(proc.wait(timeout=3), 0)
        self.assertEqual((root / "starts").read_text(), "xx")

    def test_stdio_eof_exits_without_waiting_for_idle_timeout(self):
        proc, root = self.launch(idle=30)
        self.send(proc, "initialize")
        proc.stdin.close()
        self.assertEqual(proc.wait(timeout=2), 0, proc.stderr.read())
        self.assertEqual(list(root.glob("*.sock")), [])

    def test_closed_response_pipe_exits_even_when_input_lingers(self):
        proc, root = self.launch(idle=30)
        self.send(proc, "initialize")
        proc.stdout.close()
        proc.stdin.write(b'{"jsonrpc":"2.0","id":2,"method":"ping"}\n')
        proc.stdin.flush()
        self.assertEqual(proc.wait(timeout=2), 0, proc.stderr.read())
        self.assertEqual(list(root.glob("*.sock")), [])

    def test_default_zero_job_facade_stays_attached_until_eof(self):
        proc, root = self.launch(idle="default")
        self.send(proc, "initialize")
        # Longer than every opt-in idle limit used below; clients never respawn us.
        with self.assertRaises(subprocess.TimeoutExpired):
            proc.wait(timeout=1.5)
        self.send(proc, "ping")
        self.send(proc, "tools/call", "start")
        self.send(proc, "tools/call", "finish")
        with self.assertRaises(subprocess.TimeoutExpired):
            proc.wait(timeout=1.0)
        self.send(proc, "ping")
        self.assertEqual(list(root.glob("*.sock")), [])
        proc.stdin.close()
        self.assertEqual(proc.wait(timeout=2), 0, proc.stderr.read())

    def test_zero_job_lingering_tunnel_expires_and_binds_no_socket(self):
        proc, root = self.launch()
        self.send(proc, "initialize")
        self.assertEqual(list(root.glob("*.sock")), [])
        self.assertEqual(proc.wait(timeout=2), 0, proc.stderr.read())

    def test_partial_input_does_not_defeat_zero_job_timeout(self):
        proc, _ = self.launch()
        self.send(proc, "initialize")
        proc.stdin.write(b'{"jsonrpc":')
        proc.stdin.flush()
        self.assertEqual(proc.wait(timeout=2), 0, proc.stderr.read())

    def test_active_job_survives_timeout_and_finish_releases_socket(self):
        proc, root = self.launch()
        self.send(proc, "tools/call", "start")
        self.assertEqual(len(list(root.glob("*.sock"))), 1)
        # Wait longer than the zero-job deadline, while an actual job is held.
        with self.assertRaises(subprocess.TimeoutExpired):
            proc.wait(timeout=0.6)
        self.send(proc, "tools/call", "finish")
        self.assertEqual(proc.wait(timeout=2), 0, proc.stderr.read())
        self.assertEqual(list(root.glob("*.sock")), [])

    def test_ping_traffic_does_not_keep_zero_job_facade_alive(self):
        proc, _ = self.launch(idle=0.5)
        self.send(proc, "initialize")
        deadline = time.monotonic() + 2
        while proc.poll() is None and time.monotonic() < deadline:
            try:
                proc.stdin.write(b'{"jsonrpc":"2.0","id":2,"method":"ping"}\n')
                proc.stdin.flush()
                select.select([proc.stdout], [], [], 0.03)
                os.read(proc.stdout.fileno(), 4096)
            except BrokenPipeError:
                break
        self.assertEqual(proc.wait(timeout=1), 0, proc.stderr.read())


if __name__ == "__main__":
    unittest.main()
