#!/usr/bin/env python3
"""
The ONE way to read configuration: config.yaml, with the gitignored
config.local.yaml deep-merged over it.

Why: config.yaml is tracked and the phone now pulls code from GitHub before
every run (scripts/self_update.sh). A personal value typed into config.yaml
either conflicts with the next pull (set on the phone) or publishes the
owner's finances to GitHub (set on the Mac). Personal values therefore live
in config.local.yaml, which never leaves the device. See
config.local.example.yaml for the keys that belong there.

Merge rule: mappings merge key by key, recursively; anything else (a number,
a string, a list) in the local file REPLACES the tracked value.

A local file that exists but cannot be parsed raises. Silently falling back
to the tracked defaults would compute tax at a slab the owner overrode,
which is exactly the kind of quiet wrong answer this project forbids.

The self-test sets MS_IGNORE_LOCAL_CONFIG=1, so critical tests always see the
tracked config and never depend on what one device has in its local file.

  python3 scripts/config_loader.py get model          # one value, for shell
  python3 scripts/config_loader.py get usage.max_turns.india
  python3 scripts/config_loader.py local-keys         # overridden keys only
"""
from __future__ import annotations

import copy
import os
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
TRACKED = "config.yaml"
LOCAL = "config.local.yaml"


def deep_merge(base: dict, over: dict) -> dict:
    """A new dict: `over` merged into a copy of `base`."""
    out = copy.deepcopy(base) if isinstance(base, dict) else {}
    for k, v in (over or {}).items():
        if isinstance(v, dict) and isinstance(out.get(k), dict):
            out[k] = deep_merge(out[k], v)
        else:
            out[k] = copy.deepcopy(v)
    return out


def _read(path: str) -> dict:
    import yaml
    with open(path) as f:
        d = yaml.safe_load(f)
    if d is None:
        return {}
    if not isinstance(d, dict):
        raise ValueError(f"{path} must be a YAML mapping, got {type(d).__name__}")
    return d


def read_yaml(path: str) -> dict:
    """Any other tracked YAML mapping (calendar/global_events.yaml). Kept
    here so the project has one YAML reader; config itself goes through
    load(), which also applies config.local.yaml."""
    return _read(path)


def _use_local(local: bool | None) -> bool:
    if local is not None:
        return local
    return os.environ.get("MS_IGNORE_LOCAL_CONFIG", "") != "1"


def local_overrides(root: str | None = None) -> dict:
    """The parsed config.local.yaml, {} when absent. Raises when it exists
    but is broken (see the module docstring)."""
    p = os.path.join(root or ROOT, LOCAL)
    if not os.path.exists(p):
        return {}
    try:
        return _read(p)
    except Exception as e:  # noqa: BLE001
        raise ValueError(f"{LOCAL} exists but cannot be read ({e}). Fix or "
                         f"remove it: running on the tracked defaults would "
                         f"silently ignore your personal settings.") from e


def load(root: str | None = None, local: bool | None = None) -> dict:
    """config.yaml deep-merged with config.local.yaml."""
    root = root or ROOT
    base = _read(os.path.join(root, TRACKED))
    if not _use_local(local):
        return base
    return deep_merge(base, local_overrides(root))


def section(name: str, root: str | None = None) -> dict:
    """One top-level block as a dict, {} when missing."""
    v = load(root).get(name)
    return v if isinstance(v, dict) else {}


def dotted_keys(d: dict, prefix: str = "") -> list:
    """Leaf keys as dotted paths: {'a': {'b': 1}} -> ['a.b']."""
    out = []
    for k, v in (d or {}).items():
        p = f"{prefix}.{k}" if prefix else str(k)
        if isinstance(v, dict) and v:
            out += dotted_keys(v, p)
        else:
            out.append(p)
    return out


def get(path: str, root: str | None = None, default=None):
    cur = load(root)
    for part in path.split("."):
        if not isinstance(cur, dict) or part not in cur:
            return default
        cur = cur[part]
    return cur


def _shell(v) -> str:
    if v is None:
        return ""
    if isinstance(v, bool):
        return "true" if v else "false"
    if isinstance(v, (list, tuple)):
        return " ".join(_shell(x) for x in v)
    return str(v)


if __name__ == "__main__":
    a = sys.argv[1:]
    if len(a) >= 2 and a[0] == "get":
        print(_shell(get(a[1], default=a[2] if len(a) > 2 else None)))
    elif a and a[0] == "local-keys":
        for k in dotted_keys(local_overrides()):
            print(k)
    else:
        print(__doc__)
        sys.exit(2)
