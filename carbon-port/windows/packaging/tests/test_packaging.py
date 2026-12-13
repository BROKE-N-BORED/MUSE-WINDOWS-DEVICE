#!/usr/bin/env python3
"""Packaging tests that run NOW, offline, with temp fixtures only.

No GitHub, no network, no real engine/shell (parallel workers own those),
no dotnet publish. Fixtures fake the vendor cache (tiny CPython tree +
tiny wheels), the engine, and the shell .csproj, so the gate, the zip
layout, the secrets scan and the build contract are all exercised for real.

Run:  python3 -m unittest discover -s windows/packaging/tests -v
  or: python3 windows/packaging/tests/test_packaging.py
"""

from __future__ import annotations

import json
import sys
import tempfile
import unittest
import zipfile
from pathlib import Path

PACKAGING = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(PACKAGING))

import assemble_payload as ap  # noqa: E402
import build as build_mod  # noqa: E402


def write(path: Path, data: bytes | str = b"x") -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    if isinstance(data, str):
        path.write_text(data, encoding="utf-8")
    else:
        path.write_bytes(data)
    return path


def make_vendor(root: Path) -> Path:
    """Tiny stand-in for vendor-cache/: NuGet CPython tools + 4 wheels."""
    vendor = root / "vendor-cache"
    tools = vendor / "nuget" / "python" / "3.12.10" / "tools"
    for name in ("pythonw.exe", "python.exe", "python312.dll", "python3.dll",
                 "vcruntime140.dll", "vcruntime140_1.dll"):
        write(tools / name, b"MZ-fake")
    write(tools / "LICENSE.txt", "PSF licence\n")
    write(tools / "Lib" / "site.py", "# site\n")
    write(tools / "Lib" / "os.py", "# os\n")
    write(tools / "Lib" / "ensurepip" / "__init__.py", "# must be stripped\n")
    write(tools / "Lib" / "site-packages" / "pip" / "__init__.py", "# stripped\n")
    write(tools / "include" / "Python.h", "// stripped\n")
    write(tools / "libs" / "python312.lib", b"stripped")
    write(tools / "DLLs" / "_ssl.pyd", b"MZ-fake")
    wheels = {
        "cryptography-51.0.1-cp311-abi3-win_amd64.whl": "cryptography/__init__.py",
        "websockets-17.4-cp312-cp312-win_amd64.whl": "websockets/__init__.py",
        "cffi-2.1.1-cp312-cp312-win_amd64.whl": "cffi/__init__.py",
        "pycparser-3.12-py3-none-any.whl": "pycparser/__init__.py",
    }
    for wheel_name, member in wheels.items():
        path = vendor / "wheels" / wheel_name
        path.parent.mkdir(parents=True, exist_ok=True)
        with zipfile.ZipFile(path, "w") as zf:
            zf.writestr(member, "# wheel\n")
    # Cached Windows ref pack, as in the real cache (19041 only).
    (vendor / "nuget" / "microsoft.windows.sdk.net.ref" / "10.0.19041.56").mkdir(parents=True)
    return vendor


def make_engine(root: Path, omit: tuple[str, ...] = ()) -> Path:
    engine = root / "windows" / "engine" / "src" / "musegadget"
    for name in ap.EXPECTED_ENGINE_FILES:
        if name in omit:
            continue
        write(engine / name, "# module\n" if name.endswith(".py") else "guide\n")
    write(engine / "data" / "musegadget.service", "[Unit] Linux only\n")
    write(root / "windows" / "engine" / "LICENSE", "Apache License\nVersion 2.0\n")
    return engine


class PackagingTestCase(unittest.TestCase):
    def setUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory()
        self.root = Path(self._tmp.name)
        self.vendor = make_vendor(self.root)
        self.out = self.root / "out" / "payload.zip"

    def tearDown(self) -> None:
        self._tmp.cleanup()


class CompletenessGateTests(PackagingTestCase):
    def test_absent_engine_fails_clearly(self) -> None:
        missing = self.root / "windows" / "engine" / "src" / "musegadget"
        with self.assertRaises(ap.PackagingError) as ctx:
            ap.assemble_payload(missing, self.vendor, self.out, allow_incomplete_dev=True)
        self.assertIn("engine not found", str(ctx.exception))
        self.assertFalse(self.out.exists())

    def test_missing_critical_refuses_final_and_names_every_one(self) -> None:
        engine = make_engine(self.root, omit=ap.CRITICAL_ENGINE_FILES)
        with self.assertRaises(ap.PackagingError) as ctx:
            ap.assemble_payload(engine, self.vendor, self.out)
        message = str(ctx.exception)
        self.assertIn("REFUSING to write a final payload", message)
        for name in ("pair.py", "pairing.py", "streaming.py", "tls.py",
                     "muse_turn.py", "reaper.py",
                     "network.py", "doctor.py", "data/guide.md"):
            self.assertIn(f"musegadget/{name}", message)
        self.assertFalse(self.out.exists(), "a refused build must write no payload")

    def test_missing_other_upstream_also_refuses_final(self) -> None:
        engine = make_engine(self.root, omit=("rtc/srtp.py", "voice_call.py"))
        with self.assertRaises(ap.PackagingError) as ctx:
            ap.assemble_payload(engine, self.vendor, self.out)
        self.assertIn("musegadget/rtc/srtp.py", str(ctx.exception))
        self.assertIn("musegadget/voice_call.py", str(ctx.exception))

    def test_dev_payload_marker_says_incomplete(self) -> None:
        engine = make_engine(self.root, omit=ap.CRITICAL_ENGINE_FILES)
        marker = ap.assemble_payload(engine, self.vendor, self.out, allow_incomplete_dev=True)
        self.assertEqual(marker["status"], "incomplete-dev")
        self.assertTrue(marker["incomplete"])
        with zipfile.ZipFile(self.out) as zf:
            inside = json.loads(zf.read("PAYLOAD.json"))
        self.assertIn("INCOMPLETE DEV PAYLOAD - NOT A RUNNABLE PRODUCT", inside["warning"])
        self.assertEqual(sorted(inside["missing_critical"]), sorted(ap.CRITICAL_ENGINE_FILES))

    def test_expected_tree_is_xp_minus_service_plus_platform(self) -> None:
        # XP installed source: 49 files = 46 .py + guide + lock + systemd unit.
        self.assertEqual(len(ap.EXPECTED_ENGINE_FILES), 49)
        self.assertEqual(len([n for n in ap.EXPECTED_ENGINE_FILES if n.endswith(".py")]), 47)
        self.assertEqual(len(set(ap.EXPECTED_ENGINE_FILES)), 49)
        for absent in ("data/musegadget.service", "server_hosts.py", "error_report.py"):
            self.assertNotIn(absent, ap.EXPECTED_ENGINE_FILES)
        self.assertIn("_platform.py", ap.EXPECTED_ENGINE_FILES)
        xp = ap.CARBON_PORT / "xp-installed" / "musegadget"
        if xp.is_dir():  # the real tree, when present, is the authority
            actual = {p.relative_to(xp).as_posix() for p in xp.rglob("*") if p.is_file()}
            self.assertEqual(len(actual), 49)
            self.assertEqual(set(ap.EXPECTED_ENGINE_FILES),
                             actual - {"data/musegadget.service"} | {"_platform.py"})

    def test_unexpected_stale_module_refuses_final_and_never_ships(self) -> None:
        engine = make_engine(self.root)
        write(engine / "server_hosts.py", "# newer upstream, not in XP\n")
        with self.assertRaises(ap.PackagingError) as ctx:
            ap.assemble_payload(engine, self.vendor, self.out)
        self.assertIn("musegadget/server_hosts.py", str(ctx.exception))
        marker = ap.assemble_payload(engine, self.vendor, self.out, allow_incomplete_dev=True)
        self.assertEqual(marker["unexpected_engine_files"], ["server_hosts.py"])
        with zipfile.ZipFile(self.out) as zf:
            names = set(zf.namelist())
        self.assertFalse(any("server_hosts" in n or n.endswith(".service") for n in names))


class PayloadLayoutTests(PackagingTestCase):
    def test_complete_payload_layout_and_strips(self) -> None:
        engine = make_engine(self.root)
        write(engine / "__pycache__" / "cli.cpython-312.pyc", b"junk")
        marker = ap.assemble_payload(engine, self.vendor, self.out)
        self.assertEqual(marker["status"], "complete")
        self.assertIsNone(marker["warning"])
        with zipfile.ZipFile(self.out) as zf:
            names = set(zf.namelist())
            inside = json.loads(zf.read("PAYLOAD.json"))
        for expected in (
            "PAYLOAD.json",
            "python/pythonw.exe",
            "python/python312.dll",
            "python/vcruntime140.dll",
            "python/Lib/site.py",
            "python/DLLs/_ssl.pyd",
            "python/Lib/site-packages/cryptography/__init__.py",
            "python/Lib/site-packages/websockets/__init__.py",
            "python/Lib/site-packages/musegadget/cli.py",
            "python/Lib/site-packages/musegadget/pairing.py",
            "python/Lib/site-packages/musegadget/noise/transport.py",
            "python/Lib/site-packages/musegadget/data/guide.md",
            "python/Lib/site-packages/musegadget/data/requirements.lock",
            "python/Lib/site-packages/musegadget/_platform.py",
            "LICENSE",
            "python/LICENSE.txt",
            "python/Lib/site-packages/musegadget/LICENSE",
        ):
            self.assertIn(expected, names)
        for banned_prefix in ("python/include/", "python/libs/",
                              "python/Lib/ensurepip/", "python/Lib/site-packages/pip/"):
            self.assertFalse(any(n.startswith(banned_prefix) for n in names), banned_prefix)
        self.assertFalse(any("__pycache__" in n or n.endswith(".pyc") for n in names))
        self.assertFalse(any(n.endswith("._pth") for n in names))
        self.assertFalse(any(n.endswith(".service") for n in names))
        self.assertEqual(len(inside["engine_files"]), 49)
        self.assertEqual(inside["entry"], "python/pythonw.exe -I -m musegadget")
        self.assertEqual(marker["payload_sha256"], ap.sha256_file(self.out))
        self.assertEqual(marker["payload_bytes"], self.out.stat().st_size)

    def test_payload_is_reproducible(self) -> None:
        engine = make_engine(self.root)
        first = ap.assemble_payload(engine, self.vendor, self.root / "a" / "payload.zip")
        second = ap.assemble_payload(engine, self.vendor, self.root / "b" / "payload.zip")
        self.assertEqual(first["payload_sha256"], second["payload_sha256"])

    def test_missing_wheel_fails_offline(self) -> None:
        engine = make_engine(self.root)
        (self.vendor / "wheels" / "websockets-17.4-cp312-cp312-win_amd64.whl").unlink()
        with self.assertRaises(ap.PackagingError) as ctx:
            ap.assemble_payload(engine, self.vendor, self.out)
        self.assertIn("websockets-", str(ctx.exception))
        self.assertIn("will not download", str(ctx.exception))

    def test_unsafe_wheel_member_refused(self) -> None:
        engine = make_engine(self.root)
        bad = self.vendor / "wheels" / "websockets-17.4-cp312-cp312-win_amd64.whl"
        with zipfile.ZipFile(bad, "w") as zf:
            zf.writestr("../escape.py", "# no\n")
        with self.assertRaises(ap.PackagingError) as ctx:
            ap.assemble_payload(engine, self.vendor, self.out)
        self.assertIn("unsafe member path", str(ctx.exception))


class SecretsScanTests(PackagingTestCase):
    def test_clean_engine_passes(self) -> None:
        engine = make_engine(self.root)
        write(engine / "config.py", "TOKEN_ENV = 'MUSEGADGET_TOKEN'\npassword = None\n")
        self.assertEqual(ap.scan_secrets(engine), [])

    def test_planted_secrets_found_without_echoing_values(self) -> None:
        engine = make_engine(self.root)
        fake_github = "ghp_" + "A1b2" * 10
        fake_token = "s3cr3t-value-" + "z" * 24
        write(engine / "cli.py", f"X = '{fake_github}'\n")
        write(engine / "config.py", f"sdk_token = '{fake_token}'\n")
        write(engine / ".env", "WHATEVER=1\n")
        write(engine / "data" / "key.pem", "-----BEGIN " + "PRIVATE KEY-----\n")
        findings = ap.scan_secrets(engine)
        joined = "\n".join(findings)
        self.assertIn("cli.py:1 github-token", joined)
        self.assertIn("config.py:1 literal-credential-assignment", joined)
        self.assertIn(".env: secret-shaped filename", joined)
        self.assertIn("private-key", joined)
        self.assertNotIn(fake_github, joined)
        self.assertNotIn(fake_token, joined)

    def test_muse_sdk_token_shape_found_but_placeholder_is_clean(self) -> None:
        engine = make_engine(self.root)
        write(engine / "cli.py", "hint = 'mgst_...'\n")
        self.assertEqual(ap.scan_secrets(engine), [])
        write(engine / "cli.py", "X = '" + "mgst_" + "Ab1_-" * 9 + "'\n")
        self.assertIn("cli.py:1 muse-sdk-token", "\n".join(ap.scan_secrets(engine)))

    def test_secret_refuses_even_dev_payload(self) -> None:
        engine = make_engine(self.root, omit=ap.CRITICAL_ENGINE_FILES)
        write(engine / "cli.py", "X = '" + "ghp_" + "A1b2" * 10 + "'\n")
        with self.assertRaises(ap.PackagingError) as ctx:
            ap.assemble_payload(engine, self.vendor, self.out, allow_incomplete_dev=True)
        self.assertIn("secret-shaped", str(ctx.exception))
        self.assertFalse(self.out.exists())


CSPROJ = """<Project Sdk="Microsoft.NET.Sdk">
  <PropertyGroup>
    <OutputType>WinExe</OutputType>
    <TargetFramework>net8.0-windows10.0.19041.0</TargetFramework>
    <UseWindowsForms>true</UseWindowsForms>
    <EnableWindowsTargeting>true</EnableWindowsTargeting>
  </PropertyGroup>
{extra}</Project>
"""
RESOURCE = """  <ItemGroup>
    <EmbeddedResource Include="payload.zip" LogicalName="payload.zip" />
  </ItemGroup>
"""


class ShellContractTests(PackagingTestCase):
    def make_shell(self, csproj_text: str, sub: str = "") -> tuple[Path, Path]:
        shell = self.root / "windows" / "shell"
        project = write(shell / sub / "MuseGadgetWin.csproj", csproj_text)
        return shell, project

    def test_absent_shell_fails_clearly(self) -> None:
        with self.assertRaises(ap.PackagingError) as ctx:
            build_mod.find_csproj(self.root / "windows" / "shell")
        self.assertIn("shell not found", str(ctx.exception))

    def test_good_csproj_accepted(self) -> None:
        shell, project = self.make_shell(CSPROJ.format(extra=RESOURCE))
        self.assertEqual(build_mod.find_csproj(shell), project)
        dest = build_mod.check_csproj_payload_resource(project, shell)
        self.assertEqual(dest, (shell / "payload.zip").resolve())
        self.assertEqual(build_mod.check_target_framework_cached(project, self.vendor), "10.0.19041")

    def test_real_shell_shape_accepted(self) -> None:
        # The actual shell: $(PayloadZip) property (not a literal path) and a
        # comment naming 18362 BEFORE the 19041 TargetFramework element.
        text = CSPROJ.format(extra=(
            '  <ItemGroup>\n    <EmbeddedResource Include="$(PayloadZip)" '
            'LogicalName="payload.zip" Condition="Exists(\'$(PayloadZip)\')" />\n'
            '  </ItemGroup>\n'))
        text = text.replace("<TargetFramework>",
                            "<!-- net8.0-windows10.0.18362.0 cannot restore offline -->\n"
                            "    <PayloadZip>payload.zip</PayloadZip>\n    <TargetFramework>")
        shell, project = self.make_shell(text)
        self.assertEqual(build_mod.check_csproj_payload_resource(project, shell),
                         (shell / "payload.zip").resolve())
        self.assertEqual(build_mod.check_target_framework_cached(project, self.vendor),
                         "10.0.19041")

    def test_subfolder_csproj_with_parent_include_accepted(self) -> None:
        resource = RESOURCE.replace('Include="payload.zip"', 'Include="..\\payload.zip"')
        shell, project = self.make_shell(CSPROJ.format(extra=resource), sub="MuseGadgetWin")
        dest = build_mod.check_csproj_payload_resource(project, shell)
        self.assertEqual(dest, (shell / "payload.zip").resolve())

    def test_missing_resource_stops_with_snippet(self) -> None:
        shell, project = self.make_shell(CSPROJ.format(extra=""))
        with self.assertRaises(ap.PackagingError) as ctx:
            build_mod.check_csproj_payload_resource(project, shell)
        self.assertIn("does not embed payload.zip", str(ctx.exception))
        self.assertIn('LogicalName="payload.zip"', str(ctx.exception))

    def test_wrong_logical_name_stops(self) -> None:
        shell, project = self.make_shell(
            CSPROJ.format(extra=RESOURCE.replace('LogicalName="payload.zip"', 'LogicalName="Muse.payload.zip"'))
        )
        with self.assertRaises(ap.PackagingError) as ctx:
            build_mod.check_csproj_payload_resource(project, shell)
        self.assertIn("LogicalName", str(ctx.exception))

    def test_multiple_csproj_requires_a_pick(self) -> None:
        shell, _ = self.make_shell(CSPROJ.format(extra=RESOURCE))
        write(shell / "Helper" / "Helper.csproj", CSPROJ.format(extra=""))
        with self.assertRaises(ap.PackagingError) as ctx:
            build_mod.find_csproj(shell)
        self.assertIn("--csproj", str(ctx.exception))

    def test_uncached_windows_target_fails_offline(self) -> None:
        shell, project = self.make_shell(
            CSPROJ.format(extra=RESOURCE).replace("19041", "18362")
        )
        with self.assertRaises(ap.PackagingError) as ctx:
            build_mod.check_target_framework_cached(project, self.vendor)
        self.assertIn("10.0.18362", str(ctx.exception))
        self.assertIn("no network", str(ctx.exception))


class DotnetCommandTests(unittest.TestCase):
    def test_offline_restore_then_untrimmed_single_file_publish(self) -> None:
        restore, publish = build_mod.dotnet_commands(
            Path("/x/dotnet"), Path("/x/shell/App.csproj"), Path("/x/out/publish")
        )
        self.assertEqual(restore[1], "restore")
        self.assertIn("--ignore-failed-sources", restore)
        self.assertIn("--configfile", restore)
        self.assertTrue(restore[restore.index("--configfile") + 1].endswith("nuget.offline.config"))
        self.assertEqual(publish[1], "publish")
        for flag in ("--no-restore", "-p:PublishSingleFile=true",
                     "-p:EnableCompressionInSingleFile=true", "-p:PublishTrimmed=false"):
            self.assertIn(flag, publish)
        self.assertNotIn("-p:PublishTrimmed=true", publish)
        self.assertFalse(any("http" in arg for arg in restore + publish))

    def test_offline_config_clears_sources(self) -> None:
        import xml.etree.ElementTree as ET

        ET.parse(PACKAGING / "nuget.offline.config")  # NuGet rejects bad XML
        text = (PACKAGING / "nuget.offline.config").read_text(encoding="utf-8")
        self.assertIn("<clear />", text)
        self.assertNotIn("nuget.org", text)


if __name__ == "__main__":
    unittest.main(verbosity=2)
