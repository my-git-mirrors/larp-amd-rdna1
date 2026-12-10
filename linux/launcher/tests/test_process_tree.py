"""Verify Stop reaches detached descendants and protects reused PIDs."""
import os
import signal
import subprocess
import sys
import tempfile
import time
import unittest
from pathlib import Path
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import larp_launcher as launcher


class ProcessTreeTest(unittest.TestCase):
    def test_detached_child_ignoring_term_is_force_stopped(self):
        with tempfile.TemporaryDirectory() as td:
            marker = Path(td) / "child"
            child_code = ("import os,signal,sys,time; os.setsid(); "
                          "signal.signal(signal.SIGTERM, signal.SIG_IGN); "
                          "open(sys.argv[1], 'w').write(str(os.getpid())); time.sleep(60)")
            root_code = "import subprocess,sys,time; subprocess.Popen([sys.executable, '-c', sys.argv[1], sys.argv[2]]); time.sleep(60)"
            root = subprocess.Popen([sys.executable, "-c", root_code, child_code, str(marker)])
            child = None
            try:
                deadline = time.monotonic() + 5
                while not marker.exists() and time.monotonic() < deadline:
                    time.sleep(0.01)
                child = int(marker.read_text())
                tree = launcher.process_tree(root.pid)
                self.assertIn(child, [pid for pid, _ in tree])
                launcher.signal_process_tree(tree, signal.SIGTERM)
                root.wait(timeout=5)
                self.assertIsNotNone(launcher.process_stat(child))
                launcher.signal_process_tree(tree, signal.SIGKILL)
                deadline = time.monotonic() + 5
                while launcher.process_stat(child) is not None and time.monotonic() < deadline:
                    time.sleep(0.01)
                self.assertIsNone(launcher.process_stat(child))
            finally:
                if root.poll() is None:
                    root.kill()
                    root.wait()
                if child and launcher.process_stat(child):
                    os.kill(child, signal.SIGKILL)

    def test_detects_only_larp_run_command(self):
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            for pid, command in [("123", b"Z:\\game\\larp.exe\0run\0game.exe\0"),
                                 ("124", b"Z:\\game\\larp.exe\0translate\0"),
                                 ("125", b"other.exe\0run\0")]:
                (root / pid).mkdir()
                (root / pid / "cmdline").write_bytes(command)
            original_path = launcher.Path
            with patch.object(launcher, "Path", side_effect=lambda path: root if path == "/proc" else original_path(path)), \
                 patch.object(launcher, "process_stat", return_value=(1, 42)):
                self.assertEqual(launcher.running_larp_processes(), [(123, 42)])

    def test_changed_start_time_is_not_signalled(self):
        with patch.object(launcher, "process_stat", return_value=(1, 42)), patch.object(launcher.os, "kill") as kill:
            self.assertEqual(launcher.signal_process_tree([(123, 41)], signal.SIGKILL), 0)
            kill.assert_not_called()


if __name__ == "__main__":
    unittest.main()
