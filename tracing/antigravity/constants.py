"""Constants for the Antigravity tracing harness installer.

Antigravity uses a single global hooks file at ``~/.gemini/config/hooks.json``
(distinct from Gemini's ``~/.gemini/settings.json``). The schema is inverted
relative to Gemini: the top level maps ``hookName -> { event -> [handlers] }``,
so each installed hook block owns its own event-to-handlers map. We write our
handlers under the ``atatus-tracing`` top-level key.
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

# Antigravity's global customization dir. The hooks file lives here, NOT at
# ~/.gemini/settings.json (which is Gemini's territory).
SETTINGS_DIR = Path.home() / ".gemini" / "config"
SETTINGS_FILE = SETTINGS_DIR / "hooks.json"

# The CLI's own data directory: per-conversation stores, transcripts and the
# selected-model setting. Read-only for us — it belongs to a running process.
CLI_DATA_DIR = Path.home() / ".gemini" / "antigravity-cli"

# The top-level key we own inside hooks.json. Used by both install() (to write)
# and uninstall() (to identify entries to remove).
HOOK_NAME = "atatus-tracing"

# Map of Antigravity event name -> CLI entry-point script name. These entry-
# point names are registered in pyproject.toml [project.scripts] in the
# wire-entry-points task. Order is preserved when writing hooks.json.
EVENTS: dict[str, str] = {
    "PreInvocation": "atatus-hook-antigravity-pre-invocation",
    "Stop": "atatus-hook-antigravity-stop",
}

FLAT_EVENTS = ("SessionStart", "PreInvocation", "PostInvocation", "Stop")
GROUPED_EVENTS = ("PreToolUse", "PostToolUse")

# Default per-hook timeout in seconds (Antigravity's unit; default is 30).
HOOK_TIMEOUT_SECONDS = 30
