#!/usr/bin/env python3
"""Sandbox/controller CLI: submit, inspect and collect jobs for the desktop PC worker via Git.

Usage:
  python3 tools/pc_worker/jobctl.py submit --id <job_id> --kind blender_python \
      --entry work/run_job.py --src <dir_with_work_folder> [--blend work/scene.blend] \
      [--arg X ...] [--note "..."]
  python3 tools/pc_worker/jobctl.py status
  python3 tools/pc_worker/jobctl.py collect --id <job_id> --dest <local_dir>
"""
from __future__ import annotations

import argparse
import datetime as dt
import os
import re
import subprocess
import sys
import tempfile
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from protocol import (  # noqa: E402
    EXCHANGE_PREFIX, join_chunks, read_json, safe_extract_zip, sha256_file,
    split_into_chunks, write_json, zip_directory,
)

REPO_ROOT = Path(__file__).resolve().parents[2]
JOB_ID_RE = re.compile(r"^[a-z0-9][a-z0-9_-]{0,63}$")


def git(*args: str, check: bool = True) -> subprocess.CompletedProcess:
    return subprocess.run(["git", *args], cwd=REPO_ROOT, text=True, capture_output=True, check=check)


def current_branch() -> str:
    return git("branch", "--show-current").stdout.strip()


def sync_branch(branch: str) -> None:
    """Rebase local branch onto origin so we never clobber worker commits."""
    dirty = bool(git("status", "--porcelain").stdout.strip())
    if dirty:
        raise RuntimeError("Working tree has uncommitted changes; commit or stash before jobctl sync.")
    git("fetch", "origin", branch)
    behind = git("rev-list", "--count", f"HEAD..origin/{branch}").stdout.strip()
    ahead = git("rev-list", "--count", f"origin/{branch}..HEAD").stdout.strip()
    if ahead == "0":
        git("merge", "--ff-only", f"origin/{branch}")
    elif behind != "0":
        git("rebase", f"origin/{branch}")


def push_with_retry(branch: str, attempts: int = 5) -> None:
    for i in range(attempts):
        res = git("push", "origin", branch, check=False)
        if res.returncode == 0:
            return
        sys.stderr.write(res.stderr)
        git("fetch", "origin", branch)
        git("rebase", f"origin/{branch}")
    raise RuntimeError("git push failed after retries")


def cmd_submit(a: argparse.Namespace) -> None:
    if not JOB_ID_RE.match(a.id):
        raise SystemExit("job id must match [a-z0-9][a-z0-9_-]{0,63}")
    if a.kind not in ("blender_python", "python"):
        raise SystemExit("--kind must be blender_python or python")
    src = Path(a.src).resolve()
    if not src.exists():
        raise SystemExit(f"--src not found: {src}")
    entry_rel = a.entry.replace("\\", "/")
    if entry_rel.startswith("/") or ".." in entry_rel.split("/"):
        raise SystemExit("--entry must be a safe relative path inside --src")
    branch = current_branch()
    sync_branch(branch)
    jdir = REPO_ROOT / EXCHANGE_PREFIX / a.id
    if (jdir / "READY.json").exists() or (jdir / "DONE.json").exists():
        raise SystemExit(f"Job '{a.id}' already exists in repo; choose a new --id.")

    with tempfile.TemporaryDirectory(prefix="pcjob_") as tmp:
        tmp_p = Path(tmp)
        stage = tmp_p / "payload"
        if src.is_file():
            target = stage / entry_rel
            target.parent.mkdir(parents=True, exist_ok=True)
            target.write_bytes(src.read_bytes())
        else:
            import shutil
            shutil.copytree(src, stage)
        if not (stage / entry_rel).exists():
            raise SystemExit(f"entry '{entry_rel}' not found inside {src}")
        if a.blend:
            blend_rel = a.blend.replace("\\", "/")
            if not (stage / blend_rel).exists():
                raise SystemExit(f"blend '{blend_rel}' not found inside {src}")
        zip_path = tmp_p / "payload.zip"
        nfiles = zip_directory(stage, zip_path)
        digest = sha256_file(zip_path)
        parts = split_into_chunks(zip_path, jdir / "input")
        size_mb = round(zip_path.stat().st_size / 1e6, 2)

    ready = {
        "job_id": a.id,
        "created_utc": dt.datetime.now(dt.timezone.utc).isoformat(timespec="seconds"),
        "kind": a.kind,
        "entry": entry_rel,
        "blend": a.blend.replace("\\", "/") if a.blend else None,
        "args": a.arg or [],
        "timeout_sec": int(a.timeout),
        "input_parts": parts,
        "input_sha256": digest,
        "payload_files": nfiles,
        "payload_zip_mb": size_mb,
        "notes_ru": a.note or "",
    }
    write_json(jdir / "READY.json", ready)
    git("add", "--", str(jdir.relative_to(REPO_ROOT)))
    git("commit", "-m", f"compute: submit job {a.id} ({a.kind})")
    push_with_retry(branch)
    print(f"[submitted] {a.id}: {nfiles} files, zip={size_mb} MB, chunks={len(parts)}, sha256={digest[:12]}...")


def list_jobs(branch: str) -> list[dict]:
    sync_branch(branch)
    base = REPO_ROOT / EXCHANGE_PREFIX
    rows = []
    if not base.exists():
        return rows
    for jd in sorted(p for p in base.iterdir() if p.is_dir()):
        st = "QUEUED"
        info = {}
        if (jd / "READY.json").exists():
            info = read_json(jd / "READY.json")
        if (jd / "CLAIMED.json").exists():
            st = "RUNNING"
            info.update(read_json(jd / "CLAIMED.json"))
        if (jd / "DONE.json").exists():
            done = read_json(jd / "DONE.json")
            st = "DONE" if done.get("status") == "ok" else "ERROR"
            info.update(done)
        rows.append({"id": jd.name, "state": st, "info": info})
    return rows


def cmd_status(a: argparse.Namespace) -> None:
    rows = list_jobs(current_branch())
    if not rows:
        print("No jobs yet.")
        return
    for r in rows:
        if a.id and r["id"] != a.id:
            continue
        inf = r["info"]
        host = inf.get("host", {})
        extra = ""
        if r["state"] in ("DONE", "ERROR"):
            extra = f" | {inf.get('duration_sec', '?')}s on {host.get('cpu', '?')} ({host.get('ram_gb', '?')} GB RAM)"
            if inf.get("gpu"):
                extra += f" | GPU: {inf['gpu']}"
        print(f"{r['id']:24s} {r['state']:8s} {inf.get('kind', ''):15s} {inf.get('notes_ru', '')}{extra}")


def cmd_collect(a: argparse.Namespace) -> None:
    branch = current_branch()
    sync_branch(branch)
    jdir = REPO_ROOT / EXCHANGE_PREFIX / a.id
    done_p = jdir / "DONE.json"
    if not done_p.exists():
        raise SystemExit(f"Job {a.id} has no DONE.json yet (still queued/running).")
    done = read_json(done_p)
    dest = Path(a.dest).resolve()
    dest.mkdir(parents=True, exist_ok=True)
    write_json(dest / "DONE.json", done)
    log_p = jdir / "worker.log"
    if log_p.exists():
        (dest / "worker.log").write_bytes(log_p.read_bytes())
    if done.get("output_parts"):
        with tempfile.TemporaryDirectory(prefix="pccollect_") as tmp:
            zip_p = Path(tmp) / "result.zip"
            join_chunks(jdir / "output", done["output_parts"], zip_p, done["output_sha256"])
            n = safe_extract_zip(zip_p, dest)
            print(f"[collected] {n} files -> {dest}")
    print(f"status={done.get('status')} exit_code={done.get('exit_code')} duration={done.get('duration_sec')}s")
    print("host:", done.get("host"))
    if done.get("log_tail"):
        print("--- log tail ---")
        print("\n".join(done["log_tail"][-30:]))


def cmd_clean(a: argparse.Namespace) -> None:
    """Remove heavy input/output chunk binaries of a finished job, keeping JSON reports and log."""
    import shutil
    branch = current_branch()
    sync_branch(branch)
    jdir = REPO_ROOT / EXCHANGE_PREFIX / a.id
    if not (jdir / "DONE.json").exists() and not a.force:
        raise SystemExit(f"Job {a.id} is not DONE yet (use --force to cancel/remove chunks anyway).")
    removed = 0
    for sub in ("input", "output"):
        p = jdir / sub
        if p.exists():
            removed += len(list(p.glob("*.bin")))
            shutil.rmtree(p)
    if (jdir / "CLAIMED.json").exists() and not (jdir / "DONE.json").exists():
        (jdir / "CLAIMED.json").unlink()
    if not (jdir / "DONE.json").exists() and a.force:
        (jdir / "READY.json").unlink(missing_ok=True)
    git("add", "-A", "--", str(jdir.relative_to(REPO_ROOT)))
    if git("diff", "--cached", "--quiet", check=False).returncode == 0:
        print("Nothing to clean.")
        return
    git("commit", "-m", f"compute: clean chunks for job {a.id}")
    push_with_retry(branch)
    print(f"[cleaned] {a.id}: removed {removed} chunk files (JSON reports kept).")


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = ap.add_subparsers(dest="cmd", required=True)
    s = sub.add_parser("submit")
    s.add_argument("--id", required=True)
    s.add_argument("--kind", required=True, choices=["blender_python", "python"])
    s.add_argument("--entry", required=True)
    s.add_argument("--src", required=True)
    s.add_argument("--blend", default=None)
    s.add_argument("--arg", action="append", default=[])
    s.add_argument("--timeout", type=int, default=7200)
    s.add_argument("--note", default="")
    s.set_defaults(func=cmd_submit)

    st = sub.add_parser("status")
    st.add_argument("--id", default=None)
    st.set_defaults(func=cmd_status)

    c = sub.add_parser("collect")
    c.add_argument("--id", required=True)
    c.add_argument("--dest", required=True)
    c.set_defaults(func=cmd_collect)

    cl = sub.add_parser("clean")
    cl.add_argument("--id", required=True)
    cl.add_argument("--force", action="store_true", help="Also cancel a queued/running job")
    cl.set_defaults(func=cmd_clean)

    args = ap.parse_args()
    os.environ.setdefault("GIT_TERMINAL_PROMPT", "0")
    args.func(args)


if __name__ == "__main__":
    main()
