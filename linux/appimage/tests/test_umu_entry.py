"""Check that the frozen umu launcher does not leak its runtime to Wine."""
import importlib.util
import os
import sys
import types
import unittest
from pathlib import Path
from unittest.mock import patch

entry_path = Path(__file__).resolve().parents[1] / "umu-entry.py"
sys.path.insert(0, str(entry_path.parents[1] / "launcher"))
spec = importlib.util.spec_from_file_location("umu_entry", entry_path)
entry = importlib.util.module_from_spec(spec)
with patch.dict(sys.modules, {"umu.__main__": types.SimpleNamespace(main=lambda: 0)}):
    spec.loader.exec_module(entry)


class EnvironmentTest(unittest.TestCase):
    def test_restores_previous_library_path(self):
        with patch.dict(os.environ, {"LD_LIBRARY_PATH": "/bundle", "LD_LIBRARY_PATH_ORIG": "/host", "PYINSTALLER_RESET_ENVIRONMENT": "1"}, clear=True):
            entry.restore_host_environment()
            self.assertEqual(os.environ.get("LD_LIBRARY_PATH"), "/host")
            self.assertNotIn("LD_LIBRARY_PATH_ORIG", os.environ)
            self.assertNotIn("PYINSTALLER_RESET_ENVIRONMENT", os.environ)

    def test_removes_library_path_when_originally_unset(self):
        with patch.dict(os.environ, {"LD_LIBRARY_PATH": "/bundle"}, clear=True):
            entry.restore_host_environment()
            self.assertNotIn("LD_LIBRARY_PATH", os.environ)


if __name__ == "__main__":
    unittest.main()
