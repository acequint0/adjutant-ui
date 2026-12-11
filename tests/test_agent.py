#!/usr/bin/env python3
"""Coding-agent picker: freebuff install on first Adjutant FB use, then PTY switch."""
from __future__ import annotations

import importlib.util
import json
import os
import subprocess
import sys
import tempfile
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parents[1]
spec = importlib.util.spec_from_file_location("adjutant_server", ROOT / "server.py")
mod = importlib.util.module_from_spec(spec)
sys.modules["adjutant_server"] = mod
assert spec.loader is not None
spec.loader.exec_module(mod)


def test_ui_offers_both_agents() -> None:
    html = (ROOT / "www" / "index.html").read_text(encoding="utf-8")
    css = (ROOT / "www" / "app.css").read_text(encoding="utf-8")
    js = (ROOT / "www" / "app.js").read_text(encoding="utf-8")
    assert 'id="btn-agent"' in html
    assert "Coding agent" in html
    assert "Grok (adjutant)" in html
    assert "Adjutant FB" in html
    assert 'data-provider="grok"' in html
    assert 'data-provider="freebuff"' in html
    assert "html.fb" in css
    assert "#3d8bff" in css
    assert "/api/agent" in js
    assert "/api/session/switch" in js
    assert "TERM_THEME_FB" in js
    assert "npm install -g freebuff" in js
    assert "persist: false" in js


def test_provider_defaults_to_grok() -> None:
    with tempfile.TemporaryDirectory() as td:
        old_state = os.environ.get("ADJUTANT_STATE_DIR")
        os.environ["ADJUTANT_STATE_DIR"] = td
        try:
            assert mod.load_agent_provider() == "grok"
            got = mod.select_provider("claude")
            assert got["ok"] is False
            assert mod.load_agent_provider() == "grok"
        finally:
            if old_state is None:
                os.environ.pop("ADJUTANT_STATE_DIR", None)
            else:
                os.environ["ADJUTANT_STATE_DIR"] = old_state


def test_first_select_installs_freebuff_once() -> None:
    with tempfile.TemporaryDirectory() as td:
        root = Path(td)
        script = root / "freebuff.js"
        node = root / "node"
        node.write_text("", encoding="utf-8")
        old = {
            "ADJUTANT_STATE_DIR": os.environ.get("ADJUTANT_STATE_DIR"),
            "ADJUTANT_FREEBUFF": os.environ.get("ADJUTANT_FREEBUFF"),
        }
        os.environ["ADJUTANT_STATE_DIR"] = td
        os.environ.pop("ADJUTANT_FREEBUFF", None)
        mod.reset_agent_cache()
        seen: list[str] = []

        def which(name: str) -> str | None:
            if name in ("node", "node.exe"):
                return str(node)
            if name in ("npm", "npm.cmd"):
                return str(root / "npm")
            return None

        def run(cmd, **kwargs):
            text = cmd if isinstance(cmd, str) else " ".join(cmd)
            seen.append(text)
            script.write_text("console.log('freebuff')\n", encoding="utf-8")
            os.environ["ADJUTANT_FREEBUFF"] = str(script)
            return subprocess.CompletedProcess(cmd, 0, stdout="added freebuff", stderr="")

        try:
            with mock.patch.object(mod.shutil, "which", side_effect=which):
                with mock.patch.object(mod.subprocess, "run", side_effect=run):
                    first = mod.select_provider("freebuff", False)
                    assert first["ok"] is True, first
                    assert first["already"] is False, first
                    assert mod.load_agent_provider() == "grok"
                    installs = [item for item in seen if "install" in item and "freebuff" in item]
                    assert installs, seen
                    mod.reset_agent_cache()
                    second = mod.select_provider("freebuff", True)
            assert second["ok"] is True, second
            assert second["already"] is True, second
            installs = [item for item in seen if "install" in item and "freebuff" in item]
            assert installs == [installs[0]]
            assert mod.load_agent_provider() == "freebuff"
            argv, mode = mod.build_argv(False, ["--help"])
            assert mode == "FREEBUFF"
            assert argv[0] == str(node)
            assert argv[-1] == "--help"
        finally:
            mod.reset_agent_cache()
            for key, value in old.items():
                if value is None:
                    os.environ.pop(key, None)
                else:
                    os.environ[key] = value


if __name__ == "__main__":
    for fn in [
        test_ui_offers_both_agents,
        test_provider_defaults_to_grok,
        test_first_select_installs_freebuff_once,
    ]:
        fn()
        print("ok", fn.__name__)
    print("all passed")
