import copy
import json
from pathlib import Path
import select
import subprocess
import sys
import tempfile
import unittest

class StreamTest(unittest.TestCase):
    def payloads(self):
        base = json.loads(Path("plan.json").read_text())
        valid = [{k: v for k, v in entry.items() if k != "approvals"} for entry in base["stages"]]
        invalid = copy.deepcopy(valid)
        invalid[0]["requester"] = "another-owner"
        return valid, invalid

    def test_stream_decides_before_eof_and_fails_closed(self):
        self.args = ["plan.json"]
        good, bad = self.payloads()
        with subprocess.Popen([sys.executable, "ci_gate.py", *self.args, "--max-seconds", "12"],
                              stdin=subprocess.PIPE, stdout=subprocess.PIPE, text=True) as p:
            try:
                def receive():
                    self.assertTrue(select.select([p.stdout], [], [], 6)[0], "gate did not flush")
                    return json.loads(p.stdout.readline())
                for name, data, passed in (("first", good, True), ("second", bad, False)):
                    p.stdin.write(json.dumps({"request_id":name, "stages":data}) + "\n")
                    p.stdin.flush()
                    row = receive()
                    self.assertEqual((row["request_id"], row["event"], row["passed"]),
                                     (name, "decision", passed), row)
                p.stdin.write('{"request_id":"a","request_id":"b"}\n')
                p.stdin.flush()
                self.assertEqual(receive()["event"], "invalid")
                p.stdin.close()
                self.assertEqual(p.wait(timeout=4), 2)
            finally:
                if p.poll() is None:
                    p.kill()
