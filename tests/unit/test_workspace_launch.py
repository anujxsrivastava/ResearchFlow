"""Starting the workspace: a busy port is skipped rather than failing, and the launch scripts exist."""

from __future__ import annotations

import socket
import stat
from pathlib import Path

import pytest
import typer

from sie.workspace_cli import bind_server

ROOT = Path(__file__).resolve().parents[2]


def test_a_busy_port_is_skipped():
    with socket.socket() as busy:
        busy.bind(("127.0.0.1", 0))
        busy.listen()
        port = busy.getsockname()[1]
        server = bind_server(port)
        try:
            assert server.server_address[1] != port
            assert port < server.server_address[1] < port + 10
        finally:
            server.server_close()


def test_port_zero_means_any_free_port_and_a_full_range_fails_clearly():
    server = bind_server(0)
    server.server_close()
    holders = []
    try:
        base = None
        for start in range(41000, 41400, 10):  # find ten consecutive free ports to occupy
            socks = []
            try:
                for p in range(start, start + 3):
                    s = socket.socket()
                    s.bind(("127.0.0.1", p))
                    s.listen()
                    socks.append(s)
            except OSError:
                for s in socks:
                    s.close()
                continue
            holders, base = socks, start
            break
        if base is None:
            pytest.skip("no free port range to occupy")
        with pytest.raises(typer.Exit) as info:
            bind_server(base, tries=3)
        assert info.value.exit_code == 1
    finally:
        for s in holders:
            s.close()


@pytest.mark.parametrize(
    "name", ["Start-Workspace.bat", "start-workspace.command", "start-workspace.sh"]
)
def test_launch_scripts_exist_and_run_the_same_command(name):
    text = (ROOT / name).read_text()
    assert "workspace serve" in text and ".venv" in text and "modeling" in text


@pytest.mark.parametrize("name", ["start-workspace.command", "start-workspace.sh"])
def test_unix_launchers_are_executable(name):
    assert (ROOT / name).stat().st_mode & stat.S_IXUSR


def test_bat_file_uses_windows_line_endings():
    assert b"\r\n" in (ROOT / "Start-Workspace.bat").read_bytes()
