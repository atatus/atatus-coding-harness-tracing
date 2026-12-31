#!/usr/bin/env python3
"""Antigravity tracing harness installer.

Hooks are installed as an Antigravity plugin of our own, in
``~/.gemini/config/plugins/atatus-tracing/``. The hooks schema is *inverted*
relative to Gemini: the top level maps ``hookName -> { event -> [handlers] }``,
and the per-event value is a flat list of handler dicts (no matcher wrapper).
The ``timeout`` field is in **seconds**, not milliseconds.

Usage (called by the shell router):
    python tracing/antigravity/install.py install
    python tracing/antigravity/install.py uninstall
"""

from __future__ import annotations

import json
import shlex
import sys
from pathlib import Path

from core.setup import configure_harness, dry_run
from core.setup import err as _err
from core.setup import info, remove_harness_entry, symlink_skills, unlink_skills, venv_bin
from tracing.antigravity import constants as _c

# ---------------------------------------------------------------------------
# JSON helpers
# ---------------------------------------------------------------------------


def _write_json(path: Path, data: dict) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(data, indent=2) + "\n", encoding="utf-8")


# ---------------------------------------------------------------------------
# Install / uninstall hooks
# ---------------------------------------------------------------------------


def _remove_shared_entry() -> bool:
    """Remove the entry older versions wrote to the shared hooks.json.

    Returns False when the entry may still be there. A file that cannot be
    parsed is never rewritten, and is only a problem when it mentions us.
    """
    path = _c.SETTINGS_FILE
    if not path.is_file():
        return True

    try:
        text = path.read_text(encoding="utf-8-sig")
        if _c.HOOK_NAME not in text:
            return True
        data = json.loads(text)
        if not isinstance(data, dict) or _c.HOOK_NAME not in data:
            return True
        del data[_c.HOOK_NAME]
        if data:
            _write_json(path, data)
        else:
            path.unlink()
    except (OSError, ValueError) as exc:
        _err(f'Could not remove the old "{_c.HOOK_NAME}" entry from {path}. Please remove it by hand.\n  {exc}')
        return False
    return True


def _install_hooks() -> None:
    """Write our plugin folder, then remove the entry older versions left in the shared file."""
    if dry_run():
        info(f"would write Antigravity hooks to {_c.PLUGIN_HOOKS_FILE}")
        return

    hooks = {
        event: [
            {
                "type": "command",
                "command": shlex.quote(venv_bin(entry_point).as_posix()),
                "timeout": _c.HOOK_TIMEOUT_SECONDS,
            }
        ]
        for event, entry_point in _c.EVENTS.items()
    }
    _write_json(_c.PLUGIN_HOOKS_FILE, {_c.HOOK_NAME: hooks})
    _write_json(
        _c.PLUGIN_MANIFEST_FILE,
        {"name": _c.HOOK_NAME, "description": "Sends Antigravity sessions to Atatus."},
    )
    _remove_shared_entry()


def _uninstall_hooks() -> None:
    """Remove our plugin folder and any entry an older version left in the shared file."""
    if dry_run():
        info(f"would remove Antigravity hooks from {_c.PLUGIN_HOOKS_FILE} and {_c.SETTINGS_FILE}")
        return

    for path in (_c.PLUGIN_MANIFEST_FILE, _c.PLUGIN_HOOKS_FILE):
        if path.is_file():
            path.unlink()
    plugin_dir = _c.PLUGIN_HOOKS_FILE.parent
    if plugin_dir.is_dir() and not any(plugin_dir.iterdir()):
        plugin_dir.rmdir()

    if not _remove_shared_entry():
        raise SystemExit(1)


# ---------------------------------------------------------------------------
# Public API
# ---------------------------------------------------------------------------


def install(with_skills: bool = False) -> None:
    """Install Antigravity tracing hooks and register in config.json."""
    setup = configure_harness(
        _c.HARNESS_NAME,
        display_name=_c.DISPLAY_NAME,
        home_subdir=_c.HARNESS_HOME,
    )
    if setup is None:
        info("Aborted.")
        return

    _install_hooks()

    if with_skills and not dry_run():
        symlink_skills(_c.HARNESS_NAME)

    info("Antigravity tracing installed")


def uninstall() -> None:
    """Remove Antigravity tracing hooks and deregister from config.json."""
    _uninstall_hooks()

    remove_harness_entry(_c.HARNESS_NAME)
    unlink_skills(_c.HARNESS_NAME)
    info("Antigravity tracing uninstalled")


# ---------------------------------------------------------------------------
# CLI entry point
# ---------------------------------------------------------------------------


def main() -> None:
    """Dispatch install / uninstall from the command line."""
    if len(sys.argv) < 2 or sys.argv[1] not in ("install", "uninstall"):
        print(f"usage: {sys.argv[0]} {{install|uninstall}} [--with-skills]", file=sys.stderr)
        sys.exit(1)

    action = sys.argv[1]

    if action == "install":
        install(with_skills="--with-skills" in set(sys.argv[2:]))
    else:
        uninstall()


if __name__ == "__main__":
    main()
