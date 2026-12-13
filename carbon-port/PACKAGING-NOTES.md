# PACKAGING NOTES — CPython inside the C# double-click exe (prototype-verified 2026-12-13)

**Verdict: route works, and the simplest route is NOT the python.org embeddable
zip — it's the PSF's own NuGet `python` package.** No direct web download needed;
`dotnet restore` + `pip download` both work through the proxy. A real probe exe
with the payload embedded was cross-built on this VM: **88,815,615 B**, PE32+ GUI
x86-64. Not run on Windows (no Windows here) — first run is still Fauve's Acer.

VM: Python 3.12.3, pip 24.0, .NET SDK 8.0.428 at `~/workspace/dotnet/dotnet`.
Everything below lives in `carbon-port/vendor-cache/` (953 MB incl. NuGet runtime
packs, kept so the next publish is fast). `TMPDIR` was under vendor-cache throughout.

## 1. CPython — NuGet `python` 3.12.10 (worked, 11 s)

`vendor-cache/probe/probe.csproj` is a stub project whose only job is:

```xml
<ItemGroup><PackageDownload Include="python" Version="[3.12.10]" /></ItemGroup>
```

```bash
export VC=~/workspace/muse-gadget-windows/carbon-port/vendor-cache
export TMPDIR=$VC/tmp NUGET_PACKAGES=$VC/nuget DOTNET_CLI_HOME=$VC/dotnet-home
~/workspace/dotnet/dotnet package search python --exact-match   # 3.12.10 = newest 3.12; 3.13.x also there
~/workspace/dotnet/dotnet restore $VC/probe/probe.csproj
# -> $VC/nuget/python/3.12.10/  (nupkg 14,515,433 B, sha256 0eb85c2d…)
```

Nuspec: authors = Python Software Foundation, "Installs 64-bit Python", repo
github.com/Python/CPython. `tools/` = 39,179,342 B / 1,322 files, a **normal
full layout**, better than embeddable in every way that matters here:

- `python.exe`, `pythonw.exe` (PE32+ GUI x86-64), `python312.dll`, `python3.dll`
  (abi3 — cryptography's `_rust.pyd` imports this), **`vcruntime140.dll` +
  `vcruntime140_1.dll` included** (the embeddable zip explicitly does NOT ship the
  MS C runtime; UCRT `api-ms-win-crt-*` is inbox on Windows 10).
- Full loose `Lib/` (18,556,701 B, real .py, no `python312.zip`), `Lib/site.py`,
  `Lib/site-packages/` (pip 25.0.1 inside), `DLLs/` 11,233,783 B incl. `_ssl.pyd`,
  `libssl-3.dll`, `libcrypto-3.dll`, `_socket`, `_asyncio`, `_sqlite3`, `_ctypes`.
- **No `python312._pth`** → standard path config: interpreter finds `Lib`/`DLLs`
  relative to the exe, `site.py` runs, `Lib/site-packages` + `.pth` files work.
  Nothing to patch. (Embeddable `._pth` mechanics, for the record: its presence
  forces isolated mode, ignores registry/env, takes `sys.path` ONLY from the file,
  and does not import `site` unless a line says `import site` — exactly the
  footgun this route avoids. Do not add a `._pth`.)
- **No tkinter / idlelib / test** (`Lib/tkinter`, `DLLs/_tkinter.pyd` absent) —
  fine, GUI is C#. If upstream imports tkinter anywhere, that import must be cut.
- SSL certificates: no certifi needed for stdlib/websockets. The shipped
  `Lib/ssl.py` loads the Windows `CA`/`ROOT` stores (`_windows_cert_stores`,
  `_load_windows_store_certs` via `_ssl.enum_certificates`). Only add certifi if
  upstream brings requests/httpx.
- Stripped for the payload: `include/` + `libs/` (C headers/import libs),
  `Lib/ensurepip`, bundled pip. Rest of stdlib untouched (carbon copy).

Python 3.12 chosen over 3.13: matches the VM's 3.12 for local testing, widest
wheel coverage. 3.12 requires Windows 8.1+ (CPython API baseline raised to 8.1 in
3.12); no 1903 problem from Python.

## 2. Wheels — pip download win_amd64 (worked first try)

```bash
export PIP_CACHE_DIR=$VC/pip-cache
python3 -m pip download --dest "$VC/wheels" --platform win_amd64 \
  --python-version 312 --implementation cp --abi cp312 \
  --only-binary=:all: cryptography websockets
```

| Wheel | Zip B | Native |
|---|---|---|
| cryptography-51.0.1-cp311-abi3-win_amd64 | 3,968,981 | `cryptography/hazmat/bindings/_rust.pyd` 10,275,328 B, statically linked OpenSSL |
| websockets-17.4-cp312-cp312-win_amd64 | 219,561 | `websockets/speedups.cp312-win_amd64.pyd` |
| cffi-2.1.1-cp312-cp312-win_amd64 (dep) | 185,919 | `_cffi_backend.cp312-win_amd64.pyd` |
| pycparser-3.12-py3-none-any (dep) | 62,600 | none |

All `.pyd` verified PE32+ x86-64 (`file` + `objdump -p`). Imports are only
inbox Windows DLLs + `VCRUNTIME140.dll` (found in the application directory,
i.e. beside pythonw.exe) + `python3.dll`/`python312.dll`. No `.data/scripts`
in any wheel, so **a wheel is just unzipped into `Lib/site-packages/`** — no pip
at build or run time.

Rule for the real upstream dep list: same command with the real names
(dbus-next dropped). Pure-Python and cp312/abi3 win_amd64 wheels are fine;
an sdist-only or Linux-native dep is a hard blocker (`--only-binary=:all:`
makes pip say so loudly). Pin the versions that worked.

## 3. Payload + probe exe (built, not estimated)

`vendor-cache/assemble_payload.py` (re-runnable): copies NuGet `tools/` minus the
strips above, unzips wheels into site-packages, zips at deflate-9.

- Stage: 867 files, 42,118,899 B uncompressed → **`payload.zip` 14,592,093 B**
  (sha256 `3be9a25a…`), layout `python/…`.
- `vendor-cache/probe-shell/` — minimal WinForms app, same TFM as the real shell
  (`net8.0-windows10.0.19041.0`, `EnableWindowsTargeting`), payload as
  `<EmbeddedResource Include="..\payload.zip" LogicalName="payload.zip" />`,
  code extracts via `ZipArchive.ExtractToDirectory` to
  `%LocalAppData%\Programs\MuseGadgetWin` if `python\pythonw.exe` is absent.

```bash
~/workspace/dotnet/dotnet publish $VC/probe-shell/Probe.csproj -c Release -r win-x64 \
  --self-contained true -p:PublishSingleFile=true \
  -p:EnableCompressionInSingleFile=true -o $VC/probe-out
# 81 s incl. restore. NO trimming (v0.2.0 COM lesson).
# probe-out/PackagingProbe.exe  88,815,615 B  PE32+ GUI x86-64  sha256 a69e38e0…
```

Managed dll is 14,598,144 B = payload really embedded. Size math checks out:
v0.2.3 shell 74,258,319 + payload 14,592,093 ≈ probe 88,815,615 (single-file
compression can't shrink an already-zipped resource). **Real final exe ≈ 89 MB**
+ upstream source (text, compresses to noise) + any extra deps. Loose
`*_cor3.dll` publish byproducts are not part of the asset, same as v0.2.x.

## 4. How the real app should use it

- Put the upstream engine source **inside `Lib/site-packages/`** (or a `.pth`
  file there pointing at it) and launch:
  `pythonw.exe -I -m <engine_module>` — `-I` = isolated (ignores PYTHONPATH,
  registry, user site, cwd) while stdlib + site-packages still load. Verified
  concept on VM Python; the Windows layout is the standard one.
- pythonw has no console: C# must redirect stdout/stderr to a log file/pipe or
  tracebacks vanish silently.
- Extract once, keyed by payload version/hash (versioned folder or marker file
  written last), so upgrades and half-finished extracts self-heal. Per-user
  `%LocalAppData%`, no admin — same as v0.2.x.

## 5. Risks / unverified

- **Never run on Windows.** Extraction, pythonw start, `import cryptography`
  on the Acer are all first-run unknowns — same honesty caveat as every v0.2.x.
- Windows floor: Python 3.12 = 8.1+; .NET 8 = Windows 10 1607+; and the existing
  19041-TFM shell already ran on Fauve's Acer, which is the binding proof.
  cryptography 51's docs only list Windows Server 2025 as *tested*; its import
  table shows `ProcessPrng`/`WaitOnAddress` (Windows 10-era, nothing Win11-only
  seen), but that is evidence, not proof. If `_rust.pyd` fails to load on her
  build, pin an older cryptography wheel — one-line change, same route.
- Antivirus/SmartScreen: unsigned single-file exe that extracts a Python and
  launches it is a classic heuristic shape. Expect the same SmartScreen prompt
  as v0.2.x and possibly a slow first extract under Defender. Mitigations already
  in the design: no trimming/obfuscation, plain zip resource, PSF's own binaries
  (`pythonw.exe` and `python312.dll` carry PE certificate tables — 14,192 B and
  13,304 B — and the pythonw certificate names the Python Software Foundation;
  chain not validated here; the probe exe itself has no certificate table),
  install to LocalAppData (never execute from %TEMP%).
- Upstream deps still unknown: budget +0 for pure-Python, watch for native
  sdist-only blockers and for anything importing tkinter/dbus.
