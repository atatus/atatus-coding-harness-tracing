#!/usr/bin/env python3
"""Antigravity tracing harness installer.

Handles install and uninstall for Antigravity CLI tracing hooks. Antigravity
uses ``~/.gemini/config/hooks.json`` (a separate file from Gemini's
``~/.gemini/settings.json``). The schema is *inverted* relative to Gemini:
the top level maps ``hookName -> { event -> [handlers] }``, and the per-event
value is a flat list of handler dicts (no matcher wrapper). The ``timeout``
field is in **seconds**, not milliseconds.

Usage (called by the shell router):
    python tracing/antigravity/install.py install
    python tracing/antigravity/install.py uninstall
"""

from __future__ import annotations

import json
import shlex
import sys

from core.setup import configure_harness, dry_run
from core.setup import err as _err
from core.setup import info, remove_harness_entry, symlink_skills, unlink_skills, venv_bin
from tracing.antigravity import constants as _c

# ---------------------------------------------------------------------------
# JSON helpers
# ---------------------------------------------------------------------------


def _settings_file():
    """Return the current SETTINGS_FILE path (re-read each call for testability)."""
    return _c.SETTINGS_FILE


def _settings_dir():
    """Return the current SETTINGS_DIR path (re-read each call for testability)."""
    return _c.SETTINGS_DIR


def _read_settings() -> dict:
    """Read hooks.json, returning empty dict on missing or empty files.

    Raises ``SystemExit(1)`` on malformed JSON or permission errors so we
    never silently overwrite a user file.
    """
    path = _settings_file()
    if not path.is_file():
        return {}
    try:
        text = path.read_text(encoding="utf-8")
    except OSError as exc:
        _err(f"Cannot read {path}: {exc}")
        raise SystemExit(1)
    if not text.strip():
        info("hooks.json is empty, treating as {}")
        return {}
    try:
        data = json.loads(text)
    except json.JSONDecodeError as exc:
        _err(f"{path} contains invalid JSON; aborting. Please fix the file and retry.\n  {exc}")
        raise SystemExit(1)
    if not isinstance(data, dict):
        _err(f"{path} does not contain a JSON object; aborting. Please fix the file and retry.")
        raise SystemExit(1)
    return data


def _write_settings(data: dict) -> None:
    """Write *data* as pretty-printed JSON to hooks.json."""
    path = _settings_file()
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(data, indent=2) + "\n", encoding="utf-8")


# ---------------------------------------------------------------------------
# Install / uninstall hooks in hooks.json
# ---------------------------------------------------------------------------


def _handler_problems(handler: object, where: str) -> list[str]:
    if handler is None:
        return [f'{where} has no "command"']
    if not isinstance(handler, dict):
        return [f"{where} is not an object"]

    kind = handler.get("type") or "command"
    if kind not in ("command", "prompt"):
        return [f"{where} has unsupported type {json.dumps(kind)}"]

    problems = []
    command = handler.get("command")
    if kind == "command" and not (isinstance(command, str) and command):
        problems.append(f'{where} has no "command"')
    for key in ("prompt", "model") if kind == "command" else ("command",):
        if handler.get(key):
            problems.append(f'{where} is a {kind} hook, so it cannot have "{key}"')
    timeout = handler.get("timeout")
    if timeout is not None and type(timeout) is not int:
        problems.append(f'{where} has a "timeout" that is not a whole number')
    return problems


def _group_problems(group: object, where: str) -> list[str]:
    if group is None:
        return []
    if not isinstance(group, dict):
        return [f"{where} is not an object"]

    problems = []
    if not isinstance(group.get("matcher"), (str, type(None))):
        problems.append(f'{where} has a "matcher" that is not text')
    handlers = group.get("hooks")
    if handlers is None:
        return problems
    if not isinstance(handlers, list):
        return problems + [f'{where} has a "hooks" value that is not a list']
    for i, handler in enumerate(handlers):
        problems += _handler_problems(handler, f"{where}.hooks[{i}]")
    return problems


def _hook_problems(name: str, spec: object) -> list[str]:
    where = f'hook "{name}"'
    if spec is None:
        return []
    if not isinstance(spec, dict):
        return [f"{where} is not an object"]

    problems = []
    if not isinstance(spec.get("enabled"), (bool, type(None))):
        problems.append(f"{where}: enabled is not true or false")
    for event in _c.FLAT_EVENTS + _c.GROUPED_EVENTS:
        entries = spec.get(event)
        if entries is None:
            continue
        if not isinstance(entries, list):
            problems.append(f"{where}: {event} is not a list")
            continue
        for i, entry in enumerate(entries):
            at = f"{where}: {event}[{i}]"
            if event in _c.GROUPED_EVENTS:
                problems += _group_problems(entry, at)
            elif isinstance(entry, dict) and "hooks" in entry and not entry.get("command"):
                problems.append(f'{at} must be {{"type": "command", "command": "..."}}, without a "hooks" wrapper')
            else:
                problems += _handler_problems(entry, at)
    return problems


def _warn_if_file_will_be_skipped(data: dict) -> None:
    """Warn about invalid hooks: Antigravity skips the whole file, ours included, when any one is."""
    problems = [problem for name, spec in data.items() for problem in _hook_problems(name, spec)]
    if not problems:
        return
    _err(
        f"Warning: Antigravity will skip {_settings_file()}, so tracing will not run until you fix:\n  "
        + "\n  ".join(problems)
    )


def _install_hooks() -> None:
    """Write/merge our hook entries into ~/.gemini/config/hooks.json.

    Antigravity's schema puts the hook name at the top level and maps it to
    a dict of ``event -> [handlers]``. We replace our whole ``HOOK_NAME``
    block on install so re-install is idempotent and all other top-level
    keys are preserved.
    """
    if dry_run():
        info(f"would write Antigravity hooks to {_settings_file()}")
        return

    data = _read_settings()
    data[_c.HOOK_NAME] = {
        event: [
            {
                "type": "command",
                "command": shlex.quote(venv_bin(entry_point).as_posix()),
                "timeout": _c.HOOK_TIMEOUT_SECONDS,
            }
        ]
        for event, entry_point in _c.EVENTS.items()
    }

    _write_settings(data)
    _warn_if_file_will_be_skipped(data)


def _uninstall_hooks() -> None:
    """Remove our hook entries from ~/.gemini/config/hooks.json."""
    path = _settings_file()
    if not path.is_file():
        return

    if dry_run():
        info(f"would remove Antigravity hooks from {path}")
        return

    data = _read_settings()
    data.pop(_c.HOOK_NAME, None)

    if not data:
        path.unlink()
    else:
        _write_settings(data)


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
