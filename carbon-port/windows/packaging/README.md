# Packaging — offline payload + single-file exe

No network anywhere in here. Source of truth (2026-12-13): the approved XP
installed source `../../xp-installed/musegadget` — 49 files, no
`server_hosts.py`, no `error_report.py`. The old GitHub-429 inventory in
`../../RESUME.md` is history, not the gate. Nothing here is Windows-verified;
the first real run is Fauve's Acer.

Gate: XP 49 − `data/musegadget.service` (Linux systemd unit, never copied)
+ Windows `_platform.py` = 49 shipped engine files, guide and
requirements.lock included. Missing OR unexpected files refuse a final
payload; only expected files are ever copied. Apache-2.0 `LICENSE` ships at
the payload root and inside the package; CPython `LICENSE.txt` ships too.

Dependency honesty: XP `requirements.lock` pins only websockets 17.1 and
does not list cryptography. The offline cache ships websockets 17.4,
cryptography 51.0.1, cffi, pycparser — recorded in `PAYLOAD.json`, not
lock-exact.

- `assemble_payload.py` — cached CPython 3.12.10 + win_amd64 wheels +
  `windows/engine/src/musegadget/` → `out/payload.zip`. Secret scan (incl.
  `mgst_` SDK-token shape) refuses every payload. `--check-only` prints the
  gate report; `--allow-incomplete-dev` makes a marked INCOMPLETE dev
  payload only.
- `build.py` — scans the shell too, assembles the payload, places it at
  `windows/shell/payload.zip`, checks the `.csproj` embeds it (resolving
  `$(PayloadZip)`; TFM read from the element, not comments), restores
  offline (no sources), publishes Release win-x64 self-contained
  single-file, **no trimming**, writes `out/build-manifest.json`.
- `nuget.offline.config` — clears every NuGet source.
- `tests/test_packaging.py` — fixture tests plus a check of the expected
  list against the real XP tree when present.

Final build, once the engine matches the gate (from `carbon-port/`):

    python3 windows/packaging/assemble_payload.py --check-only
    python3 windows/packaging/build.py
