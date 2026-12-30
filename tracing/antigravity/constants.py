"""Constants for the Antigravity tracing harness installer.

Our hooks live in a plugin folder of our own under ``~/.gemini/config/plugins/``.
Antigravity also has a ``~/.gemini/config/hooks.json`` that every tool shares, but
it skips that whole file when any one entry is invalid, so another tool's mistake
would switch tracing off. The schema is inverted relative to Gemini: the top level
maps ``hookName -> { event -> [handlers] }``.
"""

from __future__ import annotations

from pathlib import Path

HARNESS_NAME = "antigravity"
DISPLAY_NAME = "Antigravity"

# Signal for the "is this harness actually installed?" pre-check. Deliberately
# the CLI's own data dir and not ~/.gemini: that one belongs to Gemini CLI, so
# using it would report Antigravity as installed on any machine running Gemini.
# No binary name — Antigravity ships as an IDE, not a command on PATH.
HARNESS_HOME = ".gemini/antigravity-cli"

# Antigravity's global customization dir. SETTINGS_FILE is the hooks file shared by
# every tool; older versions wrote our entry there.
SETTINGS_DIR = Path.home() / ".gemini" / "config"
SETTINGS_FILE = SETTINGS_DIR / "hooks.json"

# The CLI's own data directory: per-conversation stores, transcripts and the
# selected-model setting. Read-only for us — it belongs to a running process.
CLI_DATA_DIR = Path.home() / ".gemini" / "antigravity-cli"

# Names both our plugin folder and our top-level key inside hooks.json.
HOOK_NAME = "atatus-tracing"

PLUGIN_MANIFEST_FILE = SETTINGS_DIR / "plugins" / HOOK_NAME / "plugin.json"
PLUGIN_HOOKS_FILE = SETTINGS_DIR / "plugins" / HOOK_NAME / "hooks.json"

# Map of Antigravity event name -> CLI entry-point script name. These entry-
# point names are registered in pyproject.toml [project.scripts] in the
# wire-entry-points task. Order is preserved when writing hooks.json.
EVENTS: dict[str, str] = {
    "PreInvocation": "atatus-hook-antigravity-pre-invocation",
    "Stop": "atatus-hook-antigravity-stop",
}

# Default per-hook timeout in seconds (Antigravity's unit; default is 30).
HOOK_TIMEOUT_SECONDS = 30
