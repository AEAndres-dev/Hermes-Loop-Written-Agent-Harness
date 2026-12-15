"""Load and validate harness.config.json, and resolve the Hermes home directory.

Usage: python -m harness.config [--config PATH]
"""

from __future__ import annotations

import argparse
import copy
import json
import os
import sys
from pathlib import Path
from typing import Any

REPO_ROOT = Path(__file__).resolve().parent.parent
DEFAULT_CONFIG_PATH = REPO_ROOT / "harness.config.json"

# Keys that must be present in the file. Everything else has a default.
REQUIRED_KEYS = ("roles", "worker_roles", "local_endpoint")

DEFAULTS: dict[str, Any] = {
    "hermes_home": None,
    "profile_dirs": {},
    "runner": {"temperature": 0, "seed": 42, "max_tokens": 768, "timeout_s": 120},
    "evolve": {
        "candidates": 4,
        "generations": 3,
        "minibatch_passing_sample": 4,
        "lambda": 0.05,
        "token_budget": 400,
        "max_soul_chars": 4000,
        "mutator": {"base_url": None, "model": None, "temperature": 0.7},
    },
    "max_retries": 2,
}

NUM = (int, float)
# dotted path -> allowed types. bool is rejected separately for numeric fields.
SCHEMA: dict[str, tuple[type, ...]] = {
    "hermes_home": (str, type(None)),
    "roles": (list,),
    "worker_roles": (list,),
    "profile_dirs": (dict,),
    "local_endpoint": (dict,),
    "local_endpoint.base_url": (str,),
    "local_endpoint.model": (str,),
    "runner": (dict,),
    "runner.temperature": NUM,
    "runner.seed": (int,),
    "runner.max_tokens": (int,),
    "runner.timeout_s": NUM,
    "evolve": (dict,),
    "evolve.candidates": (int,),
    "evolve.generations": (int,),
    "evolve.minibatch_passing_sample": (int,),
    "evolve.lambda": NUM,
    "evolve.token_budget": (int,),
    "evolve.max_soul_chars": (int,),
    "evolve.mutator": (dict,),
    "evolve.mutator.base_url": (str,),
    "evolve.mutator.model": (str,),
    "evolve.mutator.temperature": NUM,
    "max_retries": (int,),
}
# Optional keys: validated only when present.
OPTIONAL_SCHEMA: dict[str, tuple[type, ...]] = {
    "local_endpoint.api_key_env": (str, type(None)),
    "evolve.mutator.api_key_env": (str, type(None)),
    "runner.strip_think": (bool,),
    "evolve.mutator.max_tokens": (int,),
    "evolve.mutator.timeout_s": (int, float),
}


class ConfigError(ValueError):
    """Raised when harness.config.json is missing keys or has wrong types."""


def _deep_merge(base: dict, override: dict) -> dict:
    out = copy.deepcopy(base)
    for key, value in override.items():
        if isinstance(value, dict) and isinstance(out.get(key), dict):
            out[key] = _deep_merge(out[key], value)
        else:
            out[key] = copy.deepcopy(value)
    return out


def _get(cfg: dict, dotted: str) -> tuple[bool, Any]:
    node: Any = cfg
    for part in dotted.split("."):
        if not isinstance(node, dict) or part not in node:
            return False, None
        node = node[part]
    return True, node


def validate(cfg: dict) -> dict:
    """Fill defaults and validate. Returns the merged config or raises ConfigError."""
    if not isinstance(cfg, dict):
        raise ConfigError("config root must be a JSON object")
    missing = [k for k in REQUIRED_KEYS if k not in cfg]
    if missing:
        raise ConfigError(f"missing required key(s): {', '.join(missing)}")

    merged = _deep_merge(DEFAULTS, cfg)
    # Mutator endpoint defaults to the local endpoint.
    mut = merged["evolve"]["mutator"]
    if isinstance(merged.get("local_endpoint"), dict):
        if mut.get("base_url") is None:
            mut["base_url"] = merged["local_endpoint"].get("base_url")
        if mut.get("model") is None:
            mut["model"] = merged["local_endpoint"].get("model")
        if "api_key_env" not in mut and "api_key_env" in merged["local_endpoint"]:
            mut["api_key_env"] = merged["local_endpoint"]["api_key_env"]

    errors = []
    for path, types in SCHEMA.items():
        found, value = _get(merged, path)
        if not found:
            errors.append(f"{path}: missing")
            continue
        bad_bool = isinstance(value, bool) and bool not in types
        if bad_bool or not isinstance(value, types):
            names = "/".join("null" if t is type(None) else t.__name__ for t in types)
            errors.append(f"{path}: expected {names}, got {type(value).__name__}")
    for path, types in OPTIONAL_SCHEMA.items():
        found, value = _get(merged, path)
        if found and not isinstance(value, types):
            errors.append(f"{path}: wrong type {type(value).__name__}")
    if errors:
        raise ConfigError("invalid config:\n  " + "\n  ".join(errors))

    for key in ("roles", "worker_roles"):
        if not merged[key] or not all(isinstance(r, str) and r for r in merged[key]):
            raise ConfigError(f"{key}: must be a non-empty list of role names")
    extra = sorted(set(merged["worker_roles"]) - set(merged["roles"]))
    if extra:
        raise ConfigError(f"worker_roles not listed in roles: {', '.join(extra)}")
    for role, folder in merged["profile_dirs"].items():
        if role not in merged["roles"]:
            raise ConfigError(f"profile_dirs: unknown role {role!r}")
        if (
            not isinstance(folder, str)
            or not folder
            or any(c in folder for c in "/\\")
            or folder in (".", "..")
        ):
            raise ConfigError(f"profile_dirs.{role}: must be a plain folder name")
    for path in (
        "evolve.candidates",
        "evolve.token_budget",
        "evolve.max_soul_chars",
        "runner.max_tokens",
    ):
        if _get(merged, path)[1] < 1:
            raise ConfigError(f"{path}: must be >= 1")
    return merged


def load(path: str | Path | None = None) -> dict:
    """Read, merge defaults into, and validate the config file."""
    p = Path(path) if path else DEFAULT_CONFIG_PATH
    try:
        raw = json.loads(p.read_text(encoding="utf-8"))
    except FileNotFoundError:
        raise ConfigError(f"config file not found: {p}") from None
    except json.JSONDecodeError as exc:
        raise ConfigError(f"config file is not valid JSON ({p}): {exc}") from None
    return validate(raw)


def resolve_hermes_home(
    cfg: dict, environ: dict[str, str] | None = None, platform: str | None = None
) -> Path:
    """Config override -> HERMES_HOME -> platform default (matches hermes_constants)."""
    env = os.environ if environ is None else environ
    plat = sys.platform if platform is None else platform

    def expand(value: str) -> Path:
        return Path(os.path.expanduser(os.path.expandvars(value)))

    if cfg.get("hermes_home"):
        return expand(cfg["hermes_home"])
    explicit = env.get("HERMES_HOME", "").strip()
    if explicit:
        return expand(explicit)
    suffix = env.get("HERMES_DATA_DIR_SUFFIX", "")
    if plat == "win32":
        local = env.get("LOCALAPPDATA", "").strip()
        base = Path(local) if local else Path.home() / "AppData" / "Local"
        return base / ("hermes" + suffix)
    return Path.home() / (".hermes" + suffix)


def profile_dir(cfg: dict, role: str, hermes_home: Path) -> Path:
    """Hermes profile folder for a harness role (profile_dirs mapping, else the role name)."""
    return hermes_home / "profiles" / cfg["profile_dirs"].get(role, role)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Print the resolved harness config.")
    parser.add_argument("--config", default=None)
    args = parser.parse_args(argv)
    try:
        cfg = load(args.config)
    except ConfigError as exc:
        print(f"ConfigError: {exc}", file=sys.stderr)
        return 2
    home = resolve_hermes_home(cfg)
    print(json.dumps(cfg, indent=2))
    print(f"\nHermes home: {home}")
    for role in cfg["roles"]:
        d = profile_dir(cfg, role, home)
        state = "exists" if d.is_dir() else "MISSING (create it in Hermes Desktop)"
        print(f"  {role:<10} -> {d}  [{state}]")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
