"""In-process Path of Building engine.

Loads PoB's own LuaJIT (runtime/lua51.dll) through ctypes and boots
src/HeadlessWrapper.lua, so the real PoB calculation code runs without the GUI.
"""
from __future__ import annotations

import base64
import ctypes
import json
import os
import zlib
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
POB_DIR = Path(os.environ.get("POB_DIR", ROOT / "pob"))
HELPERS = Path(__file__).resolve().parent / "helpers.lua"

# Headless PoB's Inflate is a stub that returns "" (the real one lives in the GUI's SimpleGraphic).
# Timeless and abyss jewel data are zlib files, so without this every build with such a jewel fails
# to load, and PoB even saves the empty result as its .bin cache. This one uses runtime/zlib1.dll.
INFLATE = r"""
local ffi = require("ffi")
ffi.cdef[[
typedef struct {
	const unsigned char *next_in; unsigned int avail_in; unsigned long total_in;
	unsigned char *next_out; unsigned int avail_out; unsigned long total_out;
	const char *msg; void *state; void *zalloc; void *zfree; void *opaque;
	int data_type; unsigned long adler; unsigned long reserved;
} pobai_z_stream;
const char *zlibVersion(void);
int inflateInit2_(pobai_z_stream *strm, int windowBits, const char *version, int stream_size);
int inflate(pobai_z_stream *strm, int flush);
int inflateEnd(pobai_z_stream *strm);
]]
-- by its full path: a bare name is only found when some other program (Git, ...) put a zlib1.dll on PATH
local z = ffi.load(POBAI_RUNTIME .. "/zlib1.dll")
function Inflate(data)
	if not data or #data == 0 then return nil, "no data" end
	local s = ffi.new("pobai_z_stream")
	-- 15 + 32: zlib or gzip header, detected automatically (as the real Inflate does)
	if z.inflateInit2_(s, 15 + 32, z.zlibVersion(), ffi.sizeof(s)) ~= 0 then return nil, "inflateInit failed" end
	local input = ffi.new("unsigned char[?]", #data)
	ffi.copy(input, data, #data)
	s.next_in, s.avail_in = input, #data
	local size = 1048576
	local out = ffi.new("unsigned char[?]", size)
	local parts = {}
	while true do
		s.next_out, s.avail_out = out, size
		local r = z.inflate(s, 0)
		parts[#parts + 1] = ffi.string(out, size - s.avail_out)
		if r == 1 then break end  -- Z_STREAM_END
		if r ~= 0 then z.inflateEnd(s) return nil, "inflate error " .. r end
	end
	z.inflateEnd(s)
	return table.concat(parts)
end
"""


class LuaError(RuntimeError):
    pass


def code_to_xml(code: str) -> str:
    """PoB share code (URL-safe base64 of zlib-deflated XML) -> build XML."""
    raw = base64.urlsafe_b64decode(code.strip() + "=" * (-len(code.strip()) % 4))
    return zlib.decompress(raw).decode("utf-8")


def xml_to_code(xml: str) -> str:
    return base64.urlsafe_b64encode(zlib.compress(xml.encode("utf-8"), 9)).decode("ascii")


class PobEngine:
    def __init__(self, pob_dir: Path = POB_DIR):
        self.src = pob_dir / "src"
        self.runtime = pob_dir / "runtime"
        if not (self.src / "HeadlessWrapper.lua").exists():
            raise FileNotFoundError(f"PoB source not found at {pob_dir}")
        os.add_dll_directory(str(self.runtime))
        os.chdir(self.src)  # PoB loads everything relative to src/

        lua = ctypes.CDLL(str(self.runtime / "lua51.dll"))
        lua.luaL_newstate.restype = ctypes.c_void_p
        lua.luaL_openlibs.argtypes = [ctypes.c_void_p]
        lua.luaL_loadbuffer.argtypes = [ctypes.c_void_p, ctypes.c_char_p, ctypes.c_size_t, ctypes.c_char_p]
        lua.lua_pcall.argtypes = [ctypes.c_void_p, ctypes.c_int, ctypes.c_int, ctypes.c_int]
        lua.lua_tolstring.argtypes = [ctypes.c_void_p, ctypes.c_int, ctypes.POINTER(ctypes.c_size_t)]
        lua.lua_tolstring.restype = ctypes.c_void_p
        lua.lua_settop.argtypes = [ctypes.c_void_p, ctypes.c_int]
        lua.lua_pushlstring.argtypes = [ctypes.c_void_p, ctypes.c_char_p, ctypes.c_size_t]
        lua.lua_setfield.argtypes = [ctypes.c_void_p, ctypes.c_int, ctypes.c_char_p]
        self._lua = lua
        self._L = lua.luaL_newstate()
        lua.luaL_openlibs(self._L)

        rt = self.runtime.as_posix()
        self._set_global("POBAI_RUNTIME", rt)
        self.run(
            f'package.path = "{rt}/lua/?.lua;{rt}/lua/?/init.lua;./?.lua;" .. package.path\n'
            f'package.cpath = "{rt}/?.dll;" .. package.cpath\n'
            "arg = {}\n"
            # HeadlessWrapper waits on stdin if startup fails; raise instead.
            "io.read = function() error('PoB startup failed: ' .. tostring(__mainObject__ and __mainObject__.promptMsg)) end\n"
            'dofile("HeadlessWrapper.lua")\n'
        )
        self.run(INFLATE, name="inflate.lua")
        self.run(HELPERS.read_text(encoding="utf-8"), name="helpers.lua")

    # -- low level -----------------------------------------------------
    def run(self, chunk: str, name: str = "chunk") -> str | None:
        """Run a Lua chunk. Returns its first return value as a string (or None)."""
        L, lua = self._L, self._lua
        data = chunk.encode("utf-8")
        try:
            if lua.luaL_loadbuffer(L, data, len(data), b"=" + name.encode()) or lua.lua_pcall(L, 0, 1, 0):
                raise LuaError(self._pop_string() or "unknown Lua error")
            return self._pop_string()
        finally:
            lua.lua_settop(L, 0)

    def _pop_string(self) -> str | None:
        size = ctypes.c_size_t()
        ptr = self._lua.lua_tolstring(self._L, -1, ctypes.byref(size))
        if not ptr:
            return None
        return ctypes.string_at(ptr, size.value).decode("utf-8", "replace")

    def _set_global(self, name: str, value: str) -> None:
        data = value.encode("utf-8")
        self._lua.lua_pushlstring(self._L, data, len(data))
        self._lua.lua_setfield(self._L, -10002, name.encode())  # LUA_GLOBALSINDEX

    def call(self, func: str, *args) -> object:
        """Call a helper in the Lua `bridge` table with JSON args, get JSON back."""
        self._set_global("__bridge_args", json.dumps(list(args)))
        self.run(f"__bridge_argc = {len(args)}")
        out = self.run(f"return bridge.__dispatch({json.dumps(func)})", name=func)
        return json.loads(out) if out else None

    # -- high level ----------------------------------------------------
    live = False  # headless: nothing is shown on screen
    _loaded = False

    def load_xml(self, xml: str, name: str = "build", **_) -> None:
        self._set_global("__bridge_xml", xml)
        self._set_global("__bridge_name", name)  # not written into the Lua code: Lua cannot read "\uXXXX" (Korean names)
        self.run("loadBuildFromXML(__bridge_xml, __bridge_name) __bridge_xml, __bridge_name = nil, nil")
        self._loaded = True

    def new(self, **_) -> None:
        self.run("newBuild()")
        self._loaded = True

    def ready(self) -> bool:
        return self._loaded

    def load_code(self, code: str, name: str = "build", **kw) -> None:
        self.load_xml(code_to_xml(code), name, **kw)

    def load_file(self, path: str, **kw) -> None:
        text = Path(path).read_text(encoding="utf-8").strip()
        if text.lstrip().startswith("<"):
            self.load_xml(text, Path(path).stem, **kw)
        else:
            self.load_code(text, Path(path).stem, **kw)

    def export_xml(self) -> str:
        return self.run("return build:SaveDB('bridge')")

    def export_code(self) -> str:
        return xml_to_code(self.export_xml())


GUI_STATE = ROOT / ".pob_gui.json"


class GuiEngine(PobEngine):
    """Same interface as PobEngine, but talks to the Path of Building window that
    is open on screen (started through start_pob.py), so edits show up live."""

    live = True

    def __init__(self, port: int, token: str):  # no Lua state of our own
        self.port, self.token = port, token

    @classmethod
    def connect(cls) -> "GuiEngine | None":
        try:
            state = json.loads(GUI_STATE.read_text(encoding="utf-8"))
            eng = cls(state["port"], state["token"])
            eng._request("status")
            return eng
        except (OSError, ValueError, KeyError, LuaError):
            return None

    @staticmethod
    def _wake() -> None:
        """PoB stops running frames (and so stops answering) while its window is in
        the background. Telling the window it is active keeps it running there."""
        import ctypes
        from ctypes import wintypes
        user32 = ctypes.windll.user32
        found = []

        @ctypes.WINFUNCTYPE(wintypes.BOOL, wintypes.HWND, wintypes.LPARAM)
        def each(hwnd, _):
            if user32.IsWindowVisible(hwnd):
                buf = ctypes.create_unicode_buffer(300)
                user32.GetWindowTextW(hwnd, buf, 300)
                if buf.value.endswith("Path of Building"):
                    found.append(hwnd)
            return True

        user32.EnumWindows(each, 0)
        fg = user32.GetForegroundWindow()
        for hwnd in found:
            if user32.IsIconic(hwnd):
                # A minimised PoB does not run at all: bring it back without taking focus.
                user32.ShowWindow(hwnd, 4)  # SW_SHOWNOACTIVATE
            if hwnd != fg:
                user32.PostMessageW(hwnd, 0x0006, 1, 0)  # WM_ACTIVATE, WA_ACTIVE

    def _request(self, fn: str, *args) -> object:
        import socket
        self._wake()
        payload = json.dumps({"token": self.token, "fn": fn, "argc": len(args), "args": json.dumps(list(args))})
        try:
            with socket.create_connection(("127.0.0.1", self.port), timeout=3) as s:
                s.settimeout(120)
                s.sendall(payload.encode("utf-8") + b"\n")
                buf = b""
                while not buf.endswith(b"\n"):
                    chunk = s.recv(65536)
                    if not chunk:
                        break
                    buf += chunk
        except OSError as ex:
            raise LuaError(f"PoB window is not responding: {ex}") from None
        try:
            reply = json.loads(buf.decode("utf-8"))
        except ValueError:
            raise LuaError("PoB window is not responding: no answer") from None
        if not isinstance(reply, dict) or not reply.get("ok"):
            reply = reply if isinstance(reply, dict) else {}
            raise LuaError(reply.get("error") or "unknown error")
        return json.loads(reply["result"]) if reply.get("result") else None

    def call(self, func: str, *args) -> object:
        return self._request(func, *args)

    def run(self, chunk: str, name: str = "chunk"):
        r = self._request("run_lua", chunk)
        if isinstance(r, dict) and r.get("error"):
            raise LuaError(r["error"])
        return r.get("result") if isinstance(r, dict) else r

    def status(self) -> dict:
        return self._request("status")

    def ready(self) -> bool:
        return bool(self.status().get("ready"))

    def _wait_ready(self) -> None:
        import time
        time.sleep(0.3)
        for _ in range(150):
            if self.ready():
                return
            time.sleep(0.2)
        raise LuaError("PoB did not finish opening the build")

    def _deferred(self, r) -> None:
        if isinstance(r, dict) and r.get("error"):
            raise LuaError(r["error"])
        self._wait_ready()

    def load_xml(self, xml: str, name: str = "build", discard_unsaved: bool = False, **_) -> None:
        self._deferred(self._request("open_xml", xml, name, discard_unsaved))

    def new(self, discard_unsaved: bool = False, **_) -> None:
        self._deferred(self._request("open_new", discard_unsaved))

    def export_xml(self) -> str:
        return self.run("return build:SaveDB('bridge')")
