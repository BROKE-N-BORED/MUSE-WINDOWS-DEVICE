"""Packaging checks for the v0.2 Windows release: the GitHub Actions
workflow, the Inno Setup script, the icon generator, and the frozen-app
BLE-helper lookup. These run headless anywhere (and in CI on Windows).
"""
import os, sys, tempfile, unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))


class WorkflowTests(unittest.TestCase):
    def setUp(self):
        self.wf_path = ROOT / ".github" / "workflows" / "build-windows.yml"
        self.assertTrue(self.wf_path.exists(), "build-windows.yml missing")
        self.wf = self.wf_path.read_text(encoding="utf-8")

    def test_workflow_yaml_valid(self):
        import yaml
        doc = yaml.safe_load(self.wf)
        self.assertIn("jobs", doc)
        self.assertEqual(doc["jobs"]["build"]["runs-on"], "windows-latest")

    def test_workflow_builds_everything_on_windows(self):
        for needle in ("windows-latest", "setup-dotnet", "dotnet publish",
                       "BleHelper.csproj", "--self-contained",
                       "pyinstaller", "MuseGadgetWin.exe", "ISCC",
                       "MuseGadgetSetup.exe", "upload-artifact",
                       "gh release", "make_icon.py"):
            self.assertIn(needle, self.wf, needle)

    def test_workflow_runs_tests_before_packaging(self):
        self.assertLess(self.wf.index("Run the test suite"),
                        self.wf.index("Freeze the app"))


class InnoScriptTests(unittest.TestCase):
    def setUp(self):
        self.iss_path = ROOT / "packaging" / "installer.iss"
        self.assertTrue(self.iss_path.exists(), "installer.iss missing")
        self.iss = self.iss_path.read_text(encoding="utf-8")

    def test_installer_shape(self):
        for needle in ("MuseGadgetSetup", "PrivilegesRequired=lowest",
                       "MuseGadgetWin.exe", "UninstallDisplayIcon",
                       "desktopicon", "autostart", "InfoBeforeFile=warning.txt",
                       "{commonappdata}\\MuseGadgetWin"):
            self.assertIn(needle, self.iss, needle)

    def test_installer_bundle_path_matches_workflow(self):
        # The workflow assembles build/bundle/MuseGadgetWin; the Inno
        # script (in packaging/) must point at that same layout.
        self.assertIn(r"..\build\bundle\MuseGadgetWin", self.iss)
        self.assertIn("MuseGadgetSetup", (ROOT / ".github" / "workflows" / "build-windows.yml").read_text(encoding="utf-8"))

    def test_warning_text_carries_the_security_warning(self):
        warning = (ROOT / "packaging" / "warning.txt").read_text(encoding="utf-8")
        self.assertIn("SAME access", warning)
        self.assertIn("token", warning.lower())


class IconTests(unittest.TestCase):
    def test_make_icon_produces_valid_ico(self):
        try:
            import PIL  # noqa: F401
        except ImportError:
            self.skipTest("Pillow not installed")
        with tempfile.TemporaryDirectory() as d:
            out = Path(d) / "icon.ico"
            import subprocess
            r = subprocess.run([sys.executable, str(ROOT / "tools" / "make_icon.py"), str(out)],
                               capture_output=True, text=True)
            self.assertEqual(r.returncode, 0, r.stderr)
            data = out.read_bytes()
            self.assertEqual(data[:4], b"\x00\x00\x01\x00")  # ICO magic
            self.assertGreater(len(data), 1000)


class VersionAndHelperTests(unittest.TestCase):
    def test_version_is_0_2_0(self):
        from muse_gadget_win import __version__
        self.assertEqual(__version__, "0.2.0")

    def test_helper_candidates_end_with_blehelper_exe(self):
        from muse_gadget_win.ble_bridge import helper_candidates, helper_path
        cands = helper_candidates()
        self.assertTrue(cands)
        for c in cands:
            self.assertEqual(c.name, "BleHelper.exe")
        self.assertEqual(helper_path().name, "BleHelper.exe")


if __name__ == "__main__":
    unittest.main()
