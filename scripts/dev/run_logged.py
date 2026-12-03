#!/usr/bin/env python3
"""Run an argv without a shell and record its output and source hashes.

Example:
    python scripts/dev/run_logged.py --record evidence/check.json --cwd . \
        --hash-path src --hash-path tests -- python -m pytest tests/test_api.py

The adjacent log for check.json is check.log. Both paths must be unused. Hash
paths are relative to --cwd; the record path is relative to the invoking cwd.
Only explicitly selected files are hashed. Environment variables are never
recorded. Command arguments and command output are recorded exactly: do not put
credentials in them.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import os
import stat
import subprocess
import sys
import time
from collections.abc import Sequence
from datetime import datetime, timezone
from pathlib import Path
from typing import BinaryIO, TextIO

SKIP_NAMES = {".git", "__pycache__"}


def timestamp() -> str:
    return datetime.now(timezone.utc).isoformat()


def absolute_path(path: Path, base: Path) -> Path:
    if not path.is_absolute():
        path = base / path
    # Normalize dot segments without following a final output symlink.
    return Path(os.path.abspath(path))


def display_path(path: Path, cwd: Path) -> str:
    try:
        return path.relative_to(cwd).as_posix()
    except ValueError:
        return path.as_posix()


def digest_file(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for chunk in iter(lambda: handle.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def source_snapshot(cwd: Path, selections: list[str], excluded: set[Path]) -> dict:
    files: dict[str, str] = {}
    missing = set()
    skipped_symlinks = set()

    def include(path: Path):
        if path in excluded or path.name in SKIP_NAMES:
            return
        if path.is_symlink():
            skipped_symlinks.add(display_path(path, cwd))
            return
        if not stat.S_ISREG(path.stat().st_mode):
            raise OSError(f"Selected source is not a regular file: {path}")
        files[display_path(path, cwd)] = digest_file(path)

    def walk_error(error: OSError):
        raise error

    for selection in selections:
        path = absolute_path(Path(selection), cwd)
        if path in excluded or path.name in SKIP_NAMES:
            continue
        if path.is_symlink():
            skipped_symlinks.add(display_path(path, cwd))
        elif not path.exists():
            missing.add(display_path(path, cwd))
        elif path.is_dir():
            for directory, directories, names in os.walk(path, followlinks=False, onerror=walk_error):
                kept = []
                for name in sorted(directories):
                    candidate = Path(directory) / name
                    if name in SKIP_NAMES:
                        continue
                    if candidate.is_symlink():
                        skipped_symlinks.add(display_path(candidate, cwd))
                    else:
                        kept.append(name)
                directories[:] = kept
                for name in sorted(names):
                    include(Path(directory) / name)
        else:
            include(path)
    return {
        "manifest": [{"path": path, "sha256": files[path]} for path in sorted(files)],
        "missing_paths": sorted(missing),
        "skipped_symlinks": sorted(skipped_symlinks),
    }


def reserve_outputs(record: Path, log: Path) -> tuple[TextIO, BinaryIO]:
    if record == log:
        raise OSError("--record must have a filename distinct from its adjacent .log file")
    for path in (record, log):
        if os.path.lexists(path):
            raise FileExistsError(f"Refusing to overwrite existing evidence: {path}")
    record.parent.mkdir(parents=True, exist_ok=True)
    record_handle = record.open("x", encoding="utf-8", newline="\n")
    reservation = os.fstat(record_handle.fileno())
    try:
        log_handle = log.open("xb")
    except BaseException:
        record_handle.close()
        # Remove only this process's still-empty reservation, not a replacement.
        try:
            current = record.lstat()
        except FileNotFoundError:
            pass
        else:
            if stat.S_ISREG(current.st_mode) and stat.samestat(reservation, current) and current.st_size == 0:
                record.unlink()
        raise
    return record_handle, log_handle


def stop_process(process: subprocess.Popen):
    if process.poll() is None:
        process.terminate()
        try:
            process.wait(timeout=5)
        except subprocess.TimeoutExpired:
            process.kill()
            process.wait()


def mapped_exit_code(returncode: int) -> int:
    return 128 - returncode if returncode < 0 else returncode


def run_command(argv: list[str], cwd: Path, selections: list[str], record: Path) -> int:
    log = record.with_suffix(".log")
    try:
        record_handle, log_handle = reserve_outputs(record, log)
    except OSError as error:
        print(f"run_logged: {error}", file=sys.stderr)
        return 2

    report = {
        "schema_version": 1,
        "argv": argv,
        "cwd": str(cwd),
        "record_path": str(record),
        "log_path": str(log),
        "hash_paths": selections,
        "excluded_evidence_paths": [str(path) for path in sorted((record, log))],
        "source_manifest_before": None,
        "source_manifest_after": None,
        "hash_changed": None,
        "command_started": False,
        "returncode": None,
        "runner_exit_code": 1,
        "started_at": timestamp(),
        "finished_at": None,
        "duration_seconds": None,
        "errors": [],
    }
    before = None
    after = None
    process = None
    started = None
    excluded = {record, log}
    with record_handle, log_handle:
        try:
            before = source_snapshot(cwd, selections, excluded)
        except OSError as error:
            report["errors"].append({"phase": "hash_before", "type": type(error).__name__, "message": str(error)})
        if before is not None:
            report["started_at"] = timestamp()
            started = time.monotonic()
            try:
                process = subprocess.Popen(
                    argv, cwd=cwd, shell=False,
                    stdout=subprocess.PIPE, stderr=subprocess.STDOUT, bufsize=0,
                )
                report["command_started"] = True
                forward_output = True
                with process.stdout:
                    while True:
                        chunk = process.stdout.read(64 * 1024)
                        if not chunk:
                            break
                        log_handle.write(chunk)
                        log_handle.flush()
                        if forward_output:
                            try:
                                sys.stdout.buffer.write(chunk)
                                sys.stdout.buffer.flush()
                            except BrokenPipeError:
                                # A closed display pipe must not discard the evidence log.
                                forward_output = False
                report["returncode"] = process.wait()
                report["runner_exit_code"] = mapped_exit_code(report["returncode"])
            except OSError as error:
                report["errors"].append({"phase": "command", "type": type(error).__name__, "message": str(error)})
                report["runner_exit_code"] = 127 if process is None and isinstance(error, FileNotFoundError) else 1
                if process is not None:
                    stop_process(process)
                    report["returncode"] = process.returncode
                    if process.returncode:
                        report["runner_exit_code"] = mapped_exit_code(process.returncode)
            except KeyboardInterrupt:
                report["errors"].append({"phase": "command", "type": "KeyboardInterrupt", "message": "Evidence run interrupted"})
                report["runner_exit_code"] = 130
                if process is not None:
                    stop_process(process)
                    report["returncode"] = process.returncode
            finally:
                report["finished_at"] = timestamp()
                report["duration_seconds"] = time.monotonic() - started
        else:
            report["finished_at"] = timestamp()

        try:
            after = source_snapshot(cwd, selections, excluded)
        except OSError as error:
            report["errors"].append({"phase": "hash_after", "type": type(error).__name__, "message": str(error)})
            if report["runner_exit_code"] == 0:
                report["runner_exit_code"] = 1
        for label, snapshot in (("before", before), ("after", after)):
            if snapshot is not None:
                report[f"source_manifest_{label}"] = snapshot["manifest"]
                report[f"missing_hash_paths_{label}"] = snapshot["missing_paths"]
                report[f"skipped_symlinks_{label}"] = snapshot["skipped_symlinks"]
        if before is not None and after is not None:
            report["hash_changed"] = before != after
        try:
            log_handle.flush()
            os.fsync(log_handle.fileno())
            json.dump(report, record_handle, ensure_ascii=False, indent=2)
            record_handle.write("\n")
            record_handle.flush()
            os.fsync(record_handle.fileno())
        except OSError as error:
            print(f"run_logged: could not finish evidence files: {error}", file=sys.stderr)
            return report["runner_exit_code"] or 1
    for error in report["errors"]:
        print(f"run_logged: {error['phase']}: {error['message']}", file=sys.stderr)
    return report["runner_exit_code"]


def main(arguments: Sequence[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--record", type=Path, required=True, help="Unused JSON evidence path")
    parser.add_argument("--cwd", type=Path, required=True, help="Working directory of the command and relative hash paths")
    parser.add_argument("--hash-path", action="append", default=[], help="Source file/directory to hash; repeat as needed")
    parser.add_argument("command", nargs=argparse.REMAINDER, help="Command argv after --")
    args = parser.parse_args(arguments)
    argv = args.command[1:] if args.command[:1] == ["--"] else args.command
    if not argv:
        parser.error("Provide a command after --")
    invoking_cwd = Path.cwd()
    record = absolute_path(args.record.expanduser(), invoking_cwd)
    cwd = absolute_path(args.cwd.expanduser(), invoking_cwd)
    return run_command(argv, cwd, args.hash_path, record)


if __name__ == "__main__":
    raise SystemExit(main())
