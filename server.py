#!/usr/bin/env python3
"""Adjutant command console: localhost web terminal around Grok Build."""
from __future__ import annotations

import argparse
import asyncio
import base64
import hashlib
import json
import mimetypes
import os
import pty
import secrets
import shutil
import signal
import subprocess
import struct
import sys
import fcntl
import termios
import threading
import time
import urllib.parse
from http import HTTPStatus
from pathlib import Path
from typing import Any

BIND_DEFAULT = os.environ.get("ADJUTANT_BIND", "0.0.0.0")
PORT_DEFAULT = 4747
UI_NAME = "adjutant-ui"
LLAMAFILE_DEFAULT = "http://127.0.0.1:8080"
LLAMAFILE_WAIT_DEFAULT = 90
PROVIDER_GROK = "grok"
PROVIDER_FREEBUFF = "freebuff"
PROVIDERS = (PROVIDER_GROK, PROVIDER_FREEBUFF)
_llamafile_start_lock = threading.Lock()
_agent_lock = threading.Lock()
_freebuff_cached: list[str] | None = None
_freebuff_cached_ok = False

HERE = Path(__file__).resolve().parent
WWW = HERE / "www"


def loopback_host(bind: str) -> str:
    if bind in ("0.0.0.0", "::", "::0", ""):
        return "127.0.0.1"
    return bind


def lan_hosts() -> list[str]:
    import socket

    ips: list[str] = []
    try:
        sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        sock.connect(("8.8.8.8", 80))
        ip = sock.getsockname()[0]
        sock.close()
        if ip and not ip.startswith("127."):
            ips.append(ip)
    except OSError:
        pass
    return ips


def _state_dir() -> Path:
    env = os.environ.get("ADJUTANT_STATE_DIR")
    if env:
        p = Path(env)
    else:
        xdg = os.environ.get("XDG_STATE_HOME")
        if xdg:
            p = Path(xdg) / UI_NAME
        else:
            p = Path.home() / ".local" / "state" / UI_NAME
    p.mkdir(parents=True, exist_ok=True)
    return p


def state_path() -> Path:
    return _state_dir() / "server.json"


def log_path() -> Path:
    return _state_dir() / "server.log"


def clip_path() -> Path:
    env = os.environ.get("ADJUTANT_ONLINE_CLIP")
    if env:
        return Path(env)
    xdg = os.environ.get("XDG_DATA_HOME")
    base = Path(xdg) if xdg else Path.home() / ".local" / "share"
    return base / "adjutant" / "adjutant-online.wav"


def agent_path() -> str | None:
    env = os.environ.get("ADJUTANT_AGENT")
    if env:
        return env
    bundled = Path.home() / ".grok" / "bin" / "agent"
    if bundled.is_file() and os.access(bundled, os.X_OK):
        return str(bundled)
    grok = Path.home() / ".grok" / "bin" / "grok"
    if grok.is_file() and os.access(grok, os.X_OK):
        return str(grok)
    return shutil.which("agent") or shutil.which("grok")


def has_display() -> bool:
    return bool(os.environ.get("DISPLAY") or os.environ.get("WAYLAND_DISPLAY"))


def load_state() -> dict[str, Any] | None:
    p = state_path()
    if not p.is_file():
        return None
    try:
        data = json.loads(p.read_text())
    except (OSError, json.JSONDecodeError):
        return None
    pid = data.get("pid")
    if not isinstance(pid, int):
        return None
    try:
        os.kill(pid, 0)
    except OSError:
        return None
    return data


def is_elevated() -> bool:
    try:
        return os.geteuid() == 0
    except AttributeError:
        return False


def relaunch_argv(cli_args: list[str]) -> list[str]:
    extra = list(cli_args)
    if "--elevated" not in extra:
        extra.insert(0, "--elevated")
    return extra


def should_relaunch_elevated(want_flag: bool, elevated: bool) -> bool:
    return bool(want_flag) and not bool(elevated)


def should_replace_server(require_elevated: bool, state_elevated: bool) -> bool:
    return bool(require_elevated) and not bool(state_elevated)


def relaunch_elevated(cli_args: list[str]) -> None:
    """Re-exec under sudo -E so adjutant and Grok run as root."""
    sudo = shutil.which("sudo") or "sudo"
    script = str(Path(__file__).resolve())
    os.execvp(sudo, [sudo, "-E", sys.executable, script, *relaunch_argv(cli_args)])


def save_state(data: dict[str, Any]) -> None:
    p = state_path()
    tmp = p.with_suffix(".tmp")
    tmp.write_text(json.dumps(data, indent=2))
    tmp.chmod(0o600)
    tmp.replace(p)


def clear_state() -> None:
    try:
        state_path().unlink()
    except FileNotFoundError:
        pass


def play_clip() -> None:
    wav = clip_path()
    if not wav.is_file():
        return
    for cmd in (
        ["paplay", str(wav)],
        ["aplay", "-q", str(wav)],
    ):
        if shutil.which(cmd[0]):
            try:
                os.spawnvp(os.P_NOWAIT, cmd[0], cmd)
            except OSError:
                pass
            return


def run_tui(argv: list[str]) -> None:
    play_clip()
    agent = agent_path()
    if not agent:
        raise SystemExit("adjutant: grok build is not installed (agent/grok not found)")
    os.execv(agent, [agent, *argv])


def open_browser(url: str) -> None:
    chrome = (
        shutil.which("google-chrome")
        or shutil.which("google-chrome-stable")
        or shutil.which("chromium")
        or shutil.which("chromium-browser")
    )
    if chrome:
        subprocess_detach(
            [
                chrome,
                f"--app={url}",
                "--new-window",
                "--autoplay-policy=no-user-gesture-required",
                "--window-size=1440,900",
            ]
        )
        return
    opener = shutil.which("xdg-open")
    if opener:
        subprocess_detach([opener, url])
        return
    print("adjutant: open this URL in a browser:", url)


def subprocess_detach(cmd: list[str]) -> None:
    import subprocess

    subprocess.Popen(
        cmd,
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
        stdin=subprocess.DEVNULL,
        start_new_session=True,
        close_fds=True,
    )


# --- WebSocket -------------------------------------------------------------

WS_MAGIC = b"258EAFA5-E914-47DA-95CA-C5AB0DC85B11"
OP_CONT, OP_TEXT, OP_BIN, OP_CLOSE, OP_PING, OP_PONG = 0, 1, 2, 8, 9, 10


def ws_accept_key(key: str) -> str:
    digest = hashlib.sha1(key.encode("ascii") + WS_MAGIC).digest()
    return base64.b64encode(digest).decode("ascii")


def ws_pack(payload: bytes, opcode: int = OP_BIN) -> bytes:
    n = len(payload)
    header = bytearray()
    header.append(0x80 | opcode)
    if n < 126:
        header.append(n)
    elif n < 65536:
        header.append(126)
        header.extend(struct.pack("!H", n))
    else:
        header.append(127)
        header.extend(struct.pack("!Q", n))
    return bytes(header) + payload


async def ws_read_frame(reader: asyncio.StreamReader) -> tuple[int, bytes]:
    hdr = await reader.readexactly(2)
    opcode = hdr[0] & 0x0F
    masked = bool(hdr[1] & 0x80)
    length = hdr[1] & 0x7F
    if length == 126:
        length = struct.unpack("!H", await reader.readexactly(2))[0]
    elif length == 127:
        length = struct.unpack("!Q", await reader.readexactly(8))[0]
    mask = await reader.readexactly(4) if masked else b""
    payload = await reader.readexactly(length) if length else b""
    if masked:
        payload = bytes(b ^ mask[i % 4] for i, b in enumerate(payload))
    return opcode, payload


# --- PTY -------------------------------------------------------------------

def set_winsize(fd: int, rows: int, cols: int) -> None:
    rows = max(2, min(rows, 500))
    cols = max(2, min(cols, 1000))
    packed = struct.pack("HHHH", rows, cols, 0, 0)
    fcntl.ioctl(fd, termios.TIOCSWINSZ, packed)


def pty_env(cols: int, rows: int, grok_palette: bool = False) -> dict[str, str]:
    """Environment for PTY children.

    Grok's TUI has no custom theme files. Inside Adjutant we drop it to 16-color
    so GrokNight quantizes onto the xterm.js palette (Adjutant red HUD).
    """
    env = os.environ.copy()
    env["COLUMNS"] = str(cols)
    env["LINES"] = str(rows)
    if grok_palette:
        env["TERM"] = "xterm"
        env.pop("COLORTERM", None)
        env.pop("LC_COLORTERM", None)
        theme = os.environ.get("ADJUTANT_GROK_THEME") or "groknight"
        env["GROK_THEME"] = theme
        env["LC_GROK_THEME"] = theme
        env["GROK_APPEARANCE"] = "dark"
        env["LC_GROK_APPEARANCE"] = "dark"
    else:
        env["TERM"] = "xterm-256color"
        env["COLORTERM"] = "truecolor"
    return env


def spawn_pty(
    argv: list[str],
    cwd: str,
    cols: int,
    rows: int,
    grok_palette: bool = False,
    freebuff: bool = False,
) -> tuple[int, int]:
    pid, fd = pty.fork()
    if pid == 0:
        try:
            os.chdir(cwd)
        except OSError:
            pass
        env = pty_env(cols, rows, grok_palette=grok_palette)
        if freebuff:
            env["TERM"] = "xterm-256color"
            env["COLORTERM"] = "truecolor"
            env["FORCE_COLOR"] = "1"
        try:
            os.execvpe(argv[0], argv, env)
        except OSError as exc:
            try:
                os.write(2, f"adjutant: failed to exec {argv[0]}: {exc}\n".encode())
            except OSError:
                pass
            os._exit(127)
    flags = fcntl.fcntl(fd, fcntl.F_GETFL)
    fcntl.fcntl(fd, fcntl.F_SETFL, flags | os.O_NONBLOCK)
    set_winsize(fd, rows, cols)
    return pid, fd


# --- HTTP / server ---------------------------------------------------------

class Session:
    def __init__(self, sid: str, cwd: str, argv: list[str], mode: str) -> None:
        self.id = sid
        self.cwd = cwd
        self.argv = argv
        self.mode = mode
        self.created = time.time()
        self.pid: int | None = None
        self.fd: int | None = None
        self.started = False
        self.ready = asyncio.Event()


class ConsoleServer:
    def __init__(self, bind: str, port: int, token: str) -> None:
        self.bind = bind
        self.port = port
        self.token = token
        self.sessions: dict[str, Session] = {}
        self._server: asyncio.base_events.Server | None = None

    def create_session(self, cwd: str, argv: list[str], mode: str) -> Session:
        sid = secrets.token_urlsafe(12)
        sess = Session(sid, cwd, argv, mode)
        self.sessions[sid] = sess
        return sess

    def _session_cwd(self, from_id: str) -> str:
        src = self.sessions.get(from_id)
        if src and src.cwd and os.path.isdir(src.cwd):
            return src.cwd
        for sess in self.sessions.values():
            if sess.cwd and os.path.isdir(sess.cwd):
                return sess.cwd
        return os.getcwd()

    async def start(self) -> None:
        self._server = await asyncio.start_server(
            self._handle, host=self.bind, port=self.port
        )
        sockets = self._server.sockets or []
        if sockets:
            self.port = sockets[0].getsockname()[1]
        save_state(
            {
                "pid": os.getpid(),
                "port": self.port,
                "bind": self.bind,
                "token": self.token,
                "elevated": is_elevated(),
            }
        )

    async def serve_forever(self) -> None:
        assert self._server is not None
        async with self._server:
            await self._server.serve_forever()

    async def _handle(
        self, reader: asyncio.StreamReader, writer: asyncio.StreamWriter
    ) -> None:
        try:
            line = await asyncio.wait_for(reader.readline(), timeout=15)
            if not line:
                writer.close()
                return
            parts = line.decode("iso-8859-1").strip().split()
            if len(parts) < 2:
                await self._send_status(writer, HTTPStatus.BAD_REQUEST)
                return
            method, raw_path = parts[0], parts[1]
            headers: dict[str, str] = {}
            while True:
                raw = await reader.readline()
                if raw in (b"\r\n", b"\n", b""):
                    break
                if b":" not in raw:
                    continue
                k, v = raw.decode("iso-8859-1").split(":", 1)
                headers[k.strip().lower()] = v.strip()
            parsed = urllib.parse.urlparse(raw_path)
            path = urllib.parse.unquote(parsed.path)
            query = urllib.parse.parse_qs(parsed.query)
            if (
                headers.get("upgrade", "").lower() == "websocket"
                and path.startswith("/ws/")
            ):
                await self._websocket(reader, writer, headers, path)
                return
            body = b""
            n = int(headers.get("content-length") or 0)
            if n:
                body = await reader.readexactly(n)
            await self._http(writer, method, path, query, headers, body)
        except (asyncio.IncompleteReadError, ConnectionError, TimeoutError):
            pass
        finally:
            try:
                writer.close()
                await writer.wait_closed()
            except Exception:
                pass

    async def _http(
        self,
        writer: asyncio.StreamWriter,
        method: str,
        path: str,
        query: dict[str, list[str]],
        headers: dict[str, str],
        body: bytes,
    ) -> None:
        if method == "GET" and path == "/health":
            await self._send_json(writer, {"ok": True, "pid": os.getpid()})
            return
        if method == "GET" and path == "/api/meta":
            await self._send_json(
                writer,
                {
                    "ok": True,
                    "cwd": os.getcwd(),
                    "has_sound": clip_path().is_file(),
                },
            )
            return
        if method == "GET" and path == "/api/agent":
            await self._send_json(writer, await asyncio.to_thread(agent_status))
            return
        if method == "POST" and path == "/api/agent":
            try:
                payload = json.loads(body.decode() or "{}")
            except json.JSONDecodeError:
                await self._send_status(writer, HTTPStatus.BAD_REQUEST)
                return
            provider = str(payload.get("provider") or "")
            persist = bool(payload.get("persist", True))
            await self._send_json(
                writer, await asyncio.to_thread(select_provider, provider, persist)
            )
            return
        if method == "POST" and path == "/api/session/switch":
            try:
                payload = json.loads(body.decode() or "{}")
            except json.JSONDecodeError:
                await self._send_status(writer, HTTPStatus.BAD_REQUEST)
                return
            provider = str(payload.get("provider") or "")
            from_id = str(payload.get("from") or "")
            prepared = await asyncio.to_thread(prepare_switched_session, provider)
            if not prepared.get("ok"):
                await self._send_json(writer, prepared)
                return
            cwd = self._session_cwd(from_id)
            sess = self.create_session(cwd, prepared["argv"], prepared["mode"])
            await self._send_json(
                writer,
                {
                    "ok": True,
                    "id": sess.id,
                    "provider": prepared["provider"],
                    "mode": prepared["mode"],
                },
            )
            return
        if method == "GET" and path == "/api/llamafile":
            await self._send_json(writer, await asyncio.to_thread(probe_llamafile))
            return
        if method == "POST" and path == "/api/llamafile":
            await self._send_json(writer, await asyncio.to_thread(start_llamafile))
            return
        if method == "GET" and path == "/api/sudo":
            await self._send_json(writer, await asyncio.to_thread(probe_sudo))
            return
        if method == "POST" and path == "/api/sudo":
            try:
                payload = json.loads(body.decode() or "{}")
            except json.JSONDecodeError:
                await self._send_status(writer, HTTPStatus.BAD_REQUEST)
                return
            await self._send_json(
                writer, await asyncio.to_thread(set_sudo, bool(payload.get("enabled")))
            )
            return
        if method == "GET" and path == "/api/sudo-app":
            await self._send_json(writer, await asyncio.to_thread(sudo_app_status))
            return
        if method == "POST" and path == "/api/sudo-app":
            try:
                payload = json.loads(body.decode() or "{}")
            except json.JSONDecodeError:
                await self._send_status(writer, HTTPStatus.BAD_REQUEST)
                return
            action = str(payload.get("action") or "")
            await self._send_json(writer, await asyncio.to_thread(sudo_app_action, action))
            return
        if method == "POST" and path == "/api/session":
            if not self._authorized(headers, query):
                await self._send_status(writer, HTTPStatus.UNAUTHORIZED)
                return
            try:
                payload = json.loads(body.decode() or "{}")
            except json.JSONDecodeError:
                await self._send_status(writer, HTTPStatus.BAD_REQUEST)
                return
            cwd = payload.get("cwd") or os.getcwd()
            argv = payload.get("argv")
            mode = payload.get("mode") or "AGENT"
            if not isinstance(argv, list) or not argv:
                await self._send_status(writer, HTTPStatus.BAD_REQUEST)
                return
            argv = [str(x) for x in argv]
            sess = self.create_session(str(cwd), argv, str(mode))
            host = (headers.get("host") or f"{loopback_host(self.bind)}:{self.port}").split("/")[0]
            url = f"http://{host}/?s={sess.id}"
            await self._send_json(writer, {"id": sess.id, "url": url})
            return
        if method == "POST" and path == "/api/session/clone":
            try:
                payload = json.loads(body.decode() or "{}")
            except json.JSONDecodeError:
                await self._send_status(writer, HTTPStatus.BAD_REQUEST)
                return
            src = self.sessions.get(str(payload.get("from") or ""))
            if src is None:
                await self._send_status(writer, HTTPStatus.NOT_FOUND)
                return
            sess = self.create_session(src.cwd, list(src.argv), src.mode)
            host = (headers.get("host") or f"{loopback_host(self.bind)}:{self.port}").split("/")[0]
            url = f"http://{host}/?s={sess.id}"
            await self._send_json(writer, {"ok": True, "id": sess.id, "url": url})
            return
        if method == "GET" and path == "/sound/online.wav":
            wav = clip_path()
            if wav.is_file():
                await self._send_file(writer, wav)
            else:
                await self._send_status(writer, HTTPStatus.NOT_FOUND)
            return
        if method != "GET":
            await self._send_status(writer, HTTPStatus.METHOD_NOT_ALLOWED)
            return
        await self._static(writer, path)

    def _authorized(self, headers: dict[str, str], query: dict[str, list[str]]) -> bool:
        auth = headers.get("authorization", "")
        if auth.lower().startswith("bearer ") and auth.split(" ", 1)[1] == self.token:
            return True
        got = (query.get("k") or [None])[0]
        return got == self.token

    async def _static(self, writer: asyncio.StreamWriter, path: str) -> None:
        rel = path.lstrip("/") or "index.html"
        if rel.endswith("/"):
            rel += "index.html"
        target = (WWW / rel).resolve()
        try:
            target.relative_to(WWW.resolve())
        except ValueError:
            await self._send_status(writer, HTTPStatus.FORBIDDEN)
            return
        if not target.is_file():
            await self._send_status(writer, HTTPStatus.NOT_FOUND)
            return
        await self._send_file(writer, target)

    async def _send_file(self, writer: asyncio.StreamWriter, path: Path) -> None:
        data = path.read_bytes()
        mime, _ = mimetypes.guess_type(str(path))
        extra = {
            ".js": "application/javascript",
            ".mjs": "application/javascript",
            ".css": "text/css",
            ".html": "text/html; charset=utf-8",
            ".svg": "image/svg+xml",
            ".wav": "audio/wav",
            ".ttf": "font/ttf",
            ".woff2": "font/woff2",
        }
        content_type = extra.get(path.suffix, mime or "application/octet-stream")
        await self._send(
            writer, HTTPStatus.OK, data, {"Content-Type": content_type}
        )

    async def _send_json(self, writer: asyncio.StreamWriter, obj: Any, status: HTTPStatus = HTTPStatus.OK) -> None:
        data = json.dumps(obj).encode()
        await self._send(
            writer,
            status,
            data,
            {"Content-Type": "application/json"},
        )

    async def _send_status(self, writer: asyncio.StreamWriter, status: HTTPStatus) -> None:
        body = f"{status.value} {status.phrase}\n".encode()
        await self._send(writer, status, body, {"Content-Type": "text/plain"})

    async def _send(
        self,
        writer: asyncio.StreamWriter,
        status: HTTPStatus,
        body: bytes,
        headers: dict[str, str],
    ) -> None:
        out = [
            f"HTTP/1.1 {status.value} {status.phrase}",
            f"Content-Length: {len(body)}",
            "Connection: close",
        ]
        for k, v in headers.items():
            out.append(f"{k}: {v}")
        writer.write(("\r\n".join(out) + "\r\n\r\n").encode("ascii") + body)
        await writer.drain()

    async def _websocket(
        self,
        reader: asyncio.StreamReader,
        writer: asyncio.StreamWriter,
        headers: dict[str, str],
        path: str,
    ) -> None:
        sid = path.rsplit("/", 1)[-1]
        sess = self.sessions.get(sid)
        key = headers.get("sec-websocket-key")
        if not sess or not key:
            await self._send_status(writer, HTTPStatus.NOT_FOUND)
            return
        accept = ws_accept_key(key)
        writer.write(
            (
                "HTTP/1.1 101 Switching Protocols\r\n"
                "Upgrade: websocket\r\n"
                "Connection: Upgrade\r\n"
                f"Sec-WebSocket-Accept: {accept}\r\n"
                "\r\n"
            ).encode("ascii")
        )
        await writer.drain()

        write_lock = asyncio.Lock()

        async def send(payload: bytes, opcode: int = OP_BIN) -> None:
            async with write_lock:
                try:
                    writer.write(ws_pack(payload, opcode))
                    await writer.drain()
                except (ConnectionError, RuntimeError):
                    pass

        cols, rows = 120, 36

        async def pump_pty() -> None:
            assert sess.fd is not None
            loop = asyncio.get_running_loop()
            q: asyncio.Queue[bytes | None] = asyncio.Queue()

            def _on_read() -> None:
                try:
                    chunk = os.read(sess.fd, 65536)
                except OSError:
                    chunk = b""
                if not chunk:
                    loop.remove_reader(sess.fd)
                    q.put_nowait(None)
                    return
                q.put_nowait(chunk)

            loop.add_reader(sess.fd, _on_read)
            try:
                while True:
                    chunk = await q.get()
                    if chunk is None:
                        break
                    await send(chunk, OP_BIN)
            finally:
                try:
                    loop.remove_reader(sess.fd)
                except Exception:
                    pass

        async def pump_ws() -> None:
            nonlocal cols, rows
            while True:
                opcode, payload = await ws_read_frame(reader)
                if opcode in (OP_CLOSE,):
                    await send(b"", OP_CLOSE)
                    break
                if opcode == OP_PING:
                    await send(payload, OP_PONG)
                    continue
                if opcode == OP_PONG:
                    continue
                if opcode in (OP_TEXT, OP_BIN) and payload.startswith(b"{") and sess.fd is not None:
                    try:
                        msg = json.loads(payload.decode())
                    except (json.JSONDecodeError, UnicodeDecodeError):
                        msg = None
                    if isinstance(msg, dict) and msg.get("type") == "resize":
                        cols = int(msg.get("cols") or cols)
                        rows = int(msg.get("rows") or rows)
                        try:
                            set_winsize(sess.fd, rows, cols)
                            if sess.pid:
                                os.kill(sess.pid, signal.SIGWINCH)
                        except OSError:
                            pass
                        continue
                if not sess.started:
                    if opcode in (OP_TEXT, OP_BIN) and payload.startswith(b"{"):
                        try:
                            msg = json.loads(payload.decode())
                        except (json.JSONDecodeError, UnicodeDecodeError):
                            msg = None
                        if isinstance(msg, dict) and msg.get("type") == "resize":
                            cols = int(msg.get("cols") or cols)
                            rows = int(msg.get("rows") or rows)
                            self._spawn(sess, cols, rows)
                            await send(
                                json.dumps(
                                    {
                                        "type": "meta",
                                        "cwd": sess.cwd,
                                        "mode": sess.mode,
                                    }
                                ).encode(),
                                OP_TEXT,
                            )
                            continue
                    self._spawn(sess, cols, rows)
                if sess.fd is not None and payload:
                    try:
                        os.write(sess.fd, payload)
                    except OSError:
                        break

        tasks = [
            asyncio.create_task(pump_ws()),
            asyncio.create_task(self._pty_after_start(sess, pump_pty)),
        ]
        try:
            done, pending = await asyncio.wait(
                tasks, return_when=asyncio.FIRST_COMPLETED
            )
            for task in pending:
                task.cancel()
            for task in pending:
                try:
                    await task
                except (asyncio.CancelledError, Exception):
                    pass
            for task in done:
                exc = task.exception() if not task.cancelled() else None
                if exc and not isinstance(
                    exc, (asyncio.IncompleteReadError, ConnectionError)
                ):
                    pass
        except (asyncio.IncompleteReadError, ConnectionError):
            pass
        finally:
            try:
                await send(
                    json.dumps({"type": "exit", "code": self._wait_code(sess)}).encode(),
                    OP_TEXT,
                )
            except Exception:
                pass
            self._reap(sess)

    async def _pty_after_start(self, sess: Session, pump_pty) -> None:
        try:
            await asyncio.wait_for(sess.ready.wait(), timeout=30)
        except asyncio.TimeoutError:
            return
        await pump_pty()

    def _spawn(self, sess: Session, cols: int, rows: int) -> None:
        if sess.started:
            return
        pid, fd = spawn_pty(
            sess.argv,
            sess.cwd,
            cols,
            rows,
            grok_palette=sess.mode == "AGENT",
            freebuff=sess.mode == "FREEBUFF",
        )
        sess.pid = pid
        sess.fd = fd
        sess.started = True
        sess.ready.set()

    def _wait_code(self, sess: Session) -> int | None:
        if sess.pid is None:
            return None
        try:
            _, status = os.waitpid(sess.pid, os.WNOHANG)
            if status == 0:
                return None
            return os.WEXITSTATUS(status) if os.WIFEXITED(status) else -1
        except ChildProcessError:
            return None

    def _reap(self, sess: Session) -> None:
        if sess.fd is not None:
            try:
                os.close(sess.fd)
            except OSError:
                pass
            sess.fd = None
        if sess.pid is not None:
            try:
                os.kill(sess.pid, signal.SIGTERM)
            except OSError:
                pass
            try:
                os.waitpid(sess.pid, os.WNOHANG)
            except ChildProcessError:
                pass
            sess.pid = None
        self.sessions.pop(sess.id, None)


def reset_agent_cache() -> None:
    global _freebuff_cached, _freebuff_cached_ok
    _freebuff_cached = None
    _freebuff_cached_ok = False


def agent_pref_path() -> Path:
    return _state_dir() / "agent.json"


def load_agent_provider() -> str:
    try:
        data = json.loads(agent_pref_path().read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return PROVIDER_GROK
    name = data.get("provider") if isinstance(data, dict) else None
    if name in PROVIDERS:
        return str(name)
    return PROVIDER_GROK


def save_agent_provider(name: str) -> None:
    if name not in PROVIDERS:
        return
    path = agent_pref_path()
    tmp = path.with_suffix(".tmp")
    tmp.write_text(json.dumps({"provider": name}, indent=2) + "\n", encoding="utf-8")
    if os.name != "nt":
        tmp.chmod(0o600)
    tmp.replace(path)


def _node_exe() -> str | None:
    return shutil.which("node") or shutil.which("node.exe")


def _npm_exe() -> str | None:
    return shutil.which("npm") or shutil.which("npm.cmd")


def _argv_for_path(path: Path) -> list[str] | None:
    if not path.is_file():
        return None
    suffix = path.suffix.lower()
    if suffix in {".js", ".mjs", ".cjs"}:
        node = _node_exe()
        if not node:
            return None
        return [node, str(path)]
    if os.name == "nt" and suffix in {".cmd", ".bat"}:
        return [os.environ.get("COMSPEC") or "cmd.exe", "/d", "/c", str(path)]
    return [str(path)]


def _package_bin_script(pkg_dir: Path) -> Path | None:
    meta_path = pkg_dir / "package.json"
    if not meta_path.is_file():
        return None
    try:
        meta = json.loads(meta_path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return None
    bin_field = meta.get("bin") if isinstance(meta, dict) else None
    rel: str | None = None
    if isinstance(bin_field, str):
        rel = bin_field
    elif isinstance(bin_field, dict):
        chosen = bin_field.get("freebuff")
        if isinstance(chosen, str):
            rel = chosen
        else:
            for value in bin_field.values():
                if isinstance(value, str):
                    rel = value
                    break
    if not rel:
        return None
    script = (pkg_dir / rel).resolve()
    return script if script.is_file() else None


def _launch_from_bin_dir(bin_dir: Path) -> list[str] | None:
    node = _node_exe()
    packages = [
        bin_dir / "node_modules" / "freebuff",
        bin_dir.parent / "lib" / "node_modules" / "freebuff",
        bin_dir.parent / "node_modules" / "freebuff",
    ]
    for pkg in packages:
        script = _package_bin_script(pkg)
        if script and node:
            return [node, str(script)]
    for name in ("freebuff", "freebuff.exe", "freebuff.cmd", "freebuff.bat"):
        argv = _argv_for_path(bin_dir / name)
        if argv:
            return argv
    return None


def _npm_cmd(args: list[str], timeout: float) -> Any:
    import subprocess

    npm = _npm_exe()
    if not npm:
        raise OSError("npm not found")
    if os.name == "nt":
        return subprocess.run(
            subprocess.list2cmdline([npm, *args]),
            capture_output=True,
            text=True,
            timeout=timeout,
            shell=True,
            creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
        )
    return subprocess.run(
        [npm, *args],
        capture_output=True,
        text=True,
        timeout=timeout,
    )


def _npm_global_bin() -> Path | None:
    import subprocess

    if not _npm_exe():
        return None
    try:
        proc = _npm_cmd(["prefix", "-g"], 30)
    except (OSError, subprocess.TimeoutExpired):
        return None
    lines = [ln.strip() for ln in (proc.stdout or "").splitlines() if ln.strip()]
    if proc.returncode != 0 or not lines:
        return None
    root = Path(lines[-1])
    if not root.is_dir():
        return None
    if os.name == "nt":
        return root
    bin_dir = root / "bin"
    return bin_dir if bin_dir.is_dir() else root


def _resolve_freebuff() -> list[str] | None:
    override = os.environ.get("ADJUTANT_FREEBUFF")
    if override:
        return _argv_for_path(Path(override))
    found = shutil.which("freebuff")
    if found:
        path = Path(found)
        if os.name == "nt" and path.suffix.lower() in {".cmd", ".bat"}:
            launched = _launch_from_bin_dir(path.parent)
            if launched:
                return launched
        argv = _argv_for_path(path)
        if argv:
            return argv
    bin_dir = _npm_global_bin()
    if bin_dir is None:
        return None
    return _launch_from_bin_dir(bin_dir)


def freebuff_argv() -> list[str] | None:
    global _freebuff_cached, _freebuff_cached_ok
    if _freebuff_cached_ok:
        return list(_freebuff_cached) if _freebuff_cached else None
    argv = _resolve_freebuff()
    _freebuff_cached = argv
    _freebuff_cached_ok = True
    return list(argv) if argv else None


def _proc_tail(proc: Any) -> str:
    text = f"{getattr(proc, 'stderr', '') or ''}\n{getattr(proc, 'stdout', '') or ''}"
    lines = [ln.strip() for ln in text.splitlines() if ln.strip()]
    return lines[-1][:300] if lines else ""


def install_freebuff() -> dict[str, Any]:
    """Install the freebuff CLI the first time Adjutant FB is selected.

    The original A.UI install does not add this agent. Later selections reuse
    the binary already on disk.
    """
    import subprocess

    if freebuff_argv():
        return {"ok": True, "installed": True, "already": True}
    if not _npm_exe():
        return {
            "ok": False,
            "installed": False,
            "already": False,
            "error": "Node.js npm is required to install freebuff",
        }
    print("adjutant: installing freebuff (npm install -g freebuff)", flush=True)
    try:
        proc = _npm_cmd(["install", "-g", "--no-fund", "--no-audit", "freebuff"], 600)
    except subprocess.TimeoutExpired:
        return {
            "ok": False,
            "installed": False,
            "already": False,
            "error": "npm install -g freebuff timed out",
        }
    except OSError as exc:
        return {"ok": False, "installed": False, "already": False, "error": str(exc)}
    reset_agent_cache()
    if proc.returncode != 0 or not freebuff_argv():
        detail = _proc_tail(proc) or f"npm exited {proc.returncode}"
        return {"ok": False, "installed": False, "already": False, "error": detail}
    return {"ok": True, "installed": True, "already": False}


def provider_command(provider: str) -> tuple[list[str], str] | None:
    if provider == PROVIDER_FREEBUFF:
        argv = freebuff_argv()
        if not argv:
            return None
        return list(argv), "FREEBUFF"
    if provider != PROVIDER_GROK:
        return None
    agent = agent_path()
    if not agent:
        return None
    return [agent], "AGENT"


def select_provider(provider: str, persist: bool = True) -> dict[str, Any]:
    if provider not in PROVIDERS:
        return {
            "ok": False,
            "provider": load_agent_provider(),
            "error": "unknown coding agent",
        }
    with _agent_lock:
        if provider == PROVIDER_FREEBUFF:
            installed = install_freebuff()
            if not installed.get("ok"):
                installed["provider"] = load_agent_provider()
                return installed
            if persist:
                save_agent_provider(PROVIDER_FREEBUFF)
            return {
                "ok": True,
                "provider": PROVIDER_FREEBUFF,
                "installed": True,
                "already": bool(installed.get("already")),
                "mode": "FREEBUFF",
            }
        if not agent_path():
            return {
                "ok": False,
                "provider": load_agent_provider(),
                "installed": False,
                "error": "Grok Build is not installed",
            }
        if persist:
            save_agent_provider(PROVIDER_GROK)
        return {
            "ok": True,
            "provider": PROVIDER_GROK,
            "installed": True,
            "already": True,
            "mode": "AGENT",
        }


def agent_status() -> dict[str, Any]:
    provider = load_agent_provider()
    freebuff_ready = freebuff_argv() is not None
    if provider == PROVIDER_FREEBUFF and not freebuff_ready:
        provider = PROVIDER_GROK
    return {
        "ok": True,
        "provider": provider,
        "freebuffInstalled": freebuff_ready,
        "grokInstalled": agent_path() is not None,
        "choices": [
            {"id": PROVIDER_GROK, "label": "Grok (adjutant)"},
            {"id": PROVIDER_FREEBUFF, "label": "Adjutant FB"},
        ],
    }


def prepare_switched_session(provider: str) -> dict[str, Any]:
    if provider not in PROVIDERS:
        return {
            "ok": False,
            "error": "unknown coding agent",
            "provider": load_agent_provider(),
        }
    cmd = provider_command(provider)
    if cmd is None:
        error = (
            "freebuff is not installed"
            if provider == PROVIDER_FREEBUFF
            else "Grok Build is not installed"
        )
        return {"ok": False, "error": error, "provider": load_agent_provider()}
    argv, mode = cmd
    return {"ok": True, "provider": provider, "argv": list(argv), "mode": mode}


def llamafile_base() -> str:
    return (os.environ.get("ADJUTANT_LLAMAFILE") or LLAMAFILE_DEFAULT).rstrip("/")


def llamafile_root() -> Path:
    env = os.environ.get("ADJUTANT_LLAMAFILE_ROOT")
    if env:
        return Path(env)
    return Path.home() / "llamafile-pentest"


def llamafile_wait_secs() -> float:
    raw = os.environ.get("ADJUTANT_LLAMAFILE_WAIT")
    if not raw:
        return float(LLAMAFILE_WAIT_DEFAULT)
    try:
        return max(3.0, float(raw))
    except ValueError:
        return float(LLAMAFILE_WAIT_DEFAULT)


def probe_llamafile() -> dict[str, Any]:
    import urllib.request

    base = llamafile_base()
    url = base + "/health"
    try:
        req = urllib.request.Request(url, method="GET")
        with urllib.request.urlopen(req, timeout=1.5) as resp:
            raw = resp.read().decode("utf-8", "replace")
            status = resp.status
        ok = status == 200
        try:
            payload = json.loads(raw) if raw else {}
        except json.JSONDecodeError:
            payload = {}
        if isinstance(payload, dict) and payload.get("status") and payload["status"] != "ok":
            ok = False
        return {"ok": ok, "url": base + "/", "status": payload.get("status") if isinstance(payload, dict) else None}
    except Exception:
        return {"ok": False, "url": base + "/", "status": "offline"}


def start_llamafile() -> dict[str, Any]:
    import subprocess

    probe = probe_llamafile()
    if probe.get("ok"):
        probe["started"] = False
        return probe

    with _llamafile_start_lock:
        probe = probe_llamafile()
        if probe.get("ok"):
            probe["started"] = False
            return probe

        root = llamafile_root()
        script = root / "run.sh"
        if not script.is_file():
            return {
                "ok": False,
                "url": llamafile_base() + "/",
                "status": "missing",
                "error": f"llamafile launcher not found: {script}",
                "started": False,
            }
        if not os.access(script, os.X_OK):
            return {
                "ok": False,
                "url": llamafile_base() + "/",
                "status": "missing",
                "error": f"llamafile launcher is not executable: {script}",
                "started": False,
            }

        parsed = urllib.parse.urlparse(llamafile_base())
        env = os.environ.copy()
        env["HOST"] = parsed.hostname or "127.0.0.1"
        env["PORT"] = str(parsed.port or 8080)

        log_path_lf = root / "logs" / "llamafile.log"
        log_path_lf.parent.mkdir(parents=True, exist_ok=True)
        log_f = log_path_lf.open("a")
        try:
            proc = subprocess.Popen(
                [str(script)],
                cwd=str(root),
                env=env,
                stdout=log_f,
                stderr=subprocess.STDOUT,
                stdin=subprocess.DEVNULL,
                start_new_session=True,
                close_fds=True,
            )
        except OSError as exc:
            log_f.close()
            return {
                "ok": False,
                "url": llamafile_base() + "/",
                "status": "error",
                "error": str(exc),
                "started": False,
            }
        finally:
            try:
                log_f.close()
            except OSError:
                pass

        deadline = time.time() + llamafile_wait_secs()
        while time.time() < deadline:
            if proc.poll() is not None:
                tail = ""
                try:
                    tail = log_path_lf.read_text(errors="replace")[-400:]
                except OSError:
                    pass
                return {
                    "ok": False,
                    "url": llamafile_base() + "/",
                    "status": "exited",
                    "error": (tail.strip() or f"llamafile exited {proc.returncode}"),
                    "started": False,
                    "pid": proc.pid,
                }
            probe = probe_llamafile()
            if probe.get("ok"):
                probe["started"] = True
                probe["pid"] = proc.pid
                return probe
            time.sleep(0.4)

        return {
            "ok": False,
            "url": llamafile_base() + "/",
            "status": "timeout",
            "error": "llamafile did not become ready in time",
            "started": False,
            "pid": proc.pid,
        }


_sudo_lock = threading.Lock()
SUDO_SWITCH_PATHS = (
    Path("/usr/local/lib/adjutant-ui/sudo-switch"),
    Path("/usr/lib/adjutant-ui/sudo-switch"),
)
NOPASSWD_ALL_RE = r"^[A-Za-z_][A-Za-z0-9_-]*\s+ALL\s*=\s*\(ALL(:ALL)?\)\s+NOPASSWD:\s*ALL\s*$"


def sudo_switch_src() -> Path | None:
    for p in (
        HERE / "packaging" / "sudo-switch.sh",
        HERE / "sudo-switch.sh",
        Path("/usr/share/adjutant-ui/sudo-switch.sh"),
        Path.home() / ".local" / "share" / "adjutant-ui" / "sudo-switch.sh",
    ):
        if p.is_file():
            return p
    return None


def sudo_askpass_src() -> Path | None:
    for p in (
        HERE / "packaging" / "sudo-askpass.sh",
        HERE / "sudo-askpass.sh",
        Path("/usr/share/adjutant-ui/sudo-askpass.sh"),
        Path.home() / ".local" / "share" / "adjutant-ui" / "sudo-askpass.sh",
    ):
        if p.is_file() and os.access(p, os.X_OK):
            return p
    return None


def sudo_switch_bin() -> Path | None:
    for p in SUDO_SWITCH_PATHS:
        if p.is_file() and os.access(p, os.X_OK):
            return p
    return None


def _sudo_n(cmd: list[str], timeout: float = 8) -> tuple[int, str, str]:
    import subprocess

    proc = subprocess.run(
        ["sudo", "-n", *cmd],
        capture_output=True,
        text=True,
        timeout=timeout,
    )
    return proc.returncode, proc.stdout, proc.stderr


def sudo_passwordless() -> bool:
    code, _, _ = _sudo_n(["true"])
    return code == 0


def ensure_sudo_helper() -> dict[str, Any]:
    import subprocess

    existing = sudo_switch_bin()
    if existing is not None:
        return {"ok": True, "path": str(existing), "installed": False}
    src = sudo_switch_src()
    if src is None:
        return {"ok": False, "error": "sudo-switch helper is not installed"}
    if not sudo_passwordless():
        return {
            "ok": False,
            "needs_password": True,
            "error": "sudo needs a password to install the toggle helper",
        }
    dest = SUDO_SWITCH_PATHS[0]
    mkdir = _sudo_n(["mkdir", "-p", str(dest.parent)])
    if mkdir[0] != 0:
        return {"ok": False, "error": (mkdir[2] or mkdir[1] or "mkdir failed").strip()}
    inst = _sudo_n(["install", "-m", "0755", "-o", "root", "-g", "root", str(src), str(dest)])
    if inst[0] != 0:
        return {"ok": False, "error": (inst[2] or inst[1] or "install helper failed").strip()}
    user = os.environ.get("USER") or os.environ.get("LOGNAME") or ""
    if not user:
        import pwd

        user = pwd.getpwuid(os.getuid()).pw_name
    frag = (
        "# Managed by Adjutant UI. Do not edit.\n"
        f"{user} ALL=(root) NOPASSWD: {dest} status, {dest} off\n"
        f"{user} ALL=(root) PASSWD: {dest} on\n"
    )
    tmp = _state_dir() / "zz-adjutant-switch.tmp"
    tmp.write_text(frag)
    tmp.chmod(0o600)
    check = subprocess.run(
        ["visudo", "-c", "-f", str(tmp)],
        capture_output=True,
        text=True,
    )
    if check.returncode != 0:
        tmp.unlink(missing_ok=True)
        return {"ok": False, "error": (check.stderr or check.stdout or "visudo failed").strip()}
    put = _sudo_n(
        ["install", "-m", "0440", "-o", "root", "-g", "root", str(tmp), "/etc/sudoers.d/zz-adjutant-switch"]
    )
    tmp.unlink(missing_ok=True)
    if put[0] != 0:
        return {"ok": False, "error": (put[2] or put[1] or "install sudoers failed").strip()}
    return {"ok": True, "path": str(dest), "installed": True}


def _parse_sudo_switch(proc: Any) -> dict[str, Any]:
    raw = (proc.stdout or "").strip() or (proc.stderr or "").strip()
    try:
        data = json.loads(raw.splitlines()[-1])
        if isinstance(data, dict):
            data.setdefault("ok", proc.returncode == 0)
            data.setdefault("enabled", sudo_passwordless())
            return data
    except json.JSONDecodeError:
        pass
    err = raw or f"sudo-switch exited {proc.returncode}"
    low = err.lower()
    if proc.returncode != 0 and (
        "password is required" in low
        or "no password was provided" in low
        or "sorry, try again" in low
        or "askpass" in low
    ):
        err = "password required to enable passwordless sudo"
    return {
        "ok": proc.returncode == 0,
        "enabled": sudo_passwordless(),
        "error": err,
        "needs_password": proc.returncode != 0,
    }


def _run_sudo_switch_identify(src: Path) -> dict[str, Any]:
    """Enable passwordless sudo only after the user types their password."""
    import subprocess

    askpass = sudo_askpass_src()
    if askpass is None:
        return {
            "ok": False,
            "enabled": sudo_passwordless(),
            "error": "password prompt helper is not installed",
            "needs_password": True,
        }
    helper_dest = str(sudo_switch_bin() or SUDO_SWITCH_PATHS[0])
    env = os.environ.copy()
    env["ADJUTANT_SUDO_SWITCH"] = helper_dest
    env["ADJUTANT_SUDO_SWITCH_SRC"] = str(src)
    env["SUDO_ASKPASS"] = str(askpass)
    env.setdefault("DISPLAY", os.environ.get("DISPLAY") or ":0")
    env["ADJUTANT_ASKPASS_TITLE"] = "ADJUTANT // IDENTIFY"
    env["ADJUTANT_ASKPASS_TEXT"] = "Enter your password to enable passwordless sudo."
    try:
        subprocess.run(["sudo", "-k"], capture_output=True, timeout=5)
        proc = subprocess.run(
            ["sudo", "-A", "bash", str(src), "on"],
            capture_output=True,
            text=True,
            timeout=120,
            env=env,
        )
    except subprocess.TimeoutExpired:
        return {
            "ok": False,
            "enabled": sudo_passwordless(),
            "error": "password prompt timed out",
            "needs_password": True,
        }
    return _parse_sudo_switch(proc)


def _run_sudo_switch(action: str) -> dict[str, Any]:
    import subprocess

    if action == "on":
        src = sudo_switch_src()
        if src is None:
            return {
                "ok": False,
                "enabled": sudo_passwordless(),
                "error": "sudo-switch helper is not installed",
                "needs_password": True,
            }
        return _run_sudo_switch_identify(src)

    helper = sudo_switch_bin()
    if helper is None:
        boot = ensure_sudo_helper()
        if not boot.get("ok"):
            return {
                "ok": False,
                "enabled": sudo_passwordless(),
                "error": boot.get("error") or "sudo helper missing",
                "needs_password": bool(boot.get("needs_password")),
            }
        helper = Path(str(boot["path"]))
    env = os.environ.copy()
    env["ADJUTANT_SUDO_SWITCH"] = str(helper)
    try:
        proc = subprocess.run(
            ["sudo", "-n", str(helper), action],
            capture_output=True,
            text=True,
            timeout=12,
            env=env,
        )
    except subprocess.TimeoutExpired:
        return {"ok": False, "enabled": sudo_passwordless(), "error": "sudo-switch timed out"}
    return _parse_sudo_switch(proc)


def probe_sudo() -> dict[str, Any]:
    enabled = sudo_passwordless()
    helper = sudo_switch_bin()
    out: dict[str, Any] = {
        "ok": True,
        "enabled": enabled,
        "helper": str(helper) if helper else None,
    }
    if helper is not None:
        got = _run_sudo_switch("status")
        out.update({k: v for k, v in got.items() if k in ("enabled", "managed", "user", "error")})
        out["ok"] = True
        out["enabled"] = bool(got.get("enabled", enabled))
    return out


def set_sudo(enabled: bool) -> dict[str, Any]:
    with _sudo_lock:
        got = _run_sudo_switch("on" if enabled else "off")
        got["enabled"] = sudo_passwordless() if got.get("ok") else got.get("enabled", sudo_passwordless())
        return got


def sudo_app_marker() -> Path:
    return _state_dir() / "sudo-app.json"


def sudo_app_launcher() -> Path | None:
    for p in (
        Path.home() / ".local" / "bin" / "adjutant-sudo",
        Path("/usr/local/bin/adjutant-sudo"),
        Path("/usr/bin/adjutant-sudo"),
    ):
        if p.is_file() and os.access(p, os.X_OK):
            return p
    found = shutil.which("adjutant-sudo")
    return Path(found) if found else None


def _read_sudo_app_marker() -> dict[str, Any]:
    p = sudo_app_marker()
    if not p.is_file():
        return {}
    try:
        data = json.loads(p.read_text())
        return data if isinstance(data, dict) else {}
    except json.JSONDecodeError:
        return {}


def _write_sudo_app_marker(**fields: Any) -> None:
    cur = _read_sudo_app_marker()
    cur.update(fields)
    sudo_app_marker().write_text(json.dumps(cur))


def sudo_app_status() -> dict[str, Any]:
    launcher = sudo_app_launcher()
    installed = launcher is not None
    mark = _read_sudo_app_marker()
    return {
        "ok": True,
        "installed": installed,
        "declined": bool(mark.get("declined")) and not installed,
        "launcher": str(launcher) if launcher else None,
    }


def _sudo_app_script(name: str) -> Path | None:
    for p in (
        HERE / "packaging" / name,
        HERE / name,
        Path.home() / ".local" / "share" / "adjutant-ui" / name,
        Path("/usr/local/share/adjutant-ui") / name,
        Path("/usr/share/adjutant-ui") / name,
    ):
        if p.is_file():
            return p
    return None


def sudo_app_action(action: str) -> dict[str, Any]:
    import subprocess

    if action == "decline":
        _write_sudo_app_marker(declined=True, installed=False)
        out = sudo_app_status()
        out["declined"] = True
        return out
    if action == "launch":
        launcher = sudo_app_launcher()
        if launcher is None:
            return {"ok": False, "error": "NOPASSWD app is not installed", "installed": False}
        subprocess_detach([str(launcher)])
        out = sudo_app_status()
        out["ok"] = True
        return out
    if action == "install":
        script = _sudo_app_script("install-sudo-app.sh")
        if script is None:
            return {"ok": False, "error": "install-sudo-app.sh not found"}
        env = os.environ.copy()
        env["ADJUTANT_UI_ROOT"] = str(HERE)
        proc = subprocess.run(
            ["bash", str(script)],
            capture_output=True,
            text=True,
            timeout=30,
            env=env,
        )
        if proc.returncode != 0:
            return {
                "ok": False,
                "error": (proc.stderr or proc.stdout or f"install exited {proc.returncode}").strip(),
            }
        _write_sudo_app_marker(installed=True, declined=False)
        launcher = sudo_app_launcher()
        if launcher is not None:
            subprocess_detach([str(launcher)])
        out = sudo_app_status()
        out["ok"] = True
        return out
    if action == "uninstall":
        script = _sudo_app_script("uninstall-sudo-app.sh")
        if script is None:
            return {"ok": False, "error": "uninstall-sudo-app.sh not found", **sudo_app_status()}
        proc = subprocess.run(
            ["bash", str(script)],
            capture_output=True,
            text=True,
            timeout=20,
        )
        _write_sudo_app_marker(installed=False, declined=False)
        out = sudo_app_status()
        out["ok"] = proc.returncode == 0
        if proc.returncode != 0:
            out["error"] = (proc.stderr or proc.stdout or "uninstall failed").strip()
        return out
    return {"ok": False, "error": "unknown action", **sudo_app_status()}


def post_session(state: dict[str, Any], cwd: str, argv: list[str], mode: str) -> dict[str, Any]:
    import urllib.request

    url = f"http://{loopback_host(state['bind'])}:{state['port']}/api/session"
    req = urllib.request.Request(
        url,
        data=json.dumps({"cwd": cwd, "argv": argv, "mode": mode}).encode(),
        headers={
            "Content-Type": "application/json",
            "Authorization": f"Bearer {state['token']}",
        },
        method="POST",
    )
    with urllib.request.urlopen(req, timeout=3) as resp:
        return json.loads(resp.read().decode())


def health_ok(state: dict[str, Any]) -> bool:
    import urllib.request

    url = f"http://{loopback_host(state['bind'])}:{state['port']}/health"
    try:
        with urllib.request.urlopen(url, timeout=1) as resp:
            return resp.status == 200
    except Exception:
        return False


def stop_server(*, quiet: bool = False) -> None:
    state = load_state()
    if not state:
        if not quiet:
            print("adjutant: console is not running")
        return
    pid = state["pid"]
    try:
        os.kill(pid, signal.SIGTERM)
    except OSError:
        clear_state()
        if not quiet:
            print("adjutant: stale process cleared")
        return
    for _ in range(30):
        try:
            os.kill(pid, 0)
        except OSError:
            break
        time.sleep(0.05)
    else:
        try:
            os.kill(pid, signal.SIGKILL)
        except OSError:
            pass
    clear_state()
    if not quiet:
        print("adjutant: console stopped")


def start_daemon(bind: str, port: int) -> dict[str, Any]:
    import subprocess

    log = log_path().open("a")
    proc = subprocess.Popen(
        [sys_executable(), str(Path(__file__).resolve()), "--serve", "--bind", bind, "--port", str(port)],
        stdout=log,
        stderr=log,
        stdin=subprocess.DEVNULL,
        start_new_session=True,
        close_fds=True,
    )
    for _ in range(50):
        time.sleep(0.05)
        state = load_state()
        if state and state.get("pid") == proc.pid and health_ok(state):
            return state
        if proc.poll() is not None:
            break
    raise SystemExit(
        f"adjutant: failed to start console (see {log_path()})"
    )


def sys_executable() -> str:
    import sys

    return sys.executable


def ensure_server(bind: str, port: int, require_elevated: bool = False) -> dict[str, Any]:
    if require_elevated and not is_elevated():
        raise SystemExit("adjutant: an elevated console requires root (try adjutant --elevated)")
    state = load_state()
    if state and health_ok(state):
        if should_replace_server(require_elevated, bool(state.get("elevated"))):
            stop_server(quiet=True)
        else:
            return state
    elif state:
        clear_state()
    return start_daemon(bind, port)


def serve_main(bind: str, port: int) -> None:
    token = secrets.token_urlsafe(18)
    server = ConsoleServer(bind, port, token)

    loop = asyncio.new_event_loop()
    asyncio.set_event_loop(loop)

    def _shutdown(*_args: object) -> None:
        for sess in list(server.sessions.values()):
            server._reap(sess)
        loop.stop()

    signal.signal(signal.SIGTERM, _shutdown)
    signal.signal(signal.SIGINT, _shutdown)

    loop.run_until_complete(server.start())
    print(f"adjutant: listening on http://{server.bind}:{server.port}", flush=True)
    try:
        loop.run_until_complete(server.serve_forever())
    except KeyboardInterrupt:
        pass
    finally:
        for sess in list(server.sessions.values()):
            server._reap(sess)
        clear_state()


def build_argv(shell: bool, agent_args: list[str]) -> tuple[list[str], str]:
    if shell:
        sh = os.environ.get("SHELL") or "/bin/bash"
        return [sh], "SHELL"
    if load_agent_provider() == PROVIDER_FREEBUFF:
        cmd = provider_command(PROVIDER_FREEBUFF)
        if cmd:
            argv, mode = cmd
            return [*argv, *agent_args], mode
    agent = agent_path()
    if not agent:
        raise SystemExit(
            "adjutant: Grok Build is not installed.\n"
            "Install grok first, then re-run adjutant.\n"
            "Expected ~/.grok/bin/agent or 'agent' on PATH."
        )
    return [agent, *agent_args], "AGENT"


def parse_args(argv: list[str] | None = None) -> argparse.Namespace:
    p = argparse.ArgumentParser(
        prog="adjutant",
        description="Launch Grok Build inside the Adjutant web console.",
    )
    p.add_argument("--tui", action="store_true", help="classic terminal, no web UI")
    p.add_argument("--web", action="store_true", help="force the web console")
    p.add_argument("--shell", action="store_true", help="open a shell instead of grok")
    p.add_argument(
        "--elevated",
        action="store_true",
        help="re-exec with sudo -E so adjutant and Grok run as root",
    )
    p.add_argument("--stop", action="store_true", help="stop the background console")
    p.add_argument("--status", action="store_true", help="print console status")
    p.add_argument("--version", action="store_true", help="print version and exit")
    p.add_argument("--no-browser", action="store_true", help="do not open a window")
    p.add_argument(
        "--imagine",
        action="store_true",
        help="open grok.com/imagine (official 4-up picker) instead of the console",
    )
    p.add_argument(
        "--grok-web",
        action="store_true",
        help="open grok.com chat instead of the console",
    )
    p.add_argument("--serve", action="store_true", help=argparse.SUPPRESS)
    p.add_argument("--bind", default=BIND_DEFAULT)
    p.add_argument("--port", type=int, default=PORT_DEFAULT)
    p.add_argument(
        "agent_args",
        nargs=argparse.REMAINDER,
        help="arguments forwarded to grok/agent",
    )
    return p.parse_args(argv)


def main() -> None:
    args = parse_args()
    rest = list(args.agent_args or [])
    if rest[:1] == ["--"]:
        rest = rest[1:]

    if args.serve:
        serve_main(args.bind, args.port)
        return
    if args.version:
        ver_path = HERE / "VERSION"
        ver = ver_path.read_text().strip() if ver_path.is_file() else "0.2.8"
        print(f"adjutant-ui {ver}")
        return
    if should_relaunch_elevated(args.elevated, is_elevated()):
        relaunch_elevated(sys.argv[1:])
        return
    if args.stop:
        stop_server()
        return
    if args.status:
        state = load_state()
        if state and health_ok(state):
            el = "elevated" if state.get("elevated") else "unelevated"
            print(
                f"online  pid={state['pid']}  {el}  http://{loopback_host(state['bind'])}:{state['port']}"
            )
        else:
            print("offline")
        return
    if args.imagine:
        url = "https://grok.com/imagine"
        open_browser(url)
        print("IMAGINE  " + url)
        return
    if args.grok_web:
        url = "https://grok.com"
        open_browser(url)
        print("GROK  " + url)
        return

    use_tui = args.tui or (not has_display() and not args.web)
    if use_tui:
        if args.shell:
            play_clip()
            sh = os.environ.get("SHELL") or "/bin/bash"
            os.execvp(sh, [sh])
        run_tui(rest)
        return

    argv, mode = build_argv(args.shell, rest)
    require_elevated = args.elevated or is_elevated()
    state = ensure_server(args.bind, args.port, require_elevated=require_elevated)
    cwd = os.getcwd()
    alpha = post_session(state, cwd, argv, mode)
    beta = post_session(state, cwd, argv, mode)
    omega = post_session(state, cwd, argv, mode)
    qs = f"?s={alpha['id']}&alpha={alpha['id']}&beta={beta['id']}&omega={omega['id']}"
    local = f"http://{loopback_host(state['bind'])}:{state['port']}/{qs}"
    if not args.no_browser:
        open_browser(local)
    el = "ELEVATED" if is_elevated() or state.get("elevated") else "UNELEVATED"
    print(f"ADJUTANT ONLINE  {el}")
    print(local)
    for ip in lan_hosts():
        print(f"http://{ip}:{state['port']}/{qs}")
    print("adjutant --stop   to shut down the console")
    print("adjutant --elevated   to run adjutant and Grok as root")


if __name__ == "__main__":
    main()
