"""Persistent device state: Windows equivalent of /var/lib/musegadget.

Default state dir: %ProgramData%\\MuseGadgetWin (override with
MUSEGADGETWIN_STATE_DIR). The Windows installer restricts its ACL to
Administrators + SYSTEM (see tools/install.ps1); on other platforms the
files are written 0600 where the OS supports it.
Token format (upstream config.py): 'mgst_' + 43 base64url chars = 48 chars.
"""
from __future__ import annotations
import hashlib, json, os, re
from pathlib import Path

STATE_DIR_ENV = "MUSEGADGETWIN_STATE_DIR"
SDK_TOKEN_ENV = "MUSEGADGET_SDK_TOKEN"
IDENTITY_FILE = "identity.json"
PAIRING_FILE = "pairing.json"
SDK_TOKEN_FILE = "sdk_token"
_SDK_TOKEN_RE = re.compile(r"mgst_[A-Za-z0-9_-]{43}")

def state_dir() -> Path:
    env = os.environ.get(STATE_DIR_ENV)
    if env:
        return Path(env)
    base = os.environ.get("ProgramData") or str(Path.home())
    return Path(base) / "MuseGadgetWin"

def load_json(name, directory=None):
    path = (directory or state_dir()) / name
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except PermissionError:
        raise
    except (OSError, ValueError):
        return None
    return data if isinstance(data, dict) else None

def save_json(name, data, directory=None):
    directory = directory or state_dir()
    directory.mkdir(parents=True, exist_ok=True)
    path = directory / name
    tmp = path.with_suffix(path.suffix + ".tmp")
    fd = os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
    with os.fdopen(fd, "w", encoding="utf-8") as f:
        json.dump(data, f, indent=2); f.flush(); os.fsync(f.fileno())
    os.replace(tmp, path)

def save_pairing(record, directory=None):
    save_json(PAIRING_FILE, record, directory)

def sdk_token(directory=None):
    token = os.environ.get(SDK_TOKEN_ENV)
    if not token:
        try:
            token = ((directory or state_dir()) / SDK_TOKEN_FILE).read_text(encoding="utf-8")
        except OSError:
            return None
    token = token.strip()
    if not token:
        return None
    if not _SDK_TOKEN_RE.fullmatch(token):
        raise ValueError("the SDK token is not valid; copy it again from gadgets.muse.ai")
    return token

def save_sdk_token(token, directory=None):
    if not _SDK_TOKEN_RE.fullmatch((token or "").strip()):
        raise ValueError("the SDK token is not valid; copy it again from gadgets.muse.ai")
    directory = directory or state_dir()
    directory.mkdir(parents=True, exist_ok=True)
    (directory / SDK_TOKEN_FILE).write_text(token.strip(), encoding="utf-8")

def sdk_token_fingerprint(token):
    if not token:
        return "none"
    return f"{len(token)} chars, sha256 {hashlib.sha256(token.encode()).hexdigest()[:8]}"

def pairing_problem(saved):
    if not isinstance(saved, dict) or not all(
        isinstance(saved.get(k), str) and saved[k].strip()
        for k in ("access_token", "refresh_token")):
        return "Saved pairing lacks device tokens."
    return None
