#!/usr/bin/env python3
"""Offline build: payload.zip -> C# shell embedded resource -> single exe.

OFFLINE ONLY. No GitHub, no NuGet, no web request of any kind:

  * the payload comes from carbon-port/vendor-cache/ (assemble_payload.py);
  * `dotnet restore` runs with packaging/nuget.offline.config, which clears
    every package source, plus --ignore-failed-sources, so it can only use
    packs already in vendor-cache/nuget/ and fails loudly if one is absent;
  * `dotnet publish` then runs with --no-restore;
  * telemetry / first-run experience are opted out in the environment.

Convention the shell must meet (checked here, never assumed)
-------------------------------------------------------------
  * Shell project: a .csproj somewhere under carbon-port/windows/shell/
    (found at build time; more than one = pass --csproj).
  * Payload location: carbon-port/windows/shell/payload.zip -- this script
    places the freshly assembled zip exactly there.
  * The .csproj embeds it with LogicalName "payload.zip", e.g. for a
    project file directly in windows/shell/:

        <ItemGroup>
          <EmbeddedResource Include="payload.zip" LogicalName="payload.zip" />
        </ItemGroup>

    (a project in a subfolder uses Include="..\\payload.zip"; what matters
    is that the Include resolves to windows/shell/payload.zip). The shell
    reads it via Assembly.GetManifestResourceStream("payload.zip"),
    extracts it once per version under %LocalAppData%, and launches
    python\\pythonw.exe -I -m musegadget with stdout/stderr redirected to
    a log. If the .csproj does not declare that resource, this script
    stops and prints the snippet above instead of publishing an exe with
    no engine inside.

Publish shape (v0.2.x lessons): Release, win-x64, self-contained,
PublishSingleFile, EnableCompressionInSingleFile, and NO TRIMMING
(PublishTrimmed=false -- trimming killed the COM that WinRT Bluetooth
needs in v0.2.0).

An incomplete engine stops the build (see assemble_payload.py).
--allow-incomplete-dev builds a marked dev exe for packaging work only;
it is not a runnable product and must never be released.
"""

from __future__ import annotations

import argparse
import json
import os
import re
import shutil
import subprocess
import sys
import xml.etree.ElementTree as ET
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from assemble_payload import (  # noqa: E402
    CARBON_PORT,
    DEFAULT_ENGINE,
    DEFAULT_VENDOR,
    PACKAGING_DIR,
    PackagingError,
    assemble_payload,
    scan_secrets,
    sha256_file,
)

DEFAULT_SHELL = CARBON_PORT / "windows" / "shell"
DEFAULT_OUT = PACKAGING_DIR / "out"
OFFLINE_CONFIG = PACKAGING_DIR / "nuget.offline.config"
DEFAULT_DOTNET = Path.home() / "workspace" / "dotnet" / "dotnet"

CSPROJ_SNIPPET = """\
  <ItemGroup>
    <EmbeddedResource Include="payload.zip" LogicalName="payload.zip" />
  </ItemGroup>"""


# --------------------------------------------------------------------------
# Shell discovery + contract checks
# --------------------------------------------------------------------------

def find_csproj(shell: Path = DEFAULT_SHELL, explicit: Path | None = None) -> Path:
    if explicit is not None:
        explicit = Path(explicit)
        if not explicit.is_file():
            raise PackagingError(f"--csproj {explicit} does not exist")
        return explicit
    shell = Path(shell)
    if not shell.is_dir():
        raise PackagingError(
            f"shell not found: expected the C# shell under {shell}. Nothing "
            "was built. If the shell worker has not created it yet, this is "
            "that blocker, not a packaging defect."
        )
    found = sorted(
        p for p in shell.rglob("*.csproj")
        if "bin" not in p.parts and "obj" not in p.parts
    )
    if not found:
        raise PackagingError(
            f"no .csproj under {shell} (bin/obj excluded). The shell is not "
            "ready to build; nothing was built."
        )
    if len(found) > 1:
        listing = "\n  ".join(str(p) for p in found)
        raise PackagingError(
            f"more than one .csproj under {shell}; pass --csproj to pick the "
            f"app project:\n  {listing}"
        )
    return found[0]


def _local(tag: str) -> str:
    return tag.rsplit("}", 1)[-1]


def check_csproj_payload_resource(csproj: Path, shell: Path = DEFAULT_SHELL) -> Path:
    """Verify the csproj embeds <shell>/payload.zip as LogicalName payload.zip.

    Returns the payload path the build must place the zip at.
    """
    csproj, shell = Path(csproj), Path(shell)
    expected = (shell / "payload.zip").resolve()
    try:
        root = ET.parse(csproj).getroot()
    except ET.ParseError as exc:
        raise PackagingError(f"{csproj} is not valid XML: {exc}") from exc

    # The real shell uses Include="$(PayloadZip)" with a PropertyGroup
    # default of payload.zip (override: -p:PayloadZip=...). Resolve simple
    # $(Property) references from the csproj's own properties before judging
    # -- a literal "payload.zip" search rejects the actual shell.
    properties = {}
    for elem in root.iter():
        if _local(elem.tag) == "PropertyGroup":
            for child in elem:
                if child.text and child.text.strip():
                    properties.setdefault(_local(child.tag), child.text.strip())

    def expand(value: str) -> str:
        return re.sub(r"\$\((\w+)\)", lambda m: properties.get(m.group(1), m.group(0)), value)

    seen: list[str] = []
    for elem in root.iter():
        if _local(elem.tag) != "EmbeddedResource":
            continue
        include = expand(elem.get("Include") or elem.get("Update") or "")
        if "payload.zip" not in include.replace("\\", "/"):
            continue
        seen.append(include)
        logical = elem.get("LogicalName")
        if logical is None:  # child element form
            for child in elem:
                if _local(child.tag) == "LogicalName":
                    logical = (child.text or "").strip()
        resolved = (csproj.parent / include.replace("\\", "/")).resolve()
        if resolved != expected:
            raise PackagingError(
                f"{csproj} embeds {include!r}, which resolves to {resolved}, "
                f"but the packaging convention is {expected}. Fix the Include "
                "(or the convention, in build.py and the shell together) -- "
                "refusing to guess where the payload belongs."
            )
        if logical != "payload.zip":
            raise PackagingError(
                f"{csproj} embeds payload.zip but LogicalName is {logical!r}, "
                "not 'payload.zip'. The shell loads "
                'GetManifestResourceStream("payload.zip"); set '
                'LogicalName="payload.zip".'
            )
        return expected
    raise PackagingError(
        f"{csproj} does not embed payload.zip as an EmbeddedResource"
        + (f" (saw: {seen})" if seen else "")
        + ". Add this to the project (adjust the relative path so it resolves "
        f"to {expected}), then re-run:\n{CSPROJ_SNIPPET}\n"
        "Nothing was published -- an exe without the engine inside is worse "
        "than no exe."
    )


def check_target_framework_cached(csproj: Path, vendor: Path = DEFAULT_VENDOR) -> str | None:
    """Fail clearly when the shell's Windows TFM has no cached ref pack.

    The vendor cache holds the 10.0.19041 ref pack (probe-verified). A shell
    retargeted to e.g. net8.0-windows10.0.18362.0 (see WINRT-BLE-NOTES.md)
    cannot restore offline until that ref pack is cached in a later,
    network-allowed run -- say so instead of letting restore emit a wall
    of NuGet errors, and never reach for the network here.
    """
    # Parse the TargetFramework ELEMENT only: the real csproj's comments
    # mention net8.0-windows10.0.18362.0 (why it is not used) before the
    # element, so a whole-file regex finds 18362 and refuses a good shell.
    try:
        root = ET.parse(csproj).getroot()
    except ET.ParseError as exc:
        raise PackagingError(f"{csproj} is not valid XML: {exc}") from exc
    tfm = next(((e.text or "").strip() for e in root.iter()
                if _local(e.tag) in ("TargetFramework", "TargetFrameworks")), "")
    match = re.search(r"windows(10\.0\.(\d+))(?:\.\d+)?", tfm)
    if not match:
        return None
    wanted = match.group(1)  # e.g. 10.0.19041
    ref_dir = Path(vendor) / "nuget" / "microsoft.windows.sdk.net.ref"
    cached = sorted(p.name for p in ref_dir.iterdir()) if ref_dir.is_dir() else []
    if not any(name.startswith(wanted) for name in cached):
        raise PackagingError(
            f"{csproj} targets Windows {wanted}, but the offline vendor cache "
            f"has no microsoft.windows.sdk.net.ref {wanted}.* pack "
            f"(cached: {cached or 'none'}). This build makes no network "
            "request. Either cache that ref pack in a later network-allowed "
            "run, or keep the TFM the cache supports (with "
            "SupportedOSPlatformVersion if older Windows must run it) -- "
            "that is a shell decision, recorded in RESUME.md."
        )
    return wanted


# --------------------------------------------------------------------------
# dotnet, offline
# --------------------------------------------------------------------------

def dotnet_env(vendor: Path = DEFAULT_VENDOR) -> dict[str, str]:
    vendor = Path(vendor)
    env = dict(os.environ)
    env.update(
        TMPDIR=str(vendor / "tmp"),
        NUGET_PACKAGES=str(vendor / "nuget"),
        DOTNET_CLI_HOME=str(vendor / "dotnet-home"),
        PIP_CACHE_DIR=str(vendor / "pip-cache"),
        DOTNET_CLI_TELEMETRY_OPTOUT="1",
        DOTNET_NOLOGO="1",
        DOTNET_SKIP_FIRST_TIME_EXPERIENCE="1",
    )
    for key in ("TMPDIR", "DOTNET_CLI_HOME"):
        Path(env[key]).mkdir(parents=True, exist_ok=True)
    return env


def dotnet_commands(dotnet: Path, csproj: Path, publish_dir: Path) -> list[list[str]]:
    """The exact offline restore + publish commands (unit-tested)."""
    restore = [
        str(dotnet), "restore", str(csproj),
        "-r", "win-x64",
        "--configfile", str(OFFLINE_CONFIG),  # clears every source
        "--ignore-failed-sources",
    ]
    publish = [
        str(dotnet), "publish", str(csproj),
        "-c", "Release", "-r", "win-x64",
        "--self-contained", "true",
        "--no-restore",
        "-p:PublishSingleFile=true",
        "-p:EnableCompressionInSingleFile=true",
        "-p:PublishTrimmed=false",  # v0.2.0: trimming kills WinRT/COM
        "-o", str(publish_dir),
    ]
    return [restore, publish]


def _run(command: list[str], env: dict[str, str]) -> None:
    print("+", " ".join(command))
    result = subprocess.run(command, env=env)
    if result.returncode != 0:
        raise PackagingError(
            f"command failed with exit {result.returncode}: {' '.join(command)}\n"
            "Offline build: if restore says a pack is missing, the vendor "
            "cache is incomplete for this shell -- cache it in a later "
            "network-allowed run, do not add a source here."
        )


def build(
    engine: Path = DEFAULT_ENGINE,
    vendor: Path = DEFAULT_VENDOR,
    shell: Path = DEFAULT_SHELL,
    csproj: Path | None = None,
    out: Path = DEFAULT_OUT,
    dotnet: Path | None = None,
    allow_incomplete_dev: bool = False,
) -> dict:
    engine, vendor, shell, out = Path(engine), Path(vendor), Path(shell), Path(out)
    project = find_csproj(shell, csproj)
    payload_dest = check_csproj_payload_resource(project, shell)
    tfm = check_target_framework_cached(project, vendor)
    findings = scan_secrets(shell)  # .cs/.csproj too; bin/obj skipped
    if findings:
        raise PackagingError(
            "secret-shaped content in the shell tree; refusing to build "
            "(values withheld):\n  " + "\n  ".join(findings))

    marker = assemble_payload(
        engine=engine,
        vendor=vendor,
        output=out / "payload.zip",
        allow_incomplete_dev=allow_incomplete_dev,
    )
    # Place the fresh payload where the shell expects it (atomic replace).
    payload_dest.parent.mkdir(parents=True, exist_ok=True)
    staged = payload_dest.with_suffix(".zip.tmp")
    shutil.copy2(out / "payload.zip", staged)
    staged.replace(payload_dest)

    dotnet = Path(dotnet) if dotnet else (
        DEFAULT_DOTNET if DEFAULT_DOTNET.is_file() else Path(shutil.which("dotnet") or "dotnet")
    )
    publish_dir = out / "publish"
    if publish_dir.exists():
        shutil.rmtree(publish_dir)  # never judge a stale exe from an old run
    env = dotnet_env(vendor)
    for command in dotnet_commands(dotnet, project, publish_dir):
        _run(command, env)

    exes = sorted(publish_dir.glob("*.exe"))
    if len(exes) != 1:
        raise PackagingError(
            f"expected exactly one .exe in {publish_dir}, found "
            f"{[p.name for p in exes] or 'none'}"
        )
    exe = exes[0]
    if exe.stat().st_size <= marker["payload_bytes"]:
        raise PackagingError(
            f"{exe} ({exe.stat().st_size:,} B) is not larger than payload.zip "
            f"({marker['payload_bytes']:,} B) -- the payload cannot be embedded "
            "in it. Refusing to call this a build."
        )
    manifest = {
        "status": marker["status"],
        "incomplete": marker["incomplete"],
        "warning": marker["warning"],
        "csproj": str(project),
        "windows_target": tfm,
        "payload": {
            "path": str(payload_dest),
            "bytes": marker["payload_bytes"],
            "sha256": marker["payload_sha256"],
            "files": marker["payload_file_count"],
        },
        "exe": {
            "path": str(exe),
            "bytes": exe.stat().st_size,
            "sha256": sha256_file(exe),
        },
        "missing_critical": marker["missing_critical"],
        "missing_baseline": marker["missing_baseline"],
        "missing_other_upstream": marker["missing_other_upstream"],
        "unexpected_engine_files": marker["unexpected_engine_files"],
        "engine_files": marker["engine_files"],
        "license": marker["license"],
        "dependency_note": marker["dependency_note"],
        "wheels": marker["wheels"],
        "python": marker["python"],
        "windows_verified": False,  # cross-built on Linux; first run is the Acer
        "publish": "Release win-x64 self-contained single-file compressed, PublishTrimmed=false, offline restore (no sources) + publish --no-restore",
    }
    (out / "build-manifest.json").write_text(
        json.dumps(manifest, indent=2, sort_keys=True) + "\n", encoding="utf-8"
    )
    return manifest


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--engine", type=Path, default=DEFAULT_ENGINE)
    parser.add_argument("--vendor-cache", type=Path, default=DEFAULT_VENDOR)
    parser.add_argument("--shell", type=Path, default=DEFAULT_SHELL)
    parser.add_argument("--csproj", type=Path, default=None)
    parser.add_argument("--out", type=Path, default=DEFAULT_OUT)
    parser.add_argument("--dotnet", type=Path, default=None)
    parser.add_argument(
        "--allow-incomplete-dev",
        action="store_true",
        help="build a clearly marked INCOMPLETE dev exe; never runnable, never released",
    )
    args = parser.parse_args(argv)
    try:
        manifest = build(
            engine=args.engine, vendor=args.vendor_cache, shell=args.shell,
            csproj=args.csproj, out=args.out, dotnet=args.dotnet,
            allow_incomplete_dev=args.allow_incomplete_dev,
        )
    except PackagingError as exc:
        print(f"ERROR: {exc}", file=sys.stderr)
        return 2
    if manifest["incomplete"]:
        print(manifest["warning"])
    for label in ("payload", "exe"):
        item = manifest[label]
        print(f"{label}: {item['bytes']:,} B  sha256={item['sha256']}\n  -> {item['path']}")
    print(f"status: {manifest['status']}  (manifest: {args.out / 'build-manifest.json'})")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
