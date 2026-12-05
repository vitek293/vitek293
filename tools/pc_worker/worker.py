#!/usr/bin/env python3
"""Desktop PC compute worker (Windows / Linux, Python 3.9+, stdlib only).

Polls the GitHub branch for jobs under compute_exchange/jobs/<id>/READY.json,
runs whitelisted Blender/Python jobs inside an isolated work_root, and pushes
results back as DONE.json + chunked output archive.

No inbound ports, no admin rights, no tokens stored in code: uses your local
`git` credentials (Git Credential Manager / SSH) only for the configured repo.
"""
from __future__ import annotations

import argparse
import datetime as dt
import glob
import json
import os
import platform
import shutil
import subprocess
import sys
import tempfile
import threading
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from protocol import (  # noqa: E402
    EXCHANGE_PREFIX, join_chunks, read_json, safe_extract_zip, sha256_file,
    split_into_chunks, write_json, zip_directory,
)

HERE = Path(__file__).resolve().parent
CONFIG_PATH = HERE / "worker_config.json"
EXAMPLE_PATH = HERE / "worker_config.example.json"
LOG_MAX_BYTES = 200_000


def utcnow() -> str:
    return dt.datetime.now(dt.timezone.utc).isoformat(timespec="seconds")


def log(msg: str) -> None:
    print(f"[{dt.datetime.now().strftime('%H:%M:%S')}] {msg}", flush=True)


def autodetect_blender() -> str:
    env = os.environ.get("BLENDER_PATH")
    if env and Path(env).exists():
        return env
    which = shutil.which("blender")
    if which:
        return which
    patterns = [
        r"C:\Program Files\Blender Foundation\Blender*\blender.exe",
        r"C:\Program Files (x86)\Blender Foundation\Blender*\blender.exe",
        os.path.expandvars(r"%LOCALAPPDATA%\Programs\Blender*\blender.exe"),
        "/Applications/Blender.app/Contents/MacOS/Blender",
        "/usr/bin/blender",
        "/snap/bin/blender",
    ]
    found: list[str] = []
    for pat in patterns:
        found.extend(glob.glob(pat))
    if found:
        return sorted(found)[-1]
    return ""


def load_or_init_config() -> dict:
    if not CONFIG_PATH.exists():
        example = read_json(EXAMPLE_PATH) if EXAMPLE_PATH.exists() else {}
        example.setdefault("repo_url", "https://github.com/vitek293/vitek293.git")
        example.setdefault("branch", "arena/6989394c-vitek293")
        example.setdefault("work_root", "")  # empty -> <домашняя папка>/luffy-pc-worker на любой ОС
        example.setdefault("poll_seconds", 15)
        example.setdefault("blender_path", autodetect_blender())
        example.setdefault("python_path", sys.executable)
        example.setdefault("cleanup_input", True)
        write_json(CONFIG_PATH, example)
        log(f"Создан файл настроек: {CONFIG_PATH}")
    cfg = read_json(CONFIG_PATH)
    if not cfg.get("blender_path"):
        detected = autodetect_blender()
        if detected:
            cfg["blender_path"] = detected
            write_json(CONFIG_PATH, cfg)
    return cfg


def host_info(blender_path: str = "") -> dict:
    cpu = os.environ.get("PROCESSOR_IDENTIFIER", "")
    if not cpu and Path("/proc/cpuinfo").exists():
        for line in Path("/proc/cpuinfo").read_text(errors="ignore").splitlines():
            if line.lower().startswith("model name"):
                cpu = line.split(":", 1)[1].strip()
                break
    cpu = cpu or platform.processor() or platform.machine()
    ram_gb: float | None = None
    if os.name == "nt":
        try:
            import ctypes

            class MEMSTATUSEX(ctypes.Structure):
                _fields_ = [
                    ("dwLength", ctypes.c_ulong), ("dwMemoryLoad", ctypes.c_ulong),
                    ("ullTotalPhys", ctypes.c_ulonglong), ("ullAvailPhys", ctypes.c_ulonglong),
                    ("ullTotalPageFile", ctypes.c_ulonglong), ("ullAvailPageFile", ctypes.c_ulonglong),
                    ("ullTotalVirtual", ctypes.c_ulonglong), ("ullAvailVirtual", ctypes.c_ulonglong),
                    ("ullAvailExtendedVirtual", ctypes.c_ulonglong),
                ]

            st = MEMSTATUSEX()
            st.dwLength = ctypes.sizeof(MEMSTATUSEX)
            if ctypes.windll.kernel32.GlobalMemoryStatusEx(ctypes.byref(st)):
                ram_gb = round(st.ullTotalPhys / (1024 ** 3), 1)
        except Exception:
            pass
    elif Path("/proc/meminfo").exists():
        for line in Path("/proc/meminfo").read_text().splitlines():
            if line.startswith("MemTotal:"):
                ram_gb = round(int(line.split()[1]) / (1024 ** 2), 1)
                break
    bver = ""
    if blender_path and Path(blender_path).exists():
        try:
            r = subprocess.run([blender_path, "--version"], capture_output=True, text=True, timeout=30)
            bver = (r.stdout.splitlines() or [""])[0].strip()
        except Exception:
            pass
    return {
        "os": f"{platform.system()} {platform.release()}",
        "cpu": cpu,
        "logical_cores": os.cpu_count(),
        "ram_gb": ram_gb,
        "blender": bver,
    }


class Repo:
    def __init__(self, cfg: dict):
        self.url = cfg["repo_url"]
        self.branch = cfg["branch"]
        raw_root = os.path.expandvars(str(cfg.get("work_root") or "")).strip()
        self.root = Path(raw_root).expanduser().resolve() if raw_root else (Path.home() / "luffy-pc-worker").resolve()
        self.clone = self.root / "repo"
        self.runtime = self.root / "runtime"
        self.root.mkdir(parents=True, exist_ok=True)
        self.runtime.mkdir(parents=True, exist_ok=True)

    def git(self, *args: str, check: bool = True) -> subprocess.CompletedProcess:
        env = dict(os.environ)
        env.setdefault("GIT_TERMINAL_PROMPT", "0")
        return subprocess.run(["git", *args], cwd=self.clone, env=env, text=True, capture_output=True, check=check)

    def ensure_clone(self) -> None:
        if shutil.which("git") is None:
            raise RuntimeError("Git не найден. Установите Git for Windows: https://git-scm.com/download/win")
        if not (self.clone / ".git").exists():
            log(f"Первый запуск: клонирую {self.url} ({self.branch}) -> {self.clone}")
            self.clone.parent.mkdir(parents=True, exist_ok=True)
            subprocess.run(
                ["git", "clone", "--branch", self.branch, "--single-branch", self.url, str(self.clone)],
                check=True,
            )
        if not self.git("config", "user.name", check=False).stdout.strip():
            self.git("config", "user.name", "pc-worker")
        if not self.git("config", "user.email", check=False).stdout.strip():
            self.git("config", "user.email", "pc-worker@localhost")
        self.sync()

    def sync(self) -> None:
        self.git("fetch", "origin", self.branch)
        self.git("checkout", "-B", self.branch, f"origin/{self.branch}")
        # private clone is worker-owned only; reset keeps it aligned with origin
        self.git("reset", "--hard", f"origin/{self.branch}")

    def publish(self, paths: list[Path], message: str) -> None:
        rels = [str(p.relative_to(self.clone)).replace("\\", "/") for p in paths]
        for attempt in range(6):
            self.git("add", "-A", "--", *rels)
            if self.git("diff", "--cached", "--quiet", check=False).returncode != 0:
                self.git("commit", "-m", message)
            r = self.git("push", "origin", f"HEAD:{self.branch}", check=False)
            if r.returncode == 0:
                return
            log(f"Push занят (попытка {attempt + 1}/6), делаю rebase...\n{r.stderr.strip()}")
            self.git("fetch", "origin", self.branch)
            rb = self.git("rebase", f"origin/{self.branch}", check=False)
            if rb.returncode != 0:
                self.git("rebase", "--abort", check=False)
                self.git("reset", "--hard", f"origin/{self.branch}")
                raise RuntimeError("Rebase conflict while publishing; will rescan on next cycle.")
            time.sleep(2)
        raise RuntimeError("Не удалось запушить результат после 6 попыток.")


def resolve_inside(root: Path, rel: str) -> Path:
    rel_n = rel.replace("\\", "/")
    if rel_n.startswith("/") or ":" in rel_n.split("/")[0] or ".." in rel_n.split("/"):
        raise ValueError(f"Unsafe relative path: {rel!r}")
    p = (root / rel_n).resolve()
    if p != root and root not in p.parents:
        raise ValueError(f"Path escapes job root: {rel!r}")
    return p


def run_streaming(cmd: list[str], cwd: Path, timeout_sec: int, log_file: Path):
    """Run whitelisted argv (shell=False), tee combined stdout/stderr, enforce wall timeout."""
    env = dict(os.environ)
    env["PYTHONUNBUFFERED"] = "1"
    creationflags = subprocess.CREATE_NEW_PROCESS_GROUP if os.name == "nt" else 0
    proc = subprocess.Popen(
        cmd, cwd=str(cwd), shell=False, env=env,
        stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
        text=True, encoding="utf-8", errors="replace", bufsize=1,
        creationflags=creationflags,
        start_new_session=(os.name != "nt"),
    )
    tail: list[str] = []
    stop = threading.Event()

    def reader() -> None:
        assert proc.stdout is not None
        with open(log_file, "w", encoding="utf-8", errors="replace") as lf:
            for line in proc.stdout:
                lf.write(line)
                lf.flush()
                sys.stdout.write("  | " + line)
                sys.stdout.flush()
                tail.append(line.rstrip("\n"))
                if len(tail) > 80:
                    del tail[: len(tail) - 80]
        stop.set()

    th = threading.Thread(target=reader, daemon=True)
    th.start()
    t0 = time.monotonic()
    timed_out = False
    while True:
        rc = proc.poll()
        if rc is not None:
            break
        if time.monotonic() - t0 > timeout_sec:
            timed_out = True
            log(f"Таймаут {timeout_sec}s — останавливаю процесс задачи...")
            if os.name == "nt":
                subprocess.run(["taskkill", "/F", "/T", "/PID", str(proc.pid)], capture_output=True)
            else:
                import signal
                os.killpg(proc.pid, signal.SIGKILL)
            break
        time.sleep(0.5)
    th.join(timeout=15)
    return (proc.returncode if proc.returncode is not None else -1), timed_out, tail


def execute_job(repo: Repo, cfg: dict, jdir: Path) -> None:
    ready = read_json(jdir / "READY.json")
    jid = ready["job_id"]
    if jid != jdir.name:
        raise ValueError("job_id mismatch")
    rel_jdir = jdir.relative_to(repo.clone)
    claim = {
        "job_id": jid, "claimed_utc": utcnow(),
        "host": host_info(cfg.get("blender_path", "")),
    }
    write_json(jdir / "CLAIMED.json", claim)
    try:
        repo.publish([jdir / "CLAIMED.json"], f"compute: claim job {jid}")
    except Exception as e:
        log(f"Не удалось захватить задачу {jid} (возможно, взял другой воркер): {e}")
        repo.sync()
        return
    claimed_now = read_json(repo.clone / rel_jdir / "CLAIMED.json")
    if claimed_now.get("claimed_utc") != claim["claimed_utc"]:
        log(f"Задачу {jid} уже выполняет другой воркер — пропускаю.")
        return

    log(f"=== Задача {jid} ({ready['kind']}) — {ready.get('notes_ru', '')} ===")
    t0 = time.monotonic()
    rt = repo.runtime / jid
    if rt.exists():
        shutil.rmtree(rt)
    job_root = rt / "job"
    job_root.mkdir(parents=True, exist_ok=True)
    log_file = rt / "worker.log"
    status, exit_code, tail, err_msg = "ok", 0, [], ""

    try:
        with tempfile.TemporaryDirectory(dir=str(rt)) as tmp:
            payload_zip = Path(tmp) / "payload.zip"
            join_chunks(jdir / "input", ready["input_parts"], payload_zip, ready["input_sha256"])
            n = safe_extract_zip(payload_zip, job_root)
            log(f"Распаковано файлов: {n}")

        entry = resolve_inside(job_root, ready["entry"])
        if not entry.exists():
            raise FileNotFoundError(f"Entry script missing: {entry}")
        args = [str(x) for x in ready.get("args", [])]
        kind = ready["kind"]
        if kind == "blender_python":
            blender = cfg.get("blender_path") or ""
            if not blender or not Path(blender).exists():
                raise FileNotFoundError(
                    "Blender не найден. Укажите путь к blender.exe в worker_config.json "
                    '(например "C:\\\\Program Files\\\\Blender Foundation\\\\Blender 4.2\\\\blender.exe").'
                )
            cmd = [blender, "--background"]
            if ready.get("blend"):
                blend = resolve_inside(job_root, ready["blend"])
                if not blend.exists():
                    raise FileNotFoundError(f"Blend file missing: {blend}")
                cmd.append(str(blend))
            else:
                cmd.append("--factory-startup")
            cmd += ["--python", str(entry)]
            if args:
                cmd += ["--", *args]
        elif kind == "python":
            py = cfg.get("python_path") or sys.executable
            cmd = [py, "-u", str(entry), *args]
        else:
            raise ValueError(f"Unsupported job kind: {kind!r}")

        (job_root / "output").mkdir(exist_ok=True)
        log("Команда: " + " ".join(cmd[:2]) + " ...")
        exit_code, timed_out, tail = run_streaming(cmd, job_root, int(ready.get("timeout_sec", 7200)), log_file)
        if timed_out:
            status, err_msg = "timeout", f"Exceeded timeout_sec={ready.get('timeout_sec')}"
        elif exit_code != 0:
            status, err_msg = "error", f"Process exited with code {exit_code}"
    except Exception as e:
        status, exit_code, err_msg = "error", -1, f"{type(e).__name__}: {e}"
        log(f"ОШИБКА: {err_msg}")
        tail.append(err_msg)

    duration = round(time.monotonic() - t0, 2)
    repo.sync()
    jdir = repo.clone / rel_jdir
    if (jdir / "DONE.json").exists():
        log(f"Задача {jid} уже завершена другим воркером — пропускаю публикацию.")
        return

    out_dir = job_root / "output"
    output_parts: list[str] = []
    out_sha = ""
    out_mb = 0.0
    if out_dir.exists() and any(p.is_file() for p in out_dir.rglob("*")):
        with tempfile.TemporaryDirectory(dir=str(rt)) as tmp:
            res_zip = Path(tmp) / "result.zip"
            zip_directory(out_dir, res_zip)
            out_sha = sha256_file(res_zip)
            out_mb = round(res_zip.stat().st_size / 1e6, 2)
            output_parts = split_into_chunks(res_zip, jdir / "output")

    if log_file.exists():
        data = log_file.read_bytes()[-LOG_MAX_BYTES:]
        (jdir / "worker.log").write_bytes(data)

    done = {
        "job_id": jid,
        "finished_utc": utcnow(),
        "status": status,
        "exit_code": exit_code,
        "error": err_msg,
        "duration_sec": duration,
        "host": claim["host"],
        "output_parts": output_parts,
        "output_sha256": out_sha,
        "output_zip_mb": out_mb,
        "log_tail": tail[-40:],
    }
    write_json(jdir / "DONE.json", done)
    publish_targets = [jdir]
    if cfg.get("cleanup_input", True) and (jdir / "input").exists():
        shutil.rmtree(jdir / "input")
    repo.publish(publish_targets, f"compute: finish job {jid} ({status})")
    shutil.rmtree(rt, ignore_errors=True)
    log(f"=== {jid}: {status.upper()} за {duration}s (output {out_mb} MB) — отправлено на GitHub ===")


_warned_blender = False


def pending_jobs(repo: Repo, cfg: dict) -> list[Path]:
    global _warned_blender
    base = repo.clone / EXCHANGE_PREFIX
    if not base.exists():
        return []
    blender = str(cfg.get("blender_path") or "")
    has_blender = bool(blender) and Path(blender).exists()
    out = []
    for jd in sorted(p for p in base.iterdir() if p.is_dir()):
        if (jd / "READY.json").exists() and not (jd / "DONE.json").exists() and not (jd / "CLAIMED.json").exists():
            ready = read_json(jd / "READY.json")
            if ready.get("kind") == "blender_python" and not has_blender:
                if not _warned_blender:
                    log(f"Задача '{jd.name}' ждёт Blender: укажите путь к blender.exe в {CONFIG_PATH} и перезапустите.")
                    _warned_blender = True
                continue
            out.append(jd)
    return out


def main() -> None:
    ap = argparse.ArgumentParser(description="Desktop PC compute worker over GitHub")
    ap.add_argument("--once", action="store_true", help="Run one poll cycle and exit")
    ap.add_argument("--local-repo", default=None, help="Test mode: use an existing local clone instead of pulling")
    args = ap.parse_args()

    if shutil.which("git") is None:
        log("Git не установлен! Скачайте: https://git-scm.com/download/win")
        sys.exit(2)
    cfg = load_or_init_config()
    raw_root = os.path.expandvars(str(cfg.get("work_root") or "")).strip()
    shown_root = Path(raw_root).expanduser() if raw_root else (Path.home() / "luffy-pc-worker")
    log(f"Папка воркера: {shown_root}")
    log(f"Blender: {cfg.get('blender_path') or '(не найден — укажите в worker_config.json)'}")
    log(f"Ветка обмена: {cfg['branch']}. Остановить в любой момент: Ctrl+C или закрыть окно.")

    repo = Repo(cfg)
    while True:
        try:
            if args.local_repo:
                repo.clone = Path(args.local_repo).resolve()
            else:
                repo.ensure_clone()
            jobs = pending_jobs(repo, cfg)
            if not jobs:
                log("Свободных задач нет — жду...")
            for jd in jobs:
                execute_job(repo, cfg, jd)
        except KeyboardInterrupt:
            log("Остановлено пользователем.")
            return
        except Exception as e:
            log(f"Сбой цикла: {type(e).__name__}: {e}")
        if args.once:
            return
        time.sleep(max(3, int(cfg.get("poll_seconds", 15))))


if __name__ == "__main__":
    main()
