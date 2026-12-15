from pathlib import Path
import sys
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "py_modules"))
from waydroid_manager.android_session import session_idle, start_session_unit, wait_until_idle


def runner(processes, statuses):
    calls = []
    def run(command, timeout=30):
        calls.append(command)
        if command[0] == "pgrep":
            if processes and processes.pop(0):
                return "123"
            raise RuntimeError("")
        return f"Session:\t{statuses.pop(0) if len(statuses) > 1 else statuses[0]}\nContainer:\tSTOPPED"
    return run, calls


class SessionIdleTests(unittest.TestCase):
    def test_idle_only_without_a_starting_process_and_a_stopped_session(self):
        self.assertTrue(session_idle(runner([False], ["STOPPED"])[0]))
        self.assertFalse(session_idle(runner([True], ["STOPPED"])[0]))
        self.assertFalse(session_idle(runner([False], ["RUNNING"])[0]))

    def test_waiting_ends_once_the_leftover_session_is_gone(self):
        run, calls = runner([True, True, False], ["STOPPED"])
        self.assertTrue(wait_until_idle(run, timeout=5, sleep=lambda seconds: None))
        self.assertEqual(sum(command[0] == "pgrep" for command in calls), 3)

    def test_waiting_gives_up_after_the_timeout(self):
        run, _ = runner([True] * 1000, ["STOPPED"])
        self.assertFalse(wait_until_idle(run, timeout=0, sleep=lambda seconds: None))

    def test_session_unit_keeps_its_control_group_and_stop_timeout(self):
        calls = []
        start_session_unit(lambda command: calls.append(command), ["runuser"], "unit", "/run/wl")
        self.assertIn("--property=KillMode=control-group", calls[0])
        self.assertEqual(calls[0][-3:], ["waydroid", "session", "start"])
        self.assertIn("WAYLAND_DISPLAY=/run/wl", calls[0])


if __name__ == "__main__":
    unittest.main()
