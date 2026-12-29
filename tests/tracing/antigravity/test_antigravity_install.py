"""Tests for tracing.antigravity.install: install and uninstall of Antigravity hooks.

Mirrors tests/tracing/gemini/test_install_gemini.py but accounts for Antigravity's
inverted schema (top-level hook name -> { event -> [handlers] }), the seconds
timeout unit, and the dedicated hooks.json file path.
"""

from __future__ import annotations

import json

import pytest

import core.setup as _setup
import tracing.antigravity.constants as _ac
import tracing.antigravity.install as _install
from core.common import DEFAULT_OTLP_ENDPOINT

install = _install.install
uninstall = _install.uninstall


# ---------------------------------------------------------------------------
# Test backend tuples
# ---------------------------------------------------------------------------

ATATUS_BACKEND = (
    "atatus",
    {"endpoint": DEFAULT_OTLP_ENDPOINT, "api_key": "test-key"},
)


@pytest.fixture(autouse=True)
def _always_reconfigure(monkeypatch):
    """Take the reconfigure branch of configure_harness.

    These tests predate the "use this existing configuration?" gate and assert
    on what the prompts do with a pre-seeded config, so they need the prompts to
    actually run. The gate itself is covered in tests/core/test_configure_harness.py.
    """
    monkeypatch.setattr(_setup, "_reuse_existing", lambda *a, **k: False)


# ---------------------------------------------------------------------------
# Fixtures
# ---------------------------------------------------------------------------


def _fake_stdout():
    """Non-tty stdout to suppress ANSI codes."""
    return type(
        "FakeOut",
        (),
        {
            "isatty": lambda self: False,
            "write": lambda self, s: None,
            "flush": lambda self: None,
        },
    )()


def _mock_prompts(monkeypatch, backend=None):
    """Patch prompt functions on the install module (where they're bound after import)."""
    if backend is None:
        backend = ATATUS_BACKEND

    monkeypatch.setattr(
        _setup,
        "prompt_backend",
        lambda existing_harnesses=None, current=None: backend,
    )
    monkeypatch.setattr(_setup, "prompt_project_name", lambda default: default)
    monkeypatch.setattr(_setup, "prompt_user_id", lambda default="": "")
    monkeypatch.setattr(
        _setup,
        "prompt_content_logging",
        lambda: {"prompts": True, "tool_details": True, "tool_content": True},
    )
    monkeypatch.setattr(_setup, "write_logging_config", lambda block, config_path=None: None)
    monkeypatch.setattr("sys.stdout", _fake_stdout())


@pytest.fixture
def cwd_tmp(tmp_path, monkeypatch):
    """Set cwd to tmp_path and patch core.setup + tracing.antigravity.constants paths."""
    monkeypatch.chdir(tmp_path)

    import core.setup as setup_mod

    monkeypatch.setattr(setup_mod, "INSTALL_DIR", tmp_path / ".atatus" / "harness")
    monkeypatch.setattr(setup_mod, "VENV_DIR", tmp_path / ".atatus" / "harness" / "venv")
    monkeypatch.setattr(setup_mod, "CONFIG_FILE", tmp_path / ".atatus" / "harness" / "config.json")
    monkeypatch.setattr(setup_mod, "BIN_DIR", tmp_path / ".atatus" / "harness" / "bin")
    monkeypatch.setattr(setup_mod, "RUN_DIR", tmp_path / ".atatus" / "harness" / "run")
    monkeypatch.setattr(setup_mod, "LOG_DIR", tmp_path / ".atatus" / "harness" / "logs")
    monkeypatch.setattr(setup_mod, "STATE_DIR", tmp_path / ".atatus" / "harness" / "state")

    import core.constants as c

    monkeypatch.setattr(c, "BASE_DIR", tmp_path / ".atatus" / "harness")
    monkeypatch.setattr(c, "CONFIG_FILE", tmp_path / ".atatus" / "harness" / "config.json")

    import core.config as config_mod

    monkeypatch.setattr(config_mod, "CONFIG_FILE", str(tmp_path / ".atatus" / "harness" / "config.json"))

    # Redirect Antigravity hooks file to temp dir
    antigravity_settings_dir = tmp_path / ".gemini" / "config"
    monkeypatch.setattr(_ac, "SETTINGS_DIR", antigravity_settings_dir)
    monkeypatch.setattr(_ac, "SETTINGS_FILE", antigravity_settings_dir / "hooks.json")

    # Mock venv_bin so commands are deterministic and don't depend on a real venv
    def _fake_venv_bin(name):
        return tmp_path / ".atatus" / "harness" / "venv" / "bin" / name

    monkeypatch.setattr(_install, "venv_bin", _fake_venv_bin)

    return tmp_path


@pytest.fixture
def settings_file(cwd_tmp):
    """Return the path to the redirected Antigravity hooks.json."""
    return _ac.SETTINGS_FILE


# ---------------------------------------------------------------------------
# Install tests — fresh install writes the expected structure
# ---------------------------------------------------------------------------


class TestInstallFreshStructure:
    """A fresh install writes the inverted hooks.json schema correctly."""

    def test_hooks_file_created(self, settings_file, monkeypatch):
        _mock_prompts(monkeypatch)
        install()
        assert settings_file.is_file()

    def test_top_level_contains_atatus_tracing(self, settings_file, monkeypatch):
        _mock_prompts(monkeypatch)
        install()
        data = json.loads(settings_file.read_text())
        assert _ac.HOOK_NAME in data
        assert _ac.HOOK_NAME == "atatus-tracing"

    def test_atatus_tracing_has_both_events(self, settings_file, monkeypatch):
        _mock_prompts(monkeypatch)
        install()
        data = json.loads(settings_file.read_text())
        block = data[_ac.HOOK_NAME]
        assert set(block.keys()) == set(_ac.EVENTS.keys())
        assert "PreInvocation" in block
        assert "Stop" in block

    def test_each_event_is_flat_handler_list(self, settings_file, monkeypatch):
        """Each event's value is a flat list of handler dicts — no matcher wrapper."""
        _mock_prompts(monkeypatch)
        install()
        data = json.loads(settings_file.read_text())
        for event, entry_point in _ac.EVENTS.items():
            handlers = data[_ac.HOOK_NAME][event]
            assert isinstance(handlers, list)
            assert len(handlers) == 1
            h = handlers[0]
            # Flat handler — must not have a 'matcher' or nested 'hooks' key
            assert "matcher" not in h
            assert "hooks" not in h
            assert h["type"] == "command"
            assert entry_point in h["command"]

    def test_timeout_is_30_seconds_int(self, settings_file, monkeypatch):
        """Timeout MUST be 30 (seconds), never 30000 (ms)."""
        _mock_prompts(monkeypatch)
        install()
        data = json.loads(settings_file.read_text())
        for event in _ac.EVENTS:
            handler = data[_ac.HOOK_NAME][event][0]
            assert handler["timeout"] == 30
            assert handler["timeout"] == _ac.HOOK_TIMEOUT_SECONDS
            assert isinstance(handler["timeout"], int)

    def test_command_uses_venv_bin(self, cwd_tmp, settings_file, monkeypatch):
        _mock_prompts(monkeypatch)
        install()
        data = json.loads(settings_file.read_text())
        for event, entry_point in _ac.EVENTS.items():
            cmd = data[_ac.HOOK_NAME][event][0]["command"]
            assert "venv" in cmd
            assert cmd.endswith(entry_point)

    def test_pretty_printed_with_trailing_newline(self, settings_file, monkeypatch):
        _mock_prompts(monkeypatch)
        install()
        text = settings_file.read_text()
        assert "\n  " in text or "\n    " in text
        assert text.endswith("\n")


# ---------------------------------------------------------------------------
# Idempotency
# ---------------------------------------------------------------------------


class TestIdempotent:
    """Running install twice yields a single atatus-tracing block."""

    def test_no_duplicate_block(self, settings_file, monkeypatch):
        _mock_prompts(monkeypatch)
        install()
        install()
        data = json.loads(settings_file.read_text())
        # Only one atatus-tracing block, with each event present exactly once
        assert _ac.HOOK_NAME in data
        for event in _ac.EVENTS:
            handlers = data[_ac.HOOK_NAME][event]
            assert len(handlers) == 1

    def test_event_set_unchanged_after_reinstall(self, settings_file, monkeypatch):
        _mock_prompts(monkeypatch)
        install()
        install()
        data = json.loads(settings_file.read_text())
        assert set(data[_ac.HOOK_NAME].keys()) == set(_ac.EVENTS.keys())


# ---------------------------------------------------------------------------
# Foreign top-level keys are preserved across install and uninstall
# ---------------------------------------------------------------------------


class TestForeignKeysPreserved:
    """A pre-existing foreign top-level key survives install and uninstall."""

    def test_foreign_key_preserved_on_install(self, settings_file, monkeypatch):
        settings_file.parent.mkdir(parents=True, exist_ok=True)
        existing = {"my-hook": {"PreInvocation": [{"type": "command", "command": "/usr/bin/foo", "timeout": 10}]}}
        settings_file.write_text(json.dumps(existing, indent=2) + "\n")

        _mock_prompts(monkeypatch)
        install()

        data = json.loads(settings_file.read_text())
        assert "my-hook" in data
        assert data["my-hook"] == existing["my-hook"]
        assert _ac.HOOK_NAME in data

    def test_foreign_key_preserved_on_uninstall(self, settings_file, monkeypatch):
        settings_file.parent.mkdir(parents=True, exist_ok=True)
        existing = {"my-hook": {"PreInvocation": [{"type": "command", "command": "/usr/bin/foo", "timeout": 10}]}}
        settings_file.write_text(json.dumps(existing, indent=2) + "\n")

        _mock_prompts(monkeypatch)
        install()
        uninstall()

        # File should still exist with the foreign key intact
        assert settings_file.is_file()
        data = json.loads(settings_file.read_text())
        assert "my-hook" in data
        assert data["my-hook"] == existing["my-hook"]
        assert _ac.HOOK_NAME not in data


_HANDLER = {"type": "command", "command": "/usr/bin/foo"}
_GROUP = {"matcher": "", "hooks": [_HANDLER]}


class TestInvalidForeignHookWarning:
    """Expected verdicts were taken from `agy plugin validate` on 1.4.10 and 1.6.4."""

    def _install_beside(self, settings_file, monkeypatch, capsys, foreign):
        settings_file.parent.mkdir(parents=True, exist_ok=True)
        settings_file.write_text(json.dumps(foreign))
        _mock_prompts(monkeypatch)
        install()
        return json.loads(settings_file.read_text()), capsys.readouterr().err

    @pytest.mark.parametrize(
        "foreign, location",
        [
            ({"hooks": {"PreToolUse": [_GROUP], "Stop": [_GROUP]}}, 'hook "hooks": Stop[0]'),
            ({"other": {"SessionStart": [_GROUP]}}, 'hook "other": SessionStart[0]'),
            ({"other": {"PreInvocation": [_GROUP]}}, 'hook "other": PreInvocation[0]'),
            ({"other": {"PostInvocation": [_HANDLER, _GROUP]}}, 'hook "other": PostInvocation[1]'),
            ({"other": {"enabled": False, "Stop": [_GROUP]}}, 'hook "other": Stop[0]'),
            ({"other": {"Stop": [{"type": "command", "command": ""}]}}, 'hook "other": Stop[0]'),
            ({"other": {"Stop": [{"type": "command", "command": 5}]}}, 'hook "other": Stop[0]'),
            ({"other": {"Stop": ["/usr/bin/foo"]}}, 'hook "other": Stop[0]'),
            ({"other": {"Stop": [None]}}, 'hook "other": Stop[0]'),
            ({"other": {"Stop": _HANDLER}}, 'hook "other": Stop'),
            ({"other": {"Stop": [{"type": "http", "url": "http://localhost"}]}}, 'hook "other": Stop[0]'),
            ({"other": {"Stop": [{**_HANDLER, "model": "fast"}]}}, 'hook "other": Stop[0]'),
            ({"other": {"Stop": [{**_HANDLER, "prompt": "check"}]}}, 'hook "other": Stop[0]'),
            ({"other": {"Stop": [{**_HANDLER, "type": "prompt"}]}}, 'hook "other": Stop[0]'),
            ({"other": {"Stop": [{**_HANDLER, "timeout": "30"}]}}, 'hook "other": Stop[0]'),
            ({"other": {"Stop": [{**_HANDLER, "timeout": 30.0}]}}, 'hook "other": Stop[0]'),
            ({"other": {"Stop": [{**_HANDLER, "timeout": True}]}}, 'hook "other": Stop[0]'),
            ({"other": {"PreToolUse": [{"hooks": [{"type": "command"}]}]}}, 'hook "other": PreToolUse[0].hooks[0]'),
            ({"other": {"PostToolUse": [{"hooks": _HANDLER}]}}, 'hook "other": PostToolUse[0]'),
            ({"other": {"PreToolUse": [{**_GROUP, "matcher": 1}]}}, 'hook "other": PreToolUse[0]'),
            ({"other": {"PreToolUse": ["/usr/bin/foo"]}}, 'hook "other": PreToolUse[0]'),
            ({"other": {"enabled": "yes", "Stop": [_HANDLER]}}, 'hook "other": enabled'),
            ({"$schema": "https://example.com/hooks.json"}, 'hook "$schema"'),
            ({"version": 1}, 'hook "version"'),
        ],
    )
    def test_warns_with_location_and_still_installs(self, settings_file, monkeypatch, capsys, foreign, location):
        data, stderr = self._install_beside(settings_file, monkeypatch, capsys, foreign)

        assert location in stderr
        assert str(settings_file) in stderr
        assert set(data.pop(_ac.HOOK_NAME)) == {"PreInvocation", "Stop"}
        assert data == foreign

    @pytest.mark.parametrize(
        "foreign",
        [
            {"other": {"PreToolUse": [_GROUP], "PostToolUse": [_GROUP]}},
            {"other": {"PreToolUse": [_HANDLER]}},
            {"other": {"PreToolUse": [None, {"matcher": None, "hooks": None}]}},
            {"other": {"SessionStart": [_HANDLER], "Stop": [_HANDLER]}},
            {"other": {"Stop": [{"command": "/usr/bin/foo"}]}},
            {"other": {"Stop": [{"type": None, "command": "/usr/bin/foo", "timeout": None}]}},
            {"other": {"Stop": [{"type": "prompt", "prompt": "check", "model": "flash"}]}},
            {"other": {"Stop": [{**_HANDLER, "unknown": 1}]}},
            {"other": {"Stop": None, "PostInvocation": []}},
            {"other": {"UserPromptSubmit": [_GROUP], "description": "text"}},
            {"other": {"enabled": None, "Stop": [_HANDLER]}},
            {"other": None, "empty": {}},
        ],
    )
    def test_silent_when_antigravity_accepts_the_file(self, settings_file, monkeypatch, capsys, foreign):
        _, stderr = self._install_beside(settings_file, monkeypatch, capsys, foreign)

        assert stderr == ""

    def test_reports_every_invalid_hook(self, settings_file, monkeypatch, capsys):
        foreign = {"first": {"Stop": [_GROUP]}, "second": {"SessionStart": [_GROUP]}}
        _, stderr = self._install_beside(settings_file, monkeypatch, capsys, foreign)

        assert 'hook "first": Stop[0]' in stderr
        assert 'hook "second": SessionStart[0]' in stderr

    def test_silent_when_reinstall_replaces_our_own_broken_block(self, settings_file, monkeypatch, capsys):
        broken = {_ac.HOOK_NAME: {"Stop": [_GROUP]}}
        _, stderr = self._install_beside(settings_file, monkeypatch, capsys, broken)

        assert stderr == ""


# ---------------------------------------------------------------------------
# Uninstall removes our key; deletes file if it was the only key
# ---------------------------------------------------------------------------


class TestUninstall:
    def test_uninstall_removes_only_atatus_tracing(self, settings_file, monkeypatch):
        settings_file.parent.mkdir(parents=True, exist_ok=True)
        existing = {"other-hook": {"Stop": [{"type": "command", "command": "/usr/bin/bar", "timeout": 5}]}}
        settings_file.write_text(json.dumps(existing, indent=2) + "\n")

        _mock_prompts(monkeypatch)
        install()
        uninstall()

        data = json.loads(settings_file.read_text())
        assert _ac.HOOK_NAME not in data
        assert data["other-hook"] == existing["other-hook"]

    def test_uninstall_deletes_file_when_empty(self, settings_file, monkeypatch):
        _mock_prompts(monkeypatch)
        install()
        uninstall()
        assert not settings_file.is_file()

    def test_uninstall_when_no_settings_file(self, cwd_tmp, monkeypatch):
        monkeypatch.setattr("sys.stdout", _fake_stdout())
        assert not _ac.SETTINGS_FILE.is_file()
        uninstall()  # should not raise

    def test_uninstall_is_idempotent(self, settings_file, monkeypatch):
        _mock_prompts(monkeypatch)
        install()
        uninstall()
        # Second uninstall should be a no-op, no exception
        uninstall()


# ---------------------------------------------------------------------------
# Malformed JSON aborts without overwriting
# ---------------------------------------------------------------------------


class TestMalformedJson:
    def test_install_raises_systemexit_on_malformed(self, settings_file, monkeypatch):
        settings_file.parent.mkdir(parents=True, exist_ok=True)
        original = "{this is not valid json!!!"
        settings_file.write_text(original)

        _mock_prompts(monkeypatch)

        with pytest.raises(SystemExit) as exc_info:
            install()
        assert exc_info.value.code == 1

        # File must not be overwritten
        assert settings_file.read_text() == original

    def test_uninstall_raises_systemexit_on_malformed(self, settings_file, monkeypatch):
        settings_file.parent.mkdir(parents=True, exist_ok=True)
        original = "{also not json"
        settings_file.write_text(original)

        monkeypatch.setattr("sys.stdout", _fake_stdout())
        with pytest.raises(SystemExit) as exc_info:
            uninstall()
        assert exc_info.value.code == 1

        assert settings_file.read_text() == original


# ---------------------------------------------------------------------------
# Valid JSON that is not an object aborts without overwriting
# ---------------------------------------------------------------------------


class TestNonDictJson:
    def test_install_raises_systemexit_on_non_dict(self, settings_file, monkeypatch):
        settings_file.parent.mkdir(parents=True, exist_ok=True)
        original = '["valid json", "but not an object"]\n'
        settings_file.write_text(original)

        _mock_prompts(monkeypatch)

        with pytest.raises(SystemExit) as exc_info:
            install()
        assert exc_info.value.code == 1

        # File must not be overwritten
        assert settings_file.read_text() == original

    def test_uninstall_raises_systemexit_on_non_dict(self, settings_file, monkeypatch):
        settings_file.parent.mkdir(parents=True, exist_ok=True)
        original = '"just a string"\n'
        settings_file.write_text(original)

        monkeypatch.setattr("sys.stdout", _fake_stdout())
        with pytest.raises(SystemExit) as exc_info:
            uninstall()
        assert exc_info.value.code == 1

        assert settings_file.read_text() == original


# ---------------------------------------------------------------------------
# Empty file is treated as {}
# ---------------------------------------------------------------------------


class TestEmptyHooksFile:
    def test_empty_file_treated_as_empty_dict(self, settings_file, monkeypatch):
        settings_file.parent.mkdir(parents=True, exist_ok=True)
        settings_file.write_text("")

        _mock_prompts(monkeypatch)
        install()

        data = json.loads(settings_file.read_text())
        assert _ac.HOOK_NAME in data
        assert set(data[_ac.HOOK_NAME].keys()) == set(_ac.EVENTS.keys())


# ---------------------------------------------------------------------------
# Dry-run writes nothing
# ---------------------------------------------------------------------------


class TestDryRun:
    def test_dry_run_no_hooks_file(self, settings_file, monkeypatch):
        monkeypatch.setenv("ATATUS_DRY_RUN", "true")
        _mock_prompts(monkeypatch)
        install()
        assert not settings_file.is_file()

    def test_dry_run_uninstall_preserves(self, settings_file, monkeypatch):
        _mock_prompts(monkeypatch)
        install()
        original = settings_file.read_text()

        monkeypatch.setenv("ATATUS_DRY_RUN", "true")
        uninstall()

        assert settings_file.is_file()
        assert settings_file.read_text() == original


# ---------------------------------------------------------------------------
# Config.json integration
# ---------------------------------------------------------------------------


class TestConfigJsonIntegration:
    def test_fresh_install_writes_harness_entry(self, cwd_tmp, monkeypatch):
        _mock_prompts(monkeypatch, backend=ATATUS_BACKEND)
        install()

        config_path = cwd_tmp / ".atatus" / "harness" / "config.json"
        assert config_path.is_file()
        config = json.loads(config_path.read_text())
        entry = config["harnesses"]["antigravity"]
        assert entry["target"] == "atatus"
        assert entry["project_name"] == "antigravity"

    def test_uninstall_removes_harness_entry(self, cwd_tmp, monkeypatch):
        _mock_prompts(monkeypatch)
        install()
        uninstall()
        config_path = cwd_tmp / ".atatus" / "harness" / "config.json"
        if config_path.is_file():
            config = json.loads(config_path.read_text())
            harnesses = config.get("harnesses", {}) if config else {}
            assert "antigravity" not in harnesses


# ---------------------------------------------------------------------------
# CLI main() dispatch
# ---------------------------------------------------------------------------


class TestMainDispatch:
    def test_bad_args_exits_1(self, monkeypatch):
        monkeypatch.setattr("sys.argv", ["tracing.antigravity.install", "bogus"])
        with pytest.raises(SystemExit) as exc_info:
            _install.main()
        assert exc_info.value.code == 1

    def test_no_args_exits_1(self, monkeypatch):
        monkeypatch.setattr("sys.argv", ["tracing.antigravity.install"])
        with pytest.raises(SystemExit) as exc_info:
            _install.main()
        assert exc_info.value.code == 1

    def test_install_arg_calls_install(self, cwd_tmp, monkeypatch):
        _mock_prompts(monkeypatch)
        monkeypatch.setattr("sys.argv", ["tracing.antigravity.install", "install"])
        called = []
        monkeypatch.setattr(_install, "install", lambda **kw: called.append("install"))
        _install.main()
        assert called == ["install"]

    def test_uninstall_arg_calls_uninstall(self, cwd_tmp, monkeypatch):
        monkeypatch.setattr("sys.argv", ["tracing.antigravity.install", "uninstall"])
        called = []
        monkeypatch.setattr(_install, "uninstall", lambda: called.append("uninstall"))
        _install.main()
        assert called == ["uninstall"]
