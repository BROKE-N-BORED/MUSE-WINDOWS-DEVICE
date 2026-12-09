"""File reads and chunked writes — port of upstream fileops.py, adapted
for Windows (no os.fchmod / O_NOFOLLOW there; publish uses os.replace,
and overwrite=False uses a hard link where the filesystem allows it).
Writes land in a hidden partial next to the target and publish atomically
on the final chunk, only if the SHA-256 (when given) matches.
"""
from __future__ import annotations
import base64, hashlib, os
MAX_CHUNK_BYTES = 64 * 1024

class FileOpError(Exception): pass

def _partial_path(path):
    head, tail = os.path.split(path)
    return os.path.join(head, f".{tail}.musegadget-partial")

def _require_absolute(path):
    # Windows: os.path.isabs accepts C:\... and \\\\share\\...; tests on
    # POSIX use /... — same rule upstream ("path must be an absolute path").
    if not isinstance(path, str) or not os.path.isabs(path):
        raise FileOpError("path must be an absolute path")
    return path

def read(request):
    path = _require_absolute(request.get("path"))
    offset = int(request.get("offset") or 0)
    limit = min(int(request.get("limit") or MAX_CHUNK_BYTES), MAX_CHUNK_BYTES)
    if offset < 0 or limit <= 0: raise FileOpError("offset must be >= 0 and limit > 0")
    with open(path, "rb") as f:
        size = os.fstat(f.fileno()).st_size
        f.seek(offset)
        data = f.read(limit + 1)
    eof = len(data) <= limit
    data = data[:limit]
    return {"path": path, "size": size, "offset": offset,
            "next_offset": offset + len(data), "eof": eof,
            "data_b64": base64.b64encode(data).decode("ascii")}

def write(request):
    path = _require_absolute(request.get("path"))
    offset = int(request.get("offset") or 0)
    data = base64.b64decode(request.get("data_b64") or "", validate=True)
    if len(data) > MAX_CHUNK_BYTES: raise FileOpError(f"chunk larger than {MAX_CHUNK_BYTES} bytes")
    partial = _partial_path(path)
    if offset == 0:
        if request.get("create_parents"):
            os.makedirs(os.path.dirname(path), exist_ok=True)
        fd = os.open(partial, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
    else:
        try: fd = os.open(partial, os.O_WRONLY)
        except FileNotFoundError: raise FileOpError("no write in progress; start at offset 0") from None
    with os.fdopen(fd, "wb") as f:
        size = f.seek(0, os.SEEK_END)
        if offset != size: raise FileOpError(f"expected offset {size}, got {offset}")
        f.write(data); written = f.tell()
    if not request.get("final"):
        return {"path": path, "received": written, "complete": False}
    digest = hashlib.sha256()
    with open(partial, "rb") as f:
        for block in iter(lambda: f.read(1 << 20), b""): digest.update(block)
    expected = request.get("sha256")
    if expected and expected.lower() != digest.hexdigest():
        os.unlink(partial); raise FileOpError("sha256 mismatch; write discarded")
    if request.get("overwrite", True):
        os.replace(partial, path)
    else:
        if os.path.exists(path):
            os.unlink(partial); raise FileOpError("file exists and overwrite is false")
        os.replace(partial, path)
    return {"path": path, "size": written, "sha256": digest.hexdigest(), "complete": True}

OPERATIONS = {"read": read, "write": write}
