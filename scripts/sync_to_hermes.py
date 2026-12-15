"""Sync profiles/<role>/SOUL.md into the Hermes profile folders.

Only SOUL.md (plus a small HARNESS_VERSION marker) is ever written. config.yaml
and .env are never opened: models, fallbacks and endpoints are configured in
Hermes Desktop.

Default is a dry run that prints a unified diff per role. Pass --apply to write.
With --apply, the current SOUL.md is first copied to
<HERMES_HOME>/harness-backups/<role>/<timestamp>-SOUL.md.

Usage:
  python scripts/sync_to_hermes.py [--role ROLE ...] [--apply] [--hermes-home PATH] [--config PATH]
"""

from __future__ import annotations

import argparse
import difflib
import hashlib
import os
import sys
import tempfile
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(REPO_ROOT))

from harness import config as harness_config  # noqa: E402

SOUL = "SOUL.md"
MARKER = "HARNESS_VERSION"


@dataclass
class Result:
    role: str
    state: str  # skipped | missing-source | unchanged | changed | written
    target: Path
    diff: str = ""
    backup: Path | None = None
    message: str = ""


def _atomic_write(path: Path, data: bytes) -> None:
    fd, tmp = tempfile.mkstemp(dir=str(path.parent), prefix=f".{path.name}.", suffix=".tmp")
    try:
        with os.fdopen(fd, "wb") as fh:
            fh.write(data)
            fh.flush()
            os.fsync(fh.fileno())
        os.replace(tmp, path)
    except BaseException:
        if os.path.exists(tmp):
            os.unlink(tmp)
        raise


def _version(profiles_root: Path, role: str) -> str:
    vfile = profiles_root / role / "VERSION"
    return vfile.read_text(encoding="utf-8").strip() if vfile.is_file() else "unversioned"


def sync_role(
    cfg: dict, role: str, hermes_home: Path, profiles_root: Path, apply: bool, stamp: str
) -> Result:
    target_dir = harness_config.profile_dir(cfg, role, hermes_home)
    target = target_dir / SOUL
    source = profiles_root / role / SOUL

    if not source.is_file():
        return Result(role, "missing-source", target, message=f"no {source}")
    if not target_dir.is_dir():
        return Result(
            role,
            "skipped",
            target,
            message=f"Hermes profile folder not found: {target_dir}. Create the profile in Hermes Desktop, then re-run.",
        )

    new = source.read_bytes()
    old = target.read_bytes() if target.is_file() else b""
    if new == old:
        return Result(role, "unchanged", target)

    diff = "".join(
        difflib.unified_diff(
            old.decode("utf-8", "replace").splitlines(keepends=True),
            new.decode("utf-8", "replace").splitlines(keepends=True),
            fromfile=f"hermes:{target}",
            tofile=f"harness:{source.relative_to(profiles_root.parent)}",
        )
    )
    if not apply:
        return Result(role, "changed", target, diff=diff)

    backup = None
    if target.is_file():
        backup_dir = hermes_home / "harness-backups" / role
        backup_dir.mkdir(parents=True, exist_ok=True)
        backup = backup_dir / f"{stamp}-{SOUL}"
        n = 1
        while backup.exists():
            backup = backup_dir / f"{stamp}-{n}-{SOUL}"
            n += 1
        backup.write_bytes(old)
    _atomic_write(target, new)
    marker = (
        f"{_version(profiles_root, role)} sha256={hashlib.sha256(new).hexdigest()} synced={stamp}\n"
    )
    _atomic_write(target_dir / MARKER, marker.encode("utf-8"))
    return Result(role, "written", target, diff=diff, backup=backup)


def run(
    cfg: dict,
    hermes_home: Path,
    profiles_root: Path,
    roles: list[str],
    apply: bool,
    stamp: str | None = None,
) -> list[Result]:
    stamp = stamp or datetime.now().strftime("%Y%m%d-%H%M%S")
    return [sync_role(cfg, r, hermes_home, profiles_root, apply, stamp) for r in roles]


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Sync harness SOUL.md files into Hermes profiles.")
    parser.add_argument("--apply", action="store_true", help="write files (default is a dry run)")
    parser.add_argument("--role", action="append", help="limit to this role (repeatable)")
    parser.add_argument("--hermes-home", default=None, help="override the resolved Hermes home")
    parser.add_argument("--config", default=None)
    parser.add_argument("--profiles-root", default=str(REPO_ROOT / "profiles"))
    args = parser.parse_args(argv)

    try:
        cfg = harness_config.load(args.config)
    except harness_config.ConfigError as exc:
        print(f"ConfigError: {exc}", file=sys.stderr)
        return 2
    roles = args.role or cfg["roles"]
    unknown = [r for r in roles if r not in cfg["roles"]]
    if unknown:
        print(f"unknown role(s): {', '.join(unknown)}", file=sys.stderr)
        return 2

    home = Path(args.hermes_home) if args.hermes_home else harness_config.resolve_hermes_home(cfg)
    mode = "APPLY" if args.apply else "DRY RUN (pass --apply to write)"
    print(f"Hermes home: {home}\nMode: {mode}\n")

    results = run(cfg, home, Path(args.profiles_root), roles, args.apply)
    for r in results:
        print(f"[{r.role}] {r.state}: {r.target}")
        if r.message:
            print(f"    {r.message}")
        if r.backup:
            print(f"    backup: {r.backup}")
        if r.diff and not args.apply:
            print(r.diff)
    pending = sum(r.state == "changed" for r in results)
    if pending:
        print(f"\n{pending} role(s) would change. Re-run with --apply to write them.")
    return 1 if any(r.state == "missing-source" for r in results) else 0


if __name__ == "__main__":
    raise SystemExit(main())
