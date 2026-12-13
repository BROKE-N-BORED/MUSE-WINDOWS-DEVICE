#!/usr/bin/env python3
"""Assemble the offline Windows payload: cached CPython + wheels + engine.

OFFLINE ONLY. This script makes no network request of any kind. Everything
it consumes must already be on disk:

  * CPython:  <vendor-cache>/nuget/python/<version>/tools/   (PSF NuGet pkg)
  * Wheels:   <vendor-cache>/wheels/*.whl                    (win_amd64)
  * Engine:   carbon-port/windows/engine/src/musegadget/     (the port)

Payload layout inside payload.zip:

  PAYLOAD.json                                  marker (see below)
  LICENSE                                       Apache-2.0 (musegadget)
  python/pythonw.exe, python/python312.dll, ... CPython, standard layout
  python/Lib/...                                stdlib (no ensurepip)
  python/Lib/site-packages/<wheel contents>     cryptography, websockets, ...
  python/Lib/site-packages/musegadget/...       the engine, carbon copy

Completeness gate (XP coherent tree, 2026-12-13)
-------------------------------------------------
The source of truth is now the approved XP installed source at
``carbon-port/xp-installed/musegadget``: exactly 49 files (46 ``.py`` plus
``data/guide.md``, ``data/requirements.lock`` and the Linux systemd unit
``data/musegadget.service``). It has NO ``server_hosts.py`` and NO
``error_report.py`` -- those came from a newer upstream ref and must not be
mixed into this coherent tree. The earlier GitHub-429 inventory is history,
not the gate.

"Expected" = those 49 files, minus the one Linux-only systemd unit, plus
the Windows-only ``_platform.py`` = 49 shipped engine files (47 ``.py`` +
guide + lock). A final payload is REFUSED if any expected file is missing
OR any unexpected file is present (stale newer-upstream modules included);
only expected files are ever copied, so the systemd unit and stray files
cannot ship even in a dev payload. If the engine legitimately adds a module,
add it to EXPECTED_ENGINE_FILES below in the same change, with the reason.
The only way past the gate is --allow-incomplete-dev, clearly marked.

The Apache-2.0 LICENSE (windows/engine/LICENSE, else
upstream-pristine/LICENSE) is required and shipped at the payload root
(extracted beside python/, visible in the app folder) and inside the
musegadget package. CPython's own python/LICENSE.txt ships too.

Dependency honesty: XP data/requirements.lock pins only websockets
(17.1 for Python >=3.11) and does not list cryptography at all (the Linux
install evidently got it elsewhere). The offline cache holds websockets
17.4 + cryptography 51.0.1 (+cffi/pycparser); no network is available to
this build to fetch 17.1. PAYLOAD.json records the actual wheels shipped;
do not claim lock-exact dependencies.

Secrets gate
------------
The engine tree is scanned for high-confidence secret shapes (private keys,
GitHub/AWS/Slack tokens, long literal token/secret/password assignments,
.env / key files). A finding refuses the payload in EVERY mode, dev
included. Findings name the file, rule and line only -- never the value.
A real SDK token belongs to the laptop owner's account and must never be
baked into a payload.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import re
import shutil
import sys
import tempfile
import zipfile
from dataclasses import dataclass, field
from pathlib import Path, PurePosixPath

PACKAGING_DIR = Path(__file__).resolve().parent
CARBON_PORT = PACKAGING_DIR.parents[1]  # windows/packaging -> carbon-port
DEFAULT_ENGINE = CARBON_PORT / "windows" / "engine" / "src" / "musegadget"
DEFAULT_VENDOR = CARBON_PORT / "vendor-cache"
DEFAULT_OUTPUT = PACKAGING_DIR / "out" / "payload.zip"

# --------------------------------------------------------------------------
# Expected engine tree: XP installed source (xp-installed/musegadget, 49
# files) - data/musegadget.service + _platform.py = 49 shipped files.
# Verified against the XP listing 2026-12-13; a packaging test re-checks
# this list against xp-installed/ whenever that tree is present.
# --------------------------------------------------------------------------

# Pairing/link core of the XP tree, plus doctor and the device guide.
# Missing any of these = the engine cannot even start its pairing / link
# paths. (No error_report.py in the XP tree.)
CRITICAL_ENGINE_FILES = (
    "pair.py",
    "pairing.py",
    "streaming.py",
    "tls.py",
    "muse_turn.py",
    "reaper.py",
    "network.py",
    "doctor.py",
    "data/guide.md",
)

# Rest of the XP core plus the one Windows-only module. ble_server.py is
# BlueZ/D-Bus on Linux; on Windows the file at this path is the adapter
# that spawns the WinRT helper, keeping the same interface. (No
# server_hosts.py in the XP tree.)
BASELINE_ENGINE_FILES = (
    "__init__.py",
    "__main__.py",
    "ble_framing.py",
    "ble_server.py",
    "ble_setup.py",
    "cli.py",
    "commands.py",
    "config.py",
    "device_guide.py",
    "executor.py",
    "fileops.py",
    "identity.py",
    "link_client.py",
    "muse_api.py",
    "_platform.py",  # Windows-only; the single addition to the XP tree
    "service.py",
    "noise/__init__.py",
    "noise/_proto.py",
    "noise/envelope.py",
    "noise/framing.py",
    "noise/noise_xx.py",
    "noise/transport.py",
)

# The rest of the XP tree (voice/wakeword/rtc/terminal + the lock file).
# Presence forces a conscious port-or-honest-stub decision per module;
# absence must not slip into a "final" payload unnoticed.
OTHER_UPSTREAM_ENGINE_FILES = (
    "terminal_chat.py",
    "terminal_chat_ui.py",
    "video_call.py",
    "voice_audio.py",
    "voice_call.py",
    "voice_gate.py",
    "voice_video.py",
    "wakeword.py",
    "wakeword_check.py",
    "wakeword_input.py",
    "rtc/__init__.py",
    "rtc/join.py",
    "rtc/media.py",
    "rtc/opus.py",
    "rtc/rtp.py",
    "rtc/srtp.py",
    "rtc/stun.py",
    "data/requirements.lock",
)

EXPECTED_ENGINE_FILES = (
    CRITICAL_ENGINE_FILES + BASELINE_ENGINE_FILES + OTHER_UPSTREAM_ENGINE_FILES
)

# The one XP file not shipped: a systemd unit (root service, /opt paths,
# Restart=always). Windows runs per-user from the GUI / HKCU Run key, so
# shipping it would only misdescribe the product. The XP tree has no
# OpenRC/dinit units. Excluded files may sit in the engine tree; they are
# never copied into the payload.
LINUX_ONLY_EXCLUSIONS = (
    "data/musegadget.service",  # systemd unit
)

REQUIRED_WHEEL_PREFIXES = ("cryptography-", "websockets-", "cffi-", "pycparser-")
REQUIRED_PYTHON_FILES = (
    "pythonw.exe",
    "python.exe",
    "python312.dll",
    "python3.dll",
    "vcruntime140.dll",
    "Lib/site.py",
    "LICENSE.txt",  # CPython licence ships with CPython
)

SKIP_TOP = {"include", "libs"}  # C headers / import libs: build-only
SKIP_LIB = {"ensurepip"}  # pip bootstrap: not shipped
FIXED_ZIP_TIME = (2026, 1, 1, 0, 0, 0)  # reproducible zip bytes


class PackagingError(RuntimeError):
    """A clear, actionable packaging failure (no traceback needed)."""


@dataclass
class CompletenessReport:
    engine: Path
    missing_critical: list[str] = field(default_factory=list)
    missing_baseline: list[str] = field(default_factory=list)
    missing_other: list[str] = field(default_factory=list)
    unexpected: list[str] = field(default_factory=list)

    @property
    def missing(self) -> list[str]:
        return self.missing_critical + self.missing_baseline + self.missing_other

    @property
    def complete(self) -> bool:
        return not self.missing and not self.unexpected

    def describe(self) -> str:
        if self.complete:
            return f"engine complete: all {len(EXPECTED_ENGINE_FILES)} expected files present in {self.engine}"
        lines = [f"engine INCOMPLETE: {len(self.missing)} expected file(s) missing, "
                 f"{len(self.unexpected)} unexpected file(s) present in {self.engine}"]
        for title, items in (
            ("missing CRITICAL (pairing/link cannot run without these)", self.missing_critical),
            ("missing baseline (obtained upstream source)", self.missing_baseline),
            ("missing other upstream (port or honest stub still owed)", self.missing_other),
        ):
            if items:
                lines.append(f"  {title}:")
                lines.extend(f"    - musegadget/{name}" for name in items)
        if self.unexpected:
            lines.append("  unexpected (not in the XP tree + _platform.py; stale "
                         "newer-upstream modules such as server_hosts.py / "
                         "error_report.py must be deleted, or a legitimate new "
                         "module added to EXPECTED_ENGINE_FILES with its reason):")
            lines.extend(f"    - musegadget/{name}" for name in self.unexpected)
        return "\n".join(lines)


def check_completeness(engine: Path) -> CompletenessReport:
    engine = Path(engine)
    if not engine.is_dir():
        raise PackagingError(
            "engine not found: expected the ported package at "
            f"{engine} (carbon-port/windows/engine/src/musegadget). "
            "Nothing was built. If the engine worker has not created it "
            "yet, this is that blocker, not a packaging defect."
        )
    def missing(names: tuple[str, ...]) -> list[str]:
        return [n for n in names if not (engine / n).is_file()]

    actual = {
        p.relative_to(engine).as_posix()
        for p in engine.rglob("*") if p.is_file()
        and "__pycache__" not in p.relative_to(engine).parts
        and p.suffix not in {".pyc", ".pyo"} and p.name != ".DS_Store"
    }
    return CompletenessReport(
        engine=engine,
        missing_critical=missing(CRITICAL_ENGINE_FILES),
        missing_baseline=missing(BASELINE_ENGINE_FILES),
        missing_other=missing(OTHER_UPSTREAM_ENGINE_FILES),
        unexpected=sorted(actual - set(EXPECTED_ENGINE_FILES) - set(LINUX_ONLY_EXCLUSIONS)),
    )


# --------------------------------------------------------------------------
# Secrets scan (engine tree only; vendor binaries are PSF/wheel artifacts)
# --------------------------------------------------------------------------

_SECRET_RULES: tuple[tuple[str, re.Pattern[str]], ...] = (
    ("private-key", re.compile(r"-----BEGIN (?:[A-Z ]+ )?PRIVATE KEY-----")),
    ("github-token", re.compile(r"\b(?:ghp|gho|ghu|ghs|ghr)_[A-Za-z0-9]{20,}\b")),
    ("github-pat", re.compile(r"\bgithub_pat_[A-Za-z0-9_]{20,}\b")),
    ("aws-access-key", re.compile(r"\bAKIA[0-9A-Z]{16}\b")),
    ("slack-token", re.compile(r"\bxox[baprs]-[A-Za-z0-9-]{10,}\b")),
    # A real Muse SDK token: mgst_ + 43 base64url chars (XP config.py).
    # The code's own "mgst_..." placeholder and regex do not match this.
    ("muse-sdk-token", re.compile(r"\bmgst_[A-Za-z0-9_-]{20,}\b")),
    (
        "literal-credential-assignment",
        re.compile(
            r"""(?ix)
            \b(?:sdk[_-]?token|api[_-]?key|access[_-]?token|auth[_-]?token|
                 client[_-]?secret|password|passwd|secret)\b
            \s*[:=]\s*
            (['"])(?!\s*(?:\1|none\1|null\1|changeme|placeholder|example|test|xxx|\.\.\.))
            [^'"\s]{16,}\1
            """
        ),
    ),
)

_SECRET_FILENAMES = re.compile(
    r"(?i)(^\.env(?:\..*)?$|^id_rsa.*$|\.key$|\.p12$|\.pfx$|"
    r"^credentials(?:\.json)?$|^sdk_token$|^.*[_-]token\.(?:txt|json)$)"
)
_TEXT_SUFFIXES = {".py", ".md", ".txt", ".json", ".toml", ".cfg", ".ini", ".lock", ".sh", ".ps1", ".bat", ".pem", ".cs", ".csproj", ".config", ""}


def scan_secrets(root: Path) -> list[str]:
    """Return 'path:line rule' findings. Never includes the matched value."""
    root = Path(root)
    findings: list[str] = []
    for path in sorted(p for p in root.rglob("*") if p.is_file()):
        rel = path.relative_to(root).as_posix()
        if {"__pycache__", "bin", "obj"} & set(path.parts):
            continue
        if _SECRET_FILENAMES.search(path.name):
            findings.append(f"{rel}: secret-shaped filename")
            continue
        if path.suffix.lower() not in _TEXT_SUFFIXES:
            continue
        try:
            text = path.read_text(encoding="utf-8", errors="strict")
        except (UnicodeDecodeError, OSError):
            continue
        for lineno, line in enumerate(text.splitlines(), 1):
            for rule, pattern in _SECRET_RULES:
                if pattern.search(line):
                    findings.append(f"{rel}:{lineno} {rule}")
    return findings


# --------------------------------------------------------------------------
# Assembly
# --------------------------------------------------------------------------

def find_python_tools(vendor: Path) -> Path:
    base = Path(vendor) / "nuget" / "python"
    candidates = sorted(p / "tools" for p in base.iterdir() if (p / "tools").is_dir()) if base.is_dir() else []
    if not candidates:
        raise PackagingError(
            f"cached CPython not found under {base}/<version>/tools. "
            "Offline build: this script will not download it. See "
            "carbon-port/PACKAGING-NOTES.md for how the cache was made."
        )
    preferred = [c for c in candidates if c.parent.name == "3.12.10"]
    tools = preferred[0] if preferred else candidates[-1]
    absent = [n for n in REQUIRED_PYTHON_FILES if not (tools / n).is_file()]
    if absent:
        raise PackagingError(f"cached CPython at {tools} is incomplete, missing: {', '.join(absent)}")
    return tools


def find_wheels(vendor: Path) -> list[Path]:
    wheel_dir = Path(vendor) / "wheels"
    wheels = sorted(wheel_dir.glob("*.whl")) if wheel_dir.is_dir() else []
    absent = [p for p in REQUIRED_WHEEL_PREFIXES if not any(w.name.startswith(p) for w in wheels)]
    if absent:
        raise PackagingError(
            f"required wheel(s) missing from {wheel_dir}: {', '.join(absent)}*.whl. "
            "Offline build: this script will not download them."
        )
    return wheels


def _copy_python(tools: Path, pydir: Path) -> None:
    pydir.mkdir(parents=True)
    for item in sorted(tools.iterdir()):
        if item.name in SKIP_TOP:
            continue
        if item.is_dir():
            def ignore(directory: str, names: list[str]) -> list[str]:
                d = Path(directory)
                out = [n for n in names if n == "__pycache__"]
                if d == tools / "Lib":
                    out += [n for n in names if n in SKIP_LIB]
                if d == tools / "Lib" / "site-packages":
                    out += [n for n in names if n == "pip" or n.startswith("pip-")]
                return out

            shutil.copytree(item, pydir / item.name, ignore=ignore)
        else:
            shutil.copy2(item, pydir / item.name)


def _unpack_wheel(wheel: Path, site_packages: Path) -> None:
    """A wheel is a zip of site-packages layout -- after path validation."""
    with zipfile.ZipFile(wheel) as zf:
        for info in zf.infolist():
            name = info.filename
            parts = PurePosixPath(name).parts
            if name.startswith(("/", "\\")) or ".." in parts or re.match(r"^[A-Za-z]:", name):
                raise PackagingError(f"{wheel.name}: unsafe member path {name!r}; refusing to unpack")
            if any(part.endswith(".data") for part in parts):
                raise PackagingError(
                    f"{wheel.name}: contains {name!r} (.data/scripts or similar). "
                    "Plain unzip into site-packages is not correct for this wheel; "
                    "handle it deliberately before shipping."
                )
        zf.extractall(site_packages)


def _copy_engine(engine: Path, dest: Path) -> list[str]:
    """Copy EXPECTED files only: the Linux systemd unit, caches and any
    stray/stale module can never ship, even in a dev payload."""
    copied: list[str] = []
    for name in sorted(EXPECTED_ENGINE_FILES):
        path = engine / name
        if not path.is_file():
            continue  # dev payload; the gate already refused a final one
        target = dest / name
        target.parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(path, target)
        copied.append(name)
    return copied


def find_license(engine: Path) -> Path:
    """Apache-2.0 LICENSE: windows/engine/LICENSE, else the pristine copy."""
    candidates = [Path(engine).parents[1] / "LICENSE",
                  CARBON_PORT / "upstream-pristine" / "LICENSE"]
    for candidate in candidates:
        if candidate.is_file() and "Apache License" in candidate.read_text(
                encoding="utf-8", errors="replace")[:200]:
            return candidate
    raise PackagingError(
        "Apache-2.0 LICENSE not found (looked at "
        + ", ".join(str(c) for c in candidates)
        + "); refusing to ship musegadget without its licence.")


def sha256_file(path: Path) -> str:
    digest = hashlib.sha256()
    with open(path, "rb") as fh:
        for chunk in iter(lambda: fh.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def assemble_payload(
    engine: Path = DEFAULT_ENGINE,
    vendor: Path = DEFAULT_VENDOR,
    output: Path = DEFAULT_OUTPUT,
    allow_incomplete_dev: bool = False,
) -> dict:
    """Build payload.zip. Returns the marker/manifest dict.

    Raises PackagingError -- writing nothing -- when the engine is absent,
    when it is incomplete and allow_incomplete_dev is False, when a secret
    shape is found, or when the vendor cache is incomplete.
    """
    engine, vendor, output = Path(engine), Path(vendor), Path(output)
    report = check_completeness(engine)
    if not report.complete and not allow_incomplete_dev:
        raise PackagingError(
            report.describe()
            + "\nREFUSING to write a final payload. The gate is the XP tree "
            "(xp-installed/musegadget) minus the systemd unit plus _platform.py. "
            "For local packaging work only, re-run with --allow-incomplete-dev "
            "(the payload will be marked incomplete and is NOT runnable)."
        )
    findings = scan_secrets(engine)
    if findings:
        raise PackagingError(
            "secret-shaped content in the engine tree; refusing to build any "
            "payload (values withheld):\n  " + "\n  ".join(findings)
        )
    tools = find_python_tools(vendor)
    wheels = find_wheels(vendor)
    license_path = find_license(engine)

    incomplete = not report.complete
    marker = {
        "status": "incomplete-dev" if incomplete else "complete",
        "incomplete": incomplete,
        "warning": (
            "INCOMPLETE DEV PAYLOAD - NOT A RUNNABLE PRODUCT. The engine "
            "does not match the XP tree + _platform.py gate; see "
            "missing_critical / unexpected_engine_files."
            if incomplete
            else None
        ),
        "missing_critical": report.missing_critical,
        "missing_baseline": report.missing_baseline,
        "missing_other_upstream": report.missing_other,
        "unexpected_engine_files": report.unexpected,
        "linux_only_exclusions": list(LINUX_ONLY_EXCLUSIONS),
        "license": "LICENSE (payload root) + python/Lib/site-packages/musegadget/LICENSE",
        "dependency_note": ("XP requirements.lock pins websockets 17.1 and does "
                            "not list cryptography; the wheels list above is what "
                            "the offline cache actually shipped -- not lock-exact"),
        "python": tools.parent.name,
        "wheels": [w.name for w in wheels],
        "engine_package": "python/Lib/site-packages/musegadget",
        "entry": "python/pythonw.exe -I -m musegadget",
    }

    output.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(prefix="payload-stage-", dir=output.parent) as tmp:
        stage = Path(tmp)
        pydir = stage / "python"
        _copy_python(tools, pydir)
        site_packages = pydir / "Lib" / "site-packages"
        site_packages.mkdir(parents=True, exist_ok=True)
        for wheel in wheels:
            _unpack_wheel(wheel, site_packages)
        marker["engine_files"] = _copy_engine(engine, site_packages / "musegadget")
        shutil.copy2(license_path, stage / "LICENSE")
        shutil.copy2(license_path, site_packages / "musegadget" / "LICENSE")
        (stage / "PAYLOAD.json").write_text(
            json.dumps(marker, indent=2, sort_keys=True) + "\n", encoding="utf-8"
        )
        files = sorted(p for p in stage.rglob("*") if p.is_file())
        tmp_zip = stage / "payload.zip.tmp"
        with zipfile.ZipFile(tmp_zip, "w", zipfile.ZIP_DEFLATED, compresslevel=9) as zf:
            for path in files:
                info = zipfile.ZipInfo(path.relative_to(stage).as_posix(), FIXED_ZIP_TIME)
                info.compress_type = zipfile.ZIP_DEFLATED
                info.external_attr = 0o100644 << 16
                zf.writestr(info, path.read_bytes(), compresslevel=9)
        tmp_zip.replace(output)  # atomic: a failed build never half-writes

    marker["payload_file"] = str(output)
    marker["payload_bytes"] = output.stat().st_size
    marker["payload_sha256"] = sha256_file(output)
    marker["payload_file_count"] = len(files)
    return marker


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--engine", type=Path, default=DEFAULT_ENGINE)
    parser.add_argument("--vendor-cache", type=Path, default=DEFAULT_VENDOR)
    parser.add_argument("--output", type=Path, default=DEFAULT_OUTPUT)
    parser.add_argument(
        "--allow-incomplete-dev",
        action="store_true",
        help="build a clearly marked INCOMPLETE dev payload despite missing "
        "modules; never a runnable or releasable product",
    )
    parser.add_argument("--check-only", action="store_true", help="report completeness and exit")
    args = parser.parse_args(argv)
    try:
        if args.check_only:
            report = check_completeness(args.engine)
            print(report.describe())
            return 0 if report.complete else 2
        marker = assemble_payload(
            engine=args.engine,
            vendor=args.vendor_cache,
            output=args.output,
            allow_incomplete_dev=args.allow_incomplete_dev,
        )
    except PackagingError as exc:
        print(f"ERROR: {exc}", file=sys.stderr)
        return 2
    if marker["incomplete"]:
        print(marker["warning"])
        print(f"  missing: {len(marker['missing_critical'] + marker['missing_baseline'] + marker['missing_other_upstream'])} file(s), listed in PAYLOAD.json inside the zip")
    print(
        f"payload.zip: {marker['payload_bytes']:,} B, {marker['payload_file_count']} files, "
        f"sha256={marker['payload_sha256']}\n  -> {marker['payload_file']}  [{marker['status']}]"
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
