"""The Docker supervisor (docker/entrypoint.sh) stops what it runs in bounded
time: a child that ignores the stop request is killed after the grace
period, so a restart asked from the web app always happens.

Run: python3 -m unittest tests.test_supervisor -v
"""

import re
import subprocess
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
SCRIPT = (ROOT / "docker" / "entrypoint.sh").read_text()


def end_child_source() -> str:
    m = re.search(r"^end_child\(\) \{\n.*?^\}\n", SCRIPT, re.S | re.M)
    assert m, "end_child() not found in docker/entrypoint.sh"
    return m.group(0)


def run(child: str, grace: int) -> tuple[float, str]:
    script = f"""
log() {{ echo "log: $*"; }}
{end_child_source()}
{child} &
child=$!
sleep 0.3
start=$(date +%s.%N)
MAV_STOP_GRACE={grace} end_child
kill -0 "$child" 2>/dev/null && echo "ALIVE"
echo "took $(echo "$(date +%s.%N) - $start" | bc)"
"""
    out = subprocess.run(["bash", "-c", script], capture_output=True, text=True, timeout=30).stdout
    took = float(re.search(r"took (\S+)", out).group(1))
    return took, out


@unittest.skipIf(subprocess.run(["which", "bc"], capture_output=True).returncode, "bc not installed")
class Supervisor(unittest.TestCase):
    def test_a_child_that_stops_is_not_waited_for(self):
        took, out = run("sleep 60", grace=5)
        self.assertNotIn("ALIVE", out)
        self.assertNotIn("stopping it now", out)
        self.assertLess(took, 2)

    def test_a_child_that_ignores_the_request_is_killed_after_the_grace(self):
        took, out = run("bash -c 'trap \"\" TERM; while :; do sleep 0.2; done'", grace=1)
        self.assertNotIn("ALIVE", out)
        self.assertIn("still running 1 s after the stop request: stopping it now", out)
        self.assertGreaterEqual(took, 0.9)
        self.assertLess(took, 4)


if __name__ == "__main__":
    unittest.main()
