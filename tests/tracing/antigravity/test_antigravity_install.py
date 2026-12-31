"""Tests for tracing.antigravity.install: install and uninstall of Antigravity hooks.

Mirrors tests/tracing/gemini/test_install_gemini.py but accounts for Antigravity's
inverted schema (top-level hook name -> { event -> [handlers] }), the seconds
timeout unit, and hooks living in a plugin folder of their own.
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

    # Redirect both Antigravity hooks files to temp dir
    antigravity_settings_dir = tmp_path / ".gemini" / "config"
    monkeypatch.setattr(_ac, "SETTINGS_DIR", antigravity_settings_dir)
    monkeypatch.setattr(_ac, "SETTINGS_FILE", antigravity_settings_dir / "hooks.json")
    plugin_dir = antigravity_settings_dir / "plugins" / "atatus-tracing"
    monkeypatch.setattr(_ac, "PLUGIN_MANIFEST_FILE", plugin_dir / "plugin.json")
    monkeypatch.setattr(_ac, "PLUGIN_HOOKS_FILE", plugin_dir / "hooks.json")

    # Mock venv_bin so commands are deterministic and don't depend on a real venv
    def _fake_venv_bin(name):
        return tmp_path / ".atatus" / "harness" / "venv" / "bin" / name

    monkeypatch.setattr(_install, "venv_bin", _fake_venv_bin)

    return tmp_path


@pytest.fixture
def settings_file(cwd_tmp):
    """Return the path to the redirected hooks.json that Antigravity shares between tools."""
    _ac.SETTINGS_FILE.parent.mkdir(parents=True)
    return _ac.SETTINGS_FILE


@pytest.fixture
def plugin_hooks(cwd_tmp):
    """Return the path to the redirected hooks.json inside our own plugin folder."""
    return _ac.PLUGIN_HOOKS_FILE


# ---------------------------------------------------------------------------
# Install tests — fresh install writes the expected structure
# ---------------------------------------------------------------------------


class TestInstallFreshStructure:
    """A fresh install writes the inverted hooks.json schema correctly."""

    def test_hooks_file_created(self, plugin_hooks, monkeypatch):
        _mock_prompts(monkeypatch)
        install()
        assert plugin_hooks.is_file()

    def test_manifest_marks_the_folder_as_a_plugin(self, plugin_hooks, monkeypatch):
        _mock_prompts(monkeypatch)
        install()
        manifest = json.loads((plugin_hooks.parent / "plugin.json").read_text())
        assert manifest["name"] == "atatus-tracing"

    def test_shared_hooks_file_is_not_created(self, settings_file, monkeypatch):
        _mock_prompts(monkeypatch)
        install()
        assert not settings_file.exists()

    def test_top_level_contains_atatus_tracing(self, plugin_hooks, monkeypatch):
        _mock_prompts(monkeypatch)
        install()
        data = json.loads(plugin_hooks.read_text())
        assert _ac.HOOK_NAME in data
        assert _ac.HOOK_NAME == "atatus-tracing"

    def test_atatus_tracing_has_both_events(self, plugin_hooks, monkeypatch):
        _mock_prompts(monkeypatch)
        install()
        data = json.loads(plugin_hooks.read_text())
        block = data[_ac.HOOK_NAME]
        assert set(block.keys()) == set(_ac.EVENTS.keys())
        assert "PreInvocation" in block
        assert "Stop" in block

    def test_each_event_is_flat_handler_list(self, plugin_hooks, monkeypatch):
        """Each event's value is a flat list of handler dicts — no matcher wrapper."""
        _mock_prompts(monkeypatch)
        install()
        data = json.loads(plugin_hooks.read_text())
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

    def test_timeout_is_30_seconds_int(self, plugin_hooks, monkeypatch):
        """Timeout MUST be 30 (seconds), never 30000 (ms)."""
        _mock_prompts(monkeypatch)
        install()
        data = json.loads(plugin_hooks.read_text())
        for event in _ac.EVENTS:
            handler = data[_ac.HOOK_NAME][event][0]
            assert handler["timeout"] == 30
            assert handler["timeout"] == _ac.HOOK_TIMEOUT_SECONDS
            assert isinstance(handler["timeout"], int)

    def test_command_uses_venv_bin(self, cwd_tmp, plugin_hooks, monkeypatch):
        _mock_prompts(monkeypatch)
        install()
        data = json.loads(plugin_hooks.read_text())
        for event, entry_point in _ac.EVENTS.items():
            cmd = data[_ac.HOOK_NAME][event][0]["command"]
            assert "venv" in cmd
            assert cmd.endswith(entry_point)

    def test_pretty_printed_with_trailing_newline(self, plugin_hooks, monkeypatch):
        _mock_prompts(monkeypatch)
        install()
        text = plugin_hooks.read_text()
        assert "\n  " in text or "\n    " in text
        assert text.endswith("\n")


# ---------------------------------------------------------------------------
# Idempotency
# ---------------------------------------------------------------------------


class TestIdempotent:
    """Running install twice yields a single atatus-tracing block."""

    def test_no_duplicate_block(self, plugin_hooks, monkeypatch):
        _mock_prompts(monkeypatch)
        install()
        install()
        data = json.loads(plugin_hooks.read_text())
        # Only one atatus-tracing block, with each event present exactly once
        assert _ac.HOOK_NAME in data
        for event in _ac.EVENTS:
            handlers = data[_ac.HOOK_NAME][event]
            assert len(handlers) == 1

    def test_event_set_unchanged_after_reinstall(self, plugin_hooks, monkeypatch):
        _mock_prompts(monkeypatch)
        install()
        install()
        data = json.loads(plugin_hooks.read_text())
        assert set(data[_ac.HOOK_NAME].keys()) == set(_ac.EVENTS.keys())


_OURS = {"Stop": [{"type": "command", "command": "/old/venv/bin/atatus-hook-antigravity-stop", "timeout": 30}]}
_VALID = {"other": {"Stop": [{"type": "command", "command": "/usr/bin/foo"}]}}
_WRAPPED_STOP = {"hooks": {"Stop": [{"matcher": "", "hooks": [{"type": "command", "command": "/usr/bin/foo"}]}]}}


class TestSharedHooksFileOnInstall:
    """Older versions wrote our entry to the shared file; a leftover would trace every turn twice."""

    @pytest.mark.parametrize(
        "content",
        [json.dumps(_VALID), json.dumps(_WRAPPED_STOP), "{not json", '["not an object"]', "", '{"a": "\u00e9"}'],
    )
    def test_file_without_our_entry_is_left_byte_for_byte(
        self, settings_file, plugin_hooks, monkeypatch, capsys, content
    ):
        settings_file.write_bytes(content.encode("utf-8"))
        _mock_prompts(monkeypatch)
        install()

        assert settings_file.read_bytes() == content.encode("utf-8")
        assert plugin_hooks.is_file()
        assert capsys.readouterr().err == ""

    @pytest.mark.parametrize("foreign", [_VALID, _WRAPPED_STOP])
    def test_upgrade_moves_only_our_entry(self, settings_file, plugin_hooks, monkeypatch, foreign):
        settings_file.write_text(json.dumps({**foreign, "atatus-tracing": _OURS}))
        _mock_prompts(monkeypatch)
        install()

        assert json.loads(settings_file.read_text()) == foreign
        assert set(json.loads(plugin_hooks.read_text())["atatus-tracing"]) == {"PreInvocation", "Stop"}

    def test_upgrade_deletes_the_shared_file_when_only_ours_was_in_it(self, settings_file, plugin_hooks, monkeypatch):
        settings_file.write_text(json.dumps({"atatus-tracing": _OURS}))
        _mock_prompts(monkeypatch)
        install()

        assert not settings_file.exists()
        assert plugin_hooks.is_file()

    def test_upgrade_reads_a_file_saved_with_a_byte_order_mark(self, settings_file, monkeypatch):
        settings_file.write_text(json.dumps({**_VALID, "atatus-tracing": _OURS}), encoding="utf-8-sig")
        _mock_prompts(monkeypatch)
        install()

        assert json.loads(settings_file.read_text(encoding="utf-8-sig")) == _VALID

    def test_unremovable_old_entry_is_reported_and_tracing_still_installs(
        self, settings_file, plugin_hooks, monkeypatch, capsys
    ):
        original = '{"atatus-tracing": {"Stop": [}'
        settings_file.write_text(original)
        _mock_prompts(monkeypatch)
        install()

        assert settings_file.read_text() == original
        assert plugin_hooks.is_file()
        assert str(settings_file) in capsys.readouterr().err

    def test_old_entry_survives_when_the_plugin_cannot_be_written(self, settings_file, monkeypatch):
        original = json.dumps({"atatus-tracing": _OURS})
        settings_file.write_text(original)
        (settings_file.parent / "plugins").write_text("a file where the folder should be")
        _mock_prompts(monkeypatch)

        with pytest.raises(OSError):
            install()

        assert settings_file.read_text() == original


class TestUninstall:
    def test_removes_the_plugin_folder(self, settings_file, plugin_hooks, monkeypatch):
        _mock_prompts(monkeypatch)
        install()
        uninstall()

        assert not plugin_hooks.parent.exists()
        assert plugin_hooks.parent.parent.is_dir()

    def test_keeps_files_someone_else_put_in_the_plugin_folder(self, plugin_hooks, monkeypatch):
        _mock_prompts(monkeypatch)
        install()
        (plugin_hooks.parent / "notes.txt").write_text("mine")
        uninstall()

        assert [f.name for f in plugin_hooks.parent.iterdir()] == ["notes.txt"]

    def test_removes_an_entry_left_by_an_older_version(self, settings_file, monkeypatch):
        settings_file.write_text(json.dumps({**_VALID, "atatus-tracing": _OURS}))
        monkeypatch.setattr("sys.stdout", _fake_stdout())
        uninstall()

        assert json.loads(settings_file.read_text()) == _VALID

    @pytest.mark.parametrize("content", ["{not json", '"just a string"', json.dumps(_VALID)])
    def test_ignores_a_shared_file_that_does_not_mention_us(self, settings_file, plugin_hooks, monkeypatch, content):
        settings_file.write_text(content)
        _mock_prompts(monkeypatch)
        install()
        uninstall()

        assert settings_file.read_text() == content
        assert not plugin_hooks.exists()

    def test_fails_when_our_old_entry_cannot_be_removed(self, settings_file, plugin_hooks, monkeypatch):
        original = '{"atatus-tracing": {"Stop": [}'
        settings_file.write_text(original)
        _mock_prompts(monkeypatch)
        install()

        with pytest.raises(SystemExit) as exc_info:
            uninstall()

        assert exc_info.value.code == 1
        assert settings_file.read_text() == original
        assert not plugin_hooks.exists()

    def test_uninstall_when_nothing_is_installed(self, cwd_tmp, monkeypatch):
        monkeypatch.setattr("sys.stdout", _fake_stdout())
        uninstall()
        uninstall()


# ---------------------------------------------------------------------------
# Dry-run writes nothing
# ---------------------------------------------------------------------------


class TestDryRun:
    def test_dry_run_install_changes_nothing(self, settings_file, plugin_hooks, monkeypatch):
        original = json.dumps({"atatus-tracing": _OURS})
        settings_file.write_text(original)
        monkeypatch.setenv("ATATUS_DRY_RUN", "true")
        _mock_prompts(monkeypatch)
        install()

        assert settings_file.read_text() == original
        assert not plugin_hooks.parent.exists()

    def test_dry_run_uninstall_changes_nothing(self, settings_file, plugin_hooks, monkeypatch):
        _mock_prompts(monkeypatch)
        install()
        original = json.dumps({"atatus-tracing": _OURS})
        settings_file.write_text(original)

        monkeypatch.setenv("ATATUS_DRY_RUN", "true")
        uninstall()

        assert settings_file.read_text() == original
        assert plugin_hooks.is_file()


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
