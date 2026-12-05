"""Shared chunking / SHA-256 / safe-zip helpers for PC worker job exchange (stdlib only)."""
from __future__ import annotations

import hashlib
import json
import os
import zipfile
from pathlib import Path

CHUNK_SIZE = 38 * 1024 * 1024  # < GitHub's 100 MB hard blob limit (no Git LFS needed)
EXCHANGE_PREFIX = "compute_exchange/jobs"


def sha256_file(path: Path) -> str:
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for block in iter(lambda: f.read(1024 * 1024), b""):
            h.update(block)
    return h.hexdigest()


def write_json(path: Path, data: dict) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(path.suffix + ".tmp")
    tmp.write_text(json.dumps(data, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    os.replace(tmp, path)


def read_json(path: Path) -> dict:
    return json.loads(path.read_text(encoding="utf-8"))


def zip_directory(src_dir: Path, zip_path: Path, arc_prefix: str = "") -> int:
    """Zip all files under src_dir. Relative POSIX arcnames only."""
    count = 0
    zip_path.parent.mkdir(parents=True, exist_ok=True)
    with zipfile.ZipFile(zip_path, "w", compression=zipfile.ZIP_DEFLATED, compresslevel=6) as zf:
        for p in sorted(src_dir.rglob("*")):
            if p.is_file():
                rel = p.relative_to(src_dir).as_posix()
                arc = f"{arc_prefix.rstrip('/')}/{rel}" if arc_prefix else rel
                zf.write(p, arc)
                count += 1
    return count


def safe_extract_zip(zip_path: Path, dest_dir: Path) -> int:
    """Extract zip rejecting absolute paths, drive letters and '..' traversal (zip-slip)."""
    dest_root = dest_dir.resolve()
    dest_dir.mkdir(parents=True, exist_ok=True)
    count = 0
    with zipfile.ZipFile(zip_path, "r") as zf:
        for info in zf.infolist():
            name = info.filename.replace("\\", "/")
            if name.startswith("/") or ":" in name.split("/")[0] or ".." in name.split("/"):
                raise ValueError(f"Unsafe path in archive: {info.filename!r}")
            target = (dest_root / name).resolve()
            if target != dest_root and dest_root not in target.parents:
                raise ValueError(f"Archive entry escapes job dir: {info.filename!r}")
            if info.is_dir():
                target.mkdir(parents=True, exist_ok=True)
            else:
                target.parent.mkdir(parents=True, exist_ok=True)
                with zf.open(info) as src, open(target, "wb") as dst:
                    while True:
                        buf = src.read(1024 * 1024)
                        if not buf:
                            break
                        dst.write(buf)
                count += 1
    return count


def split_into_chunks(blob_path: Path, parts_dir: Path, prefix: str = "part_") -> list[str]:
    if parts_dir.exists():
        for old in parts_dir.glob(f"{prefix}*.bin"):
            old.unlink()
    parts_dir.mkdir(parents=True, exist_ok=True)
    names: list[str] = []
    idx = 0
    with open(blob_path, "rb") as src:
        while True:
            buf = src.read(CHUNK_SIZE)
            if not buf:
                break
            name = f"{prefix}{idx:03d}.bin"
            (parts_dir / name).write_bytes(buf)
            names.append(name)
            idx += 1
    if not names:  # empty archive/file still produces one (empty) chunk for uniformity
        name = f"{prefix}000.bin"
        (parts_dir / name).write_bytes(b"")
        names.append(name)
    return names


def join_chunks(base_dir: Path, part_names: list[str], out_file: Path, expected_sha256: str) -> None:
    out_file.parent.mkdir(parents=True, exist_ok=True)
    h = hashlib.sha256()
    with open(out_file, "wb") as dst:
        for name in part_names:
            p = base_dir / name
            if not p.exists():
                raise FileNotFoundError(f"Missing chunk: {p}")
            data = p.read_bytes()
            h.update(data)
            dst.write(data)
    digest = h.hexdigest()
    if digest != expected_sha256:
        out_file.unlink(missing_ok=True)
        raise ValueError(f"SHA-256 mismatch for {out_file.name}: got {digest}, expected {expected_sha256}")
