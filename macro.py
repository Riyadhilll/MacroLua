# macro.py: jalankan script Lua gaya Logitech G HUB di mouse apa pun
# Windows 64-bit, Python 3.11+  |  pip install lupa  |  python macro.py
import bisect, collections, contextlib, ctypes as C, hashlib, itertools, json, math, os, queue, re, struct, subprocess
import sys, threading, time, tkinter as tk, webbrowser, winsound, zlib
from ctypes import wintypes as W
from pathlib import Path
from tkinter import filedialog, messagebox, ttk
from urllib.parse import urlencode
from urllib.request import urlopen
from lupa.lua51 import LuaRuntime, LuaSyntaxError

VERSION = "1"  # nama versi yang dilihat pengguna, ganti di sini sebelum rilis
# Dua baris ini diisi otomatis oleh .github/workflows/release.yml. BUILD selalu naik, dan dipakai untuk mengecek update.
REPO = ""
BUILD = 0

SETTINGS = Path(os.environ.get("APPDATA", Path.home())) / "MacroLua" / "settings.json"
SCRIPTS = SETTINGS.parent / "scripts"  # isi "Script saya" di galeri
PROFILE = dict(path="", jitter=0, pull=0, clicks=0, both=False, free=False)  # isi satu profil
DEFAULTS = PROFILE | dict(profile="Utama", profiles={}, rules={}, hotkey="f8", sound=True, to_tray=False)
UNITS = dict(jitter="px", pull="px", clicks="klik/dtk")
TAG = 0x4C5541  # penanda input buatan macro, supaya tidak dikira klik asli

# Nomor tombol API (1 kiri, 2 tengah, 3 kanan, 4 X1, 5 X2): flag tekan, flag lepas, data
BTN = {1: (0x02, 0x04, 0), 2: (0x20, 0x40, 0), 3: (0x08, 0x10, 0), 4: (0x80, 0x100, 1), 5: (0x80, 0x100, 2)}
# Raw Input: bit tekan (bit lepas = bit << 1), nomor API, nomor OnEvent (G HUB: 2 kanan, 3 tengah)
RAW = [(0x01, 1, 1), (0x04, 3, 2), (0x10, 2, 3), (0x40, 4, 4), (0x100, 5, 5)]

VK = {c: ord(c.upper()) for c in "abcdefghijklmnopqrstuvwxyz0123456789"}
VK |= {f"f{i}": 0x6F + i for i in range(1, 25)} | {f"num{i}": 0x60 + i for i in range(10)}
VK |= dict(
    escape=0x1B, tab=0x09, enter=0x0D, spacebar=0x20, backspace=0x08, shift=0x10, ctrl=0x11, alt=0x12,
    lshift=0xA0, rshift=0xA1, lctrl=0xA2, rctrl=0xA3, lalt=0xA4, ralt=0xA5, lgui=0x5B, rgui=0x5C, appkey=0x5D,
    minus=0xBD, equal=0xBB, lbracket=0xDB, rbracket=0xDD, backslash=0xDC, semicolon=0xBA, quote=0xDE,
    tilde=0xC0, comma=0xBC, period=0xBE, slash=0xBF, insert=0x2D, delete=0x2E, home=0x24, end=0x23,
    pageup=0x21, pagedown=0x22, left=0x25, up=0x26, right=0x27, down=0x28, printscreen=0x2C, pause=0x13,
    capslock=0x14, numlock=0x90, scrolllock=0x91, numslash=0x6F, numplus=0x6B, numminus=0x6D, numperiod=0x6E)
KEY_NAME = {v: k for k, v in VK.items()}
EXTENDED = {VK[k] for k in ("rctrl ralt lgui rgui appkey insert delete home end pageup pagedown "
                            "left up right down printscreen numlock numslash").split()}

# PressKey(30): scancode G HUB, urut dari 1 menurut posisi di keyboard US ("-" = tidak didukung)
SCAN = dict(enumerate((
    "escape 1 2 3 4 5 6 7 8 9 0 minus equal backspace tab q w e r t y u i o p lbracket rbracket enter lctrl "
    "a s d f g h j k l semicolon quote tilde lshift backslash z x c v b n m comma period slash rshift - lalt "
    "spacebar capslock f1 f2 f3 f4 f5 f6 f7 f8 f9 f10 pause scrolllock num7 num8 num9 numminus num4 num5 num6 "
    "numplus num1 num2 num3 num0 numperiod - - - f11 f12").split(), 1))
SCAN |= {0x11D: "rctrl", 0x135: "numslash", 0x137: "printscreen", 0x138: "ralt", 0x145: "numlock", 0x147: "home",
         0x148: "up", 0x149: "pageup", 0x14B: "left", 0x14D: "right", 0x14F: "end", 0x150: "down", 0x151: "pagedown",
         0x152: "insert", 0x153: "delete", 0x15B: "lgui", 0x15C: "rgui", 0x15D: "appkey"}

WNDPROC = C.WINFUNCTYPE(C.c_ssize_t, W.HWND, W.UINT, W.WPARAM, W.LPARAM)
TRAY = 0x8001  # pesan dari ikon tray (WM_APP + 1)

u32 = C.WinDLL("user32", use_last_error=True)
k32, shell32, dwm = C.WinDLL("kernel32", use_last_error=True), C.WinDLL("shell32"), C.WinDLL("dwmapi")
u32.mouse_event.argtypes = [W.DWORD, C.c_long, C.c_long, C.c_long, C.c_size_t]
u32.keybd_event.argtypes = [C.c_ubyte, C.c_ubyte, W.DWORD, C.c_size_t]
u32.GetAsyncKeyState.restype = u32.GetKeyState.restype = C.c_short
u32.CreateWindowExW.restype = W.HWND
u32.CreateWindowExW.argtypes = [W.DWORD, W.LPCWSTR, W.LPCWSTR, W.DWORD] + [C.c_int] * 4 + [W.HWND] + [C.c_void_p] * 3
u32.GetRawInputData.argtypes = [W.LPARAM, W.UINT, C.c_void_p, C.POINTER(W.UINT), W.UINT]
u32.DefWindowProcW.argtypes = u32.SendMessageW.argtypes = [W.HWND, W.UINT, W.WPARAM, W.LPARAM]
u32.DefWindowProcW.restype = u32.SendMessageW.restype = C.c_ssize_t
u32.SetWindowLongPtrW.argtypes, u32.SetWindowLongPtrW.restype = [W.HWND, C.c_int, WNDPROC], C.c_void_p
u32.GetClassLongPtrW.argtypes, u32.GetClassLongPtrW.restype = [W.HWND, C.c_int], C.c_size_t
u32.SetClassLongPtrW.argtypes, u32.SetClassLongPtrW.restype = [W.HWND, C.c_int, C.c_void_p], C.c_size_t
u32.LoadImageW.argtypes = [W.HINSTANCE, W.LPCWSTR, W.UINT, C.c_int, C.c_int, W.UINT]
u32.LoadImageW.restype = C.c_void_p
u32.LoadIconW.argtypes, u32.LoadIconW.restype = [W.HINSTANCE, C.c_void_p], C.c_void_p
u32.ChangeWindowMessageFilterEx.argtypes = [W.HWND, W.UINT, W.DWORD, C.c_void_p]
u32.WindowFromPoint.argtypes = [W.POINT]
u32.WindowFromPoint.restype = u32.GetForegroundWindow.restype = W.HWND
u32.GetWindowThreadProcessId.argtypes = [W.HWND, C.POINTER(W.DWORD)]
k32.OpenProcess.argtypes, k32.OpenProcess.restype = [W.DWORD, W.BOOL, W.DWORD], W.HANDLE
k32.QueryFullProcessImageNameW.argtypes = [W.HANDLE, W.DWORD, W.LPWSTR, C.POINTER(W.DWORD)]
k32.CloseHandle.argtypes = [W.HANDLE]
k32.CreateMutexW.argtypes, k32.CreateMutexW.restype = [C.c_void_p, W.BOOL, W.LPCWSTR], W.HANDLE
shell32.Shell_NotifyIconW.argtypes = [W.DWORD, C.c_void_p]
dwm.DwmSetWindowAttribute.argtypes = [W.HWND, W.DWORD, C.c_void_p, W.DWORD]

SHOW = u32.RegisterWindowMessageW("MacroLua.Show")  # dikirim saat app dibuka lagi padahal sudah berjalan

mouse_down = set()  # tombol mouse yang ditekan jari, bukan oleh macro
keys_down = set()
locks = {VK[k]: u32.GetKeyState(VK[k]) & 1 for k in ("capslock", "numlock", "scrolllock")}

# Script dari internet hanya boleh memakai API macro: akses file, OS, dan Python ditutup.
PRELUDE = """
local check, log, fmt = ..., OutputLogMessage, string.format
local create, resume, sethook = coroutine.create, coroutine.resume, debug.sethook
local function guard() check() end  -- supaya loop tanpa Sleep tetap bisa di-stop
sethook(guard, "", 10000)
function coroutine.create(f)  -- di Lua 5.1 hook hanya berlaku untuk satu coroutine
  local co = create(f)
  sethook(co, guard, "", 10000)
  return co
end
local function result(ok, ...)
  if not ok then error((...), 0) end
  return ...
end
function coroutine.wrap(f)
  local co = coroutine.create(f)
  return function(...) return result(resume(co, ...)) end
end
function OutputLogMessage(f, ...) log(fmt(f, ...)) end
OutputDebugMessage = OutputLogMessage
os = {date = os.date, time = os.time, clock = os.clock}
GetDate = os.date
python, io, package, require, module, dofile, loadfile, load, loadstring, debug = nil
"""


# Isi awal tombol "Buat Script Baru"
TEMPLATE = """-- Tekan F6 untuk klik kiri satu kali. Ubah sesuai kebutuhan, lalu simpan.
function OnEvent(event, arg)
  if event == "KEY_PRESSED" and arg == "f6" then
    PressAndReleaseMouseButton(1)
  end
end
"""


def clean(saved, defaults):
    """Nilai yang hilang, rusak, atau salah tipe diganti nilai awal, supaya app selalu bisa dibuka."""
    if not isinstance(saved, dict):
        saved = {}
    values = {k: saved[k] if type(saved.get(k)) is type(v) else v for k, v in defaults.items()}
    for k in ("jitter", "pull", "clicks"):  # bisa bulat atau pecahan
        values[k] = saved[k] if type(saved.get(k)) in (int, float) and 0 <= saved[k] <= 20 else 0
    return values


def load_settings():
    try:
        saved = json.loads(SETTINGS.read_text("utf-8"))
    except (OSError, ValueError):
        saved = {}
    values = clean(saved, DEFAULTS)
    if values["hotkey"] not in VK:
        values["hotkey"] = DEFAULTS["hotkey"]
    if values["path"] and not Path(values["path"]).is_file():
        values["path"] = ""
    values["profile"] = values["profile"] or DEFAULTS["profile"]
    current = {k: values[k] for k in PROFILE}
    profiles = {name: clean(profile, PROFILE) for name, profile in values["profiles"].items() if name}
    profiles[values["profile"]] = current
    rules = {}
    for exe, name in values["rules"].items():
        if isinstance(name, str) and name.lower().endswith(".lua") and name not in profiles:
            profiles[Path(exe).stem] = current | {"path": name}  # di versi lama, aturannya langsung menunjuk file
            name = Path(exe).stem
        if isinstance(name, str) and name in profiles:
            rules[exe] = name
    return values | {"profiles": profiles, "rules": rules}


def cursor():
    """Posisi kursor dalam koordinat 0-65535, sama seperti MoveMouseTo."""
    p = W.POINT()
    u32.GetCursorPos(C.byref(p))
    return tuple(round(v * 65535 / (u32.GetSystemMetrics(i) - 1)) for i, v in enumerate((p.x, p.y)))


def over_app():
    p, pid = W.POINT(), W.DWORD()
    u32.GetCursorPos(C.byref(p))
    u32.GetWindowThreadProcessId(u32.WindowFromPoint(p), C.byref(pid))
    return pid.value == os.getpid()


def foreground():
    """Nama exe dari jendela yang sedang aktif, misalnya "notepad.exe". Kosong kalau tidak terbaca."""
    pid, name, size = W.DWORD(), C.create_unicode_buffer(1024), W.DWORD(1024)
    u32.GetWindowThreadProcessId(u32.GetForegroundWindow(), C.byref(pid))
    handle = k32.OpenProcess(0x1000, False, pid.value)  # hanya izin membaca nama
    if not handle:
        return ""
    k32.QueryFullProcessImageNameW(handle, 0, name, C.byref(size))
    k32.CloseHandle(handle)
    return Path(name.value).name.lower()


def deny(*_):
    raise AttributeError("akses ditolak")


def vk(key):
    name = SCAN.get(key) if isinstance(key, (int, float)) else str(key).lower()
    if name not in VK:
        raise ValueError(f"tombol keyboard tidak dikenal: {key}")
    return VK[name]


def sandbox(api, check):
    """Lua yang hanya mengenal fungsi di api dan pustaka standar yang aman."""
    lua = LuaRuntime(unpack_returned_tuples=True, register_eval=False, register_builtins=False, attribute_filter=deny)
    for name, fn in api.items():
        lua.globals()[name] = fn
    lua.execute(PRELUDE, check)
    return lua


class Macro(threading.Thread):
    def __init__(self, path, log):
        super().__init__(daemon=True)
        self.path, self.log, self.t0 = path, log, time.perf_counter()
        self.stop, self.events, self.held, self.primary = threading.Event(), queue.SimpleQueue(), set(), False
        self.grace, self.failed = 0, False  # grace: batas waktu PROFILE_DEACTIVATED setelah Stop

    def check(self):
        if self.stop.is_set() and time.perf_counter() > self.grace:
            raise InterruptedError("dihentikan")

    def sleep(self, ms):
        end = time.perf_counter() + ms / 1000
        self.check()
        while (left := end - time.perf_counter()) > 0:
            time.sleep(min(left, 0.05))
            self.check()

    def send(self, kind, code, down):
        if kind == "btn":
            press, release, data = BTN[code]
            u32.mouse_event(press if down else release, 0, 0, data, TAG)
        else:
            u32.keybd_event(code, u32.MapVirtualKeyW(code, 0) & 0xFF, (code in EXTENDED) | (0 if down else 2), TAG)
        (self.held.add if down else self.held.discard)((kind, code))

    def button(self, n, *states):
        self.check()
        if n not in BTN:
            raise ValueError(f"nomor tombol mouse harus 1-5, bukan {n}")
        for down in states:
            self.send("btn", n, down)

    def keys(self, names, *states):
        self.check()
        codes = [vk(n) for n in names]
        for down in states:
            for code in codes:
                self.send("key", code, down)

    def move(self, flags, x, y):
        self.check()
        u32.mouse_event(flags, round(x), round(y), 0, 0)

    def api(self):
        return dict(
            Sleep=self.sleep,
            PressMouseButton=lambda n: self.button(n, True),
            ReleaseMouseButton=lambda n: self.button(n, False),
            PressAndReleaseMouseButton=lambda n: self.button(n, True, False),
            IsMouseButtonPressed=lambda n: n in mouse_down,
            MoveMouseRelative=lambda x, y: self.move(0x0001, x, y),
            MoveMouseTo=lambda x, y: self.move(0x8001, x, y),  # koordinat 0-65535
            MoveMouseWheel=lambda n: (self.check(), u32.mouse_event(0x0800, 0, 0, round(n * 120), 0))[0],
            GetMousePosition=cursor,
            PressKey=lambda *k: self.keys(k, True),
            ReleaseKey=lambda *k: self.keys(k, False),
            PressAndReleaseKey=lambda *k: self.keys(k, True, False),
            IsModifierPressed=lambda k: u32.GetAsyncKeyState(vk(k)) < 0,
            IsKeyLockOn=lambda k: bool(locks[vk(k)]),
            EnablePrimaryMouseButtonEvents=lambda on: setattr(self, "primary", bool(on)),
            GetRunningTime=lambda: int((time.perf_counter() - self.t0) * 1000),
            OutputLogMessage=self.log,
            ClearLog=lambda: self.log(None),
        )

    def deactivate(self, on_event):
        self.grace = time.perf_counter() + 0.5  # harus di bawah join(1) di App.close
        try:
            on_event("PROFILE_DEACTIVATED", 0, "")
        except InterruptedError:
            self.log("PROFILE_DEACTIVATED dihentikan karena lebih dari 0,5 detik.")
        except Exception as e:
            self.log(f"Error: {e}")

    def run(self):
        on_event = None
        try:
            name = Path(self.path).name if self.path else "tanpa script"
            source = (Path(self.path).read_text("utf-8-sig", errors="replace") if self.path
                      else "function OnEvent() end")  # tetap berjalan supaya jitter dan tarikan aktif
            found = problem(source)
            if found and found[2]:
                raise ValueError(f"{name} baris {found[0]}: {found[1]}")
            if found:
                self.log(f"Peringatan: {name} baris {found[0]}: {found[1]}")
            lua = sandbox(self.api(), self.check)
            self.log(f"Jalan: {name}")
            lua.execute(source, name="=" + name)
            on_event = lua.globals().OnEvent
            if on_event:
                on_event("PROFILE_ACTIVATED", 0, "")
                while True:
                    self.check()
                    try:
                        event = self.events.get(timeout=0.05)
                    except queue.Empty:
                        continue
                    on_event(*event)
        except Exception as e:
            if not self.stop.is_set():
                self.failed = True
                self.log(f"Error: {e}")
            elif on_event:
                self.deactivate(on_event)
        finally:
            for kind, code in list(self.held):  # jangan sampai ada tombol yang nyangkut
                self.send(kind, code, False)
            self.log("Berhenti.")


# Bagian-bagian kode Lua, untuk warna dan pengecekan
LUA = re.compile(r"""(?P<comment>--\[(=*)\[.*?(?:\]\2\]|\Z)|--[^\n]*)
    |(?P<string>\[(=*)\[.*?(?:\]\4\]|\Z)|"(?:\\.|[^"\\\n])*"?|'(?:\\.|[^'\\\n])*'?)
    |(?P<number>\b0[xX][0-9a-fA-F]+|\b\d+\.?\d*(?:[eE][+-]?\d+)?)
    |(?P<word>[A-Za-z_]\w*)""", re.S | re.X)
KEYWORDS = set("and break do else elseif end false for function if in local nil not or repeat return then true until "
               "while".split())
API = set(Macro("", None).api())
KNOWN = API | {str(name) for name in sandbox({"OutputLogMessage": None}, None).globals()}
CALL = re.compile(r"\s*\(")
LUA_ERRORS = (  # pesan Lua yang paling sering muncul, dalam bahasa Indonesia
    (r"'(.+?)' expected \(to close '(.+?)' at line (\d+)\) near .*", r"kurang '\1' untuk menutup '\2' di baris \3"),
    (r"'<eof>' expected near '(.+)'", r"'\1' ini berlebih"),
    (r"'(.+?)' expected near '<eof>'", r"kurang '\1' di akhir script"),
    (r"'(.+?)' expected near (.+)", r"kurang '\1' sebelum \2"),
    (r"unexpected symbol near '<eof>'", r"script terpotong di bagian akhir"),
    (r"unexpected symbol near (.+)", r"\1 tidak pada tempatnya"),
    (r"unfinished string near (.+)", r"tanda kutip belum ditutup di \1"),
)


def problem(source):
    """Cek script tanpa menjalankannya: (baris, pesan, fatal), atau None kalau tidak ada masalah."""
    if source.startswith("\x1b"):
        return 1, "file ini bytecode, bukan teks Lua", True
    try:
        LuaRuntime().compile(source, name="=")
    except LuaSyntaxError as e:
        _, line, text = str(e).split(":", 2)
        text = text.strip()
        for pattern, meaning in LUA_ERRORS:
            if re.fullmatch(pattern, text, re.S):
                text = re.sub(pattern, meaning, text, flags=re.S)
                break
        return int(line), text, True
    # Fungsi yang dipanggil tapi tidak pernah dibuat, biasanya karena salah ketik
    calls, previous = {}, ""
    for token in LUA.finditer(source):
        word, start = token["word"], token.start()
        if word and word not in KEYWORDS and word not in KNOWN and source[start - 1:start] not in (".", ":"):
            if CALL.match(source, token.end()) and previous != "function":
                calls.setdefault(word, start)
            else:
                calls[word] = None  # dibuat atau dipakai di dalam script
        previous = word or ""
    found = min(((start, word) for word, start in calls.items() if start is not None), default=None)
    if found:
        return source.count("\n", 0, found[0]) + 1, f"fungsi {found[1]} tidak dikenal atau belum didukung", False


class RawDevice(C.Structure):
    _fields_ = [("page", W.USHORT), ("usage", W.USHORT), ("flags", W.DWORD), ("hwnd", W.HWND)]


class NotifyIcon(C.Structure):  # NOTIFYICONDATAW
    _fields_ = [("cbSize", W.DWORD), ("hWnd", W.HWND), ("uID", W.UINT), ("uFlags", W.UINT),
                ("uCallbackMessage", W.UINT), ("hIcon", C.c_void_p), ("szTip", W.WCHAR * 128), ("dwState", W.DWORD),
                ("dwStateMask", W.DWORD), ("szInfo", W.WCHAR * 256), ("uVersion", W.UINT),
                ("szInfoTitle", W.WCHAR * 64), ("dwInfoFlags", W.DWORD), ("guidItem", W.BYTE * 16),
                ("hBalloonIcon", C.c_void_p)]


def listen(app):
    """Baca input fisik lewat Raw Input: tidak menahan kursor, dan klik dari macro bisa dibedakan."""
    hwnd = u32.CreateWindowExW(0, "STATIC", None, 0, 0, 0, 0, 0, None, None, None, None)
    taskbar_created = u32.RegisterWindowMessageW("TaskbarCreated")

    @WNDPROC
    def proc(hwnd, message, wparam, lparam):
        if message == TRAY and lparam & 0xFFFF in (0x202, 0x205):  # klik kiri atau kanan di ikon tray
            app.reveal = True
        elif message == SHOW:
            app.reveal = True
        elif message == taskbar_created and app.hidden:  # Explorer dimulai ulang: semua ikon tray hilang
            app.tray(True)
        return u32.DefWindowProcW(hwnd, message, wparam, lparam)
    u32.SetWindowLongPtrW(hwnd, -4, proc)
    for message in (TRAY, SHOW, taskbar_created):  # tanpa ini, pesannya diblokir saat app jalan sebagai administrator
        u32.ChangeWindowMessageFilterEx(hwnd, message, 1, None)
    app.sink = hwnd
    devices = (RawDevice * 2)(RawDevice(1, 2, 0x100, hwnd), RawDevice(1, 6, 0x100, hwnd))
    if not u32.RegisterRawInputDevices(devices, 2, C.sizeof(RawDevice)):
        return app.lines.append(f"Error: gagal membaca mouse ({C.WinError(C.get_last_error())})")
    msg, buf = W.MSG(), (C.c_uint64 * 8)()
    while u32.GetMessageW(C.byref(msg), None, 0, 0) > 0:
        size = W.UINT(C.sizeof(buf))
        if msg.message == 0xFF and 0 < u32.GetRawInputData(msg.lParam, 0x10000003, buf, C.byref(size), 24) <= 64:
            kind, _, device = struct.unpack_from("IIQ", buf)
            if kind == 0:
                flags, extra = struct.unpack_from("H14xI", buf, 28)
                if flags and device and extra != TAG:  # device 0 = klik dari software lain
                    on_mouse(app, flags)
            else:
                _, flags, _, code, _, extra = struct.unpack_from("4H2I", buf, 24)
                on_key(app, code, not flags & 1, device and extra != TAG)
        if msg.message == 0xFF:  # langsung ke Windows: proc() terlalu mahal untuk setiap gerakan mouse
            u32.DefWindowProcW(msg.hWnd, msg.message, msg.wParam, msg.lParam)
        else:
            u32.DispatchMessageW(C.byref(msg))


def on_mouse(app, flags):
    for bit, number, event_number in RAW:
        for down in (True, False):
            if flags & (bit if down else bit << 1):
                (mouse_down.add if down else mouse_down.discard)(number)
                if app.macro and app.macro.is_alive() and (event_number != 1 or app.macro.primary):
                    name = "MOUSE_BUTTON_PRESSED" if down else "MOUSE_BUTTON_RELEASED"
                    app.macro.events.put((name, event_number, "mouse"))


def on_key(app, code, down, human):
    if down and code in keys_down:
        return  # auto-repeat
    (keys_down.add if down else keys_down.discard)(code)
    if down and code in locks:
        locks[code] ^= 1
    if not human or code not in KEY_NAME:
        return
    name = KEY_NAME[code]
    if app.capturing:
        if down:
            if name not in ("escape", "enter", "spacebar"):  # ketiganya dipakai untuk mengoperasikan jendela
                app.hotkey = name
            app.capturing = False
    elif name == app.hotkey:
        if down:
            app.toggle()
    elif app.macro and app.macro.is_alive():
        app.macro.events.put(("KEY_PRESSED" if down else "KEY_RELEASED", name, "kb"))


def triggered(app):
    return 1 in mouse_down and (3 in mouse_down or not app.both)


def shake(app):
    """Jitter dan tarikan ke bawah, selama macro berjalan dan tombol pemicunya ditahan. Satu putaran = 20 ms."""
    side = 1  # berganti tiap getaran, jadi bentuknya X: horizontal dan vertikal sekaligus
    swing = drop = 0  # mouse hanya bisa bergerak utuh per piksel, jadi pecahannya ditabung ke putaran berikutnya
    while True:
        time.sleep(0.01)
        if (app.jitter or app.pull) and triggered(app) and app.running():
            swing, drop = swing + app.jitter, drop + app.pull
            size, down = round(swing), round(drop)
            swing, drop = swing - size, drop - down
            u32.mouse_event(0x0001, side * size, down // 2 - size, 0, 0)
            time.sleep(0.01)
            u32.mouse_event(0x0001, -side * size, down - down // 2 + size, 0, 0)
            if size:
                side = -side


def click(app):
    """Klik kiri otomatis sebanyak app.clicks per detik, selama macro berjalan."""
    due = 0
    while True:
        now, rate = time.perf_counter(), app.clicks  # rate dibaca sekali, karena slidernya bisa digeser kapan saja
        # tidak mengklik jendela app ini sendiri, supaya tombol Stop tidak tertekan macro
        if not (rate and app.running() and (app.free or triggered(app)) and not over_app()):
            due = 0  # klik pertama berikutnya langsung, tanpa menunggu jeda yang lama
            time.sleep(0.01)
        elif now < due:
            due = min(due, now + 1 / rate)  # slider bisa dinaikkan di tengah jeda yang panjang
            time.sleep(min(due - now, 0.01))
        else:
            due = max(due, now - 0.02) + 1 / rate  # keterlambatan kecil dikejar, supaya jumlahnya tepat
            u32.mouse_event(0x02, 0, 0, 0, TAG)
            time.sleep(min(0.4 / rate, 0.03))
            u32.mouse_event(0x04, 0, 0, 0, TAG)


def latest():
    """Nomor build, nama versi, dan data rilis terbaru."""
    with urlopen(f"https://api.github.com/repos/{REPO}/releases/latest", timeout=15) as reply:
        release = json.load(reply)
    return int(release["tag_name"][1:]), release["name"].split()[-1], release


def watch(app):
    """Cek versi baru saat dibuka, lalu tiap jam. Kalau gagal (misalnya offline), coba lagi di cek berikutnya."""
    while REPO:
        with contextlib.suppress(Exception):
            app.newest = latest()[:2]
        time.sleep(3600)


def update(app):
    """Unduh rilis terbaru lalu tukar exe ini. Exe yang sedang jalan tidak bisa ditimpa, tapi bisa diganti nama."""
    log, exe = app.lines.append, Path(sys.executable)
    try:
        if not REPO or not getattr(sys, "frozen", False):  # tanpa cek ini, python.exe yang akan tertukar
            return log("Tombol Update aktif di MacroLua.exe yang diunduh dari halaman Releases GitHub.")
        build, name, release = latest()
        if build <= BUILD:
            return log(f"Sudah versi terbaru (v{VERSION}).")
        asset = next(a for a in release["assets"] if a["name"] == "MacroLua.exe")
        log(f"Mengunduh {name}, app akan terbuka ulang sendiri.")
        with urlopen(asset["browser_download_url"], timeout=60) as reply:
            data = reply.read()
        if asset["digest"] != "sha256:" + hashlib.sha256(data).hexdigest():
            raise ValueError("unduhan tidak utuh, coba lagi")
        new, old = exe.with_suffix(".new"), exe.with_suffix(".old")
        new.write_bytes(data)
        exe.replace(old)
        try:
            new.replace(exe)
        except OSError:
            old.replace(exe)
            raise
        app.restart = True
    except Exception as e:
        log(f"Error: update gagal ({e})")
    finally:
        app.updating = False


# Tema: "lua" berarti bulan. Langit di atas menunjukkan status, tanah di bawahnya berisi alat.
#   Diam     : sabit rendah di cakrawala.
#   Berjalan : purnama naik, langit terang, dan bintang memudar, seperti malam purnama yang asli.
# Bulan kecil yang sama menjadi pegangan slider dan sakelar: makin penuh berarti makin aktif.
# Gelap karena app ini dipakai di samping game. MOON hanya untuk yang aktif atau yang perlu ditekan.
SKY, MOONLIT = "#1C2440", "#33416E"
GROUND, DEEP = "#141824", "#0E111A"  # tempat alat, latar log
RAISED, LINE, SHADE = "#2A3146", "#6D79A3", "#414C72"  # tombol biasa, garis slider, sisi gelap bulan
TEXT, MUTED, MOON, ERROR = "#ECE8DD", "#B4BACB", "#F3D488", "#FF9A8A"
CRATER = "#5A3C28"  # bayangan kawah bulan
CODE = dict(comment="#8791B5", string="#A5D6A7", number="#F2A97E", keyword=MOON, api="#8FC1FF")  # warna kode Lua
WRONG = "#47222B"  # latar baris yang bermasalah
CRATERS = ((-0.3, -0.35, 0.2), (0.35, 0.05, 0.27), (-0.2, 0.45, 0.14), (0.15, -0.65, 0.1), (-0.68, 0.08, 0.11),
           (0.42, 0.6, 0.1))  # x, y, radius (radius bulan = 1)
STARS = ((0.57, 11, 0.6), (0.61, 38, 0.9), (0.67, 21, 0.5), (0.72, 9, 0.9), (0.79, 30, 0.6), (0.86, 14, 0.9),
         (0.92, 36, 0.5), (0.97, 13, 0.8), (0.63, 73, 0.6), (0.67, 106, 0.8), (0.57, 121, 0.5), (0.97, 66, 0.7))
# x (0-1 dari lebar, hanya di kanan supaya tidak menabrak tulisan), y dan radius dalam poin
STEPS = 12  # langkah gerak bulan dari sabit ke purnama, 25 ms per langkah


def mix(a, b, t):
    return tuple(round(x + (y - x) * t) for x, y in zip(a, b))


def rgb(color):
    return tuple(bytes.fromhex(color[1:]))


def cover(distance):  # jarak piksel ke tepi bentuk -> 0..1, supaya tepinya halus
    return min(max(0.5 - distance, 0), 1)


def image(w, h, paint):
    """PhotoImage dari paint(x, y) -> (r, g, b, a). Bentuk yang digambar Canvas Tk tepinya bergerigi."""
    rows = b"".join(b"\0" + b"".join(bytes(paint(x + 0.5, y + 0.5)) for x in range(w)) for y in range(h))

    def chunk(tag, data):
        return struct.pack(">I", len(data)) + tag + data + struct.pack(">I", zlib.crc32(tag + data))
    return tk.PhotoImage(data=b"\x89PNG\r\n\x1a\n" + chunk(b"IHDR", struct.pack(">2I5B", w, h, 8, 6, 0, 0, 0))
                         + chunk(b"IDAT", zlib.compress(rows)) + chunk(b"IEND", b""))


def moon(size, t, halo=0):
    """t = 0 sabit, t = 1 purnama. halo = lebar cahaya di luar piringan (radius bulan = 1)."""
    mid, r = size / 2, size / 2 / (1 + halo)
    dark, light = rgb(SHADE), mix(rgb(MUTED), rgb(MOON), t)
    crater_color = mix(light, rgb(CRATER), 0.18)
    craters = CRATERS if r > 20 else ()  # di ukuran kecil kawah hanya terlihat seperti noda

    def paint(x, y):
        x, y = (x - mid) / r, (y - mid) / r
        distance = math.hypot(x, y)
        alpha = cover((distance - 1) * r + 0.5)
        if not alpha:
            glow = max(1 - (distance - 1) / halo, 0) if halo else 0
            return *light, round(60 * t * glow * glow)
        lit = cover((1 - math.hypot(x + 0.4 + 1.65 * t, y)) * r)
        crater = max((cover((math.hypot(x - a, y - b) - k) * r) for a, b, k in craters), default=0)
        return *mix(dark, mix(light, crater_color, crater), lit), round(255 * alpha)
    return image(size, size, paint)


def slab(w, h, unit, fill, radius, focused):
    """Persegi bersudut halus dengan garis fokus. unit = 1 piksel di layar 100%."""
    ring = rgb(TEXT)

    def edge(x, y, inset, radius):  # jarak ke tepi persegi bersudut bulat
        dx, dy = abs(x - w / 2) - w / 2 + inset + radius, abs(y - h / 2) - h / 2 + inset + radius
        return math.hypot(max(dx, 0), max(dy, 0)) + min(max(dx, dy), 0) - radius

    def paint(x, y):
        body = cover(edge(x, y, 3 * unit, radius * unit))
        if body or not focused:
            return *fill, round(255 * body)
        return *ring, round(255 * cover(abs(edge(x, y, unit, (radius + 2) * unit)) - unit * 0.75))
    return image(w, h, paint)


class Control(tk.Canvas):
    """Dasar tombol, slider, dan sakelar: bisa difokuskan, dan digambar ulang saat disorot, ditekan, atau berubah."""

    def __init__(self, parent, width, height):
        super().__init__(parent, width=width, height=height, bg=GROUND, highlightthickness=0, cursor="hand2",
                         takefocus=1)
        self.hover = self.pressed = self.focused = False
        self.size, self.unit = (self.winfo_reqwidth(), self.winfo_reqheight()), self.winfo_fpixels("0.75p")
        self.faces = {}
        for event, state in (("<Enter>", {"hover": True}), ("<Leave>", {"hover": False}),
                             ("<FocusIn>", {"focused": True}), ("<FocusOut>", {"focused": False})):
            self.bind(event, lambda _, state=state: self.draw(**state))

    def face(self, key, paint):
        if key not in self.faces:
            self.faces[key] = paint()
        return self.faces[key]


class Button(Control):
    def __init__(self, parent, width, command, height="27p", radius=6, font=("Segoe UI", 10)):
        super().__init__(parent, width, height)
        self.command, self.color, self.radius = command, RAISED, radius
        self.back = self.create_image(0, 0, anchor="nw")
        self.label = self.create_text(self.size[0] / 2, self.size[1] / 2, font=font)
        self.bind("<ButtonPress-1>", lambda _: self.draw(pressed=True))
        self.bind("<ButtonRelease-1>", self.release)
        self.bind("<space>", lambda _: self.command())
        self.bind("<Return>", lambda _: self.command())

    def release(self, event):
        self.draw(pressed=False)
        if 0 <= event.x < self.size[0] and 0 <= event.y < self.size[1]:
            self.command()

    def show(self, text, color=RAISED):
        self.itemconfigure(self.label, text=text, fill=DEEP if color in (MOON, TEXT) else TEXT)
        self.draw(color=color)

    def draw(self, **state):
        self.__dict__.update(state)
        fill = rgb(self.color)
        if self.pressed or self.hover:
            fill = mix(fill, (0, 0, 0) if self.pressed else (255, 255, 255), 0.14)
        self.itemconfigure(self.back, image=self.face((fill, self.focused), lambda: slab(
            *self.size, self.unit, fill, self.radius, self.focused)))


class Slider(Control):
    """0 sampai top dalam langkah sebesar step. Klik, seret, putar roda mouse, atau pakai tombol panah."""

    def __init__(self, parent, value, command, step, top=20):
        super().__init__(parent, "200p", "24p")
        self.command, self.step, self.count = command, step, round(top / step)
        self.value = round(value / step)  # dihitung dalam langkah, supaya tidak ada sisa pembulatan
        (w, h), self.start = self.size, self.size[1] / 2
        self.length = w - h
        thick = round(3 * self.unit)
        self.create_line(self.start, h / 2, w - self.start, h / 2, fill=LINE, width=thick)
        self.done = self.create_line(0, 0, 0, 0, width=thick)
        self.ring, self.knob = self.create_image(0, 0), self.create_image(0, 0)
        self.bind("<ButtonPress-1>", self.drag)
        self.bind("<B1-Motion>", self.drag)
        self.bind("<MouseWheel>", lambda event: self.move_to(self.value + (1 if event.delta > 0 else -1)))
        for key, change in (("<Left>", -1), ("<Down>", -1), ("<Right>", 1), ("<Up>", 1),
                            ("<Home>", -self.count), ("<End>", self.count)):
            self.bind(key, lambda _, change=change: self.move_to(self.value + change))
        self.draw()

    def drag(self, event):
        self.focus_set()
        self.move_to(round((event.x - self.start) / self.length * self.count))

    def move_to(self, value):
        value = min(max(value, 0), self.count)
        if value != self.value:
            self.draw(value=value)
            self.command(round(value * self.step, 1))

    def draw(self, **state):
        self.__dict__.update(state)
        h, mid, part = self.size[1], self.size[1] / 2, self.value / self.count
        x = self.start + self.length * part
        self.coords(self.done, self.start, mid, x, mid)
        self.itemconfigure(self.done, fill=TEXT if self.hover or self.focused else MUTED)
        self.coords(self.knob, x, mid)
        level = round(part * 20)  # 20 fase sudah terlihat mulus
        self.itemconfigure(self.knob, image=self.face(level, lambda: moon(round(h * 0.75), level / 20)))
        self.coords(self.ring, x, mid)
        ring = self.face("ring", lambda: slab(h, h, self.unit, rgb(GROUND), mid / self.unit - 3, True))
        self.itemconfigure(self.ring, state="normal" if self.focused else "hidden", image=ring)


class Switch(Control):
    def __init__(self, parent, on, command):
        super().__init__(parent, "45p", "24p")
        self.on, self.command = on, command
        self.back, self.knob = self.create_image(0, 0, anchor="nw"), self.create_image(0, 0)
        for event in ("<ButtonRelease-1>", "<space>", "<Return>"):
            self.bind(event, lambda _: self.flip())
        self.draw()

    def flip(self):
        self.draw(on=not self.on)
        self.command(self.on)

    def draw(self, **state):
        self.__dict__.update(state)
        w, h = self.size
        fill = mix(rgb(LINE if self.on else RAISED), (255, 255, 255), 0.14 * self.hover)
        self.itemconfigure(self.back, image=self.face((fill, self.focused), lambda: slab(
            w, h, self.unit, fill, h / 2 / self.unit - 3, self.focused)))
        self.coords(self.knob, w - h / 2 if self.on else h / 2, h / 2)
        self.itemconfigure(self.knob, image=self.face(self.on, lambda: moon(round(h * 0.62), float(self.on))))


def tint(window, color):
    """Title bar ikut warna jendela. Windows 10 hanya mengenal mode gelap (20), warna bebas (35) mulai Windows 11."""
    r, g, b = rgb(color)
    for attribute, value in ((20, 1), (35, r | g << 8 | b << 16)):
        dwm.DwmSetWindowAttribute(int(window.wm_frame(), 16), attribute, C.byref(C.c_int(value)), 4)


def dark_title(window):
    window.update_idletasks()
    tint(window, GROUND)


class Code(tk.Frame):
    """Kotak kode Lua dengan nomor baris dan warna, dipakai editor dan galeri. changed() dipanggil saat isinya
    berubah, checked(masalah) setelah pengguna berhenti mengetik setengah detik."""

    def __init__(self, parent, changed=None, checked=None):
        super().__init__(parent, bg=DEEP)
        self.changed, self.checked, self.painted, self.still = changed, checked, "", 0
        look = dict(bg=DEEP, font=("Consolas", 11), bd=0, pady="10p", highlightthickness=0, wrap="none")
        self.numbers = tk.Text(self, width=4, fg=CODE["comment"], padx="6p", cursor="arrow", takefocus=0, **look)
        self.numbers.tag_configure("line", justify="right")
        self.numbers.tag_configure("wrong", foreground=ERROR)
        self.numbers.bindtags((str(self.numbers),))  # tidak bisa diklik atau digulir sendiri
        self.text = tk.Text(self, fg=TEXT, insertbackground=TEXT, padx="8p", selectbackground=MUTED,
                            selectforeground=DEEP, undo=True, maxundo=-1, **look)
        for tag, color in CODE.items():
            self.text.tag_configure(tag, foreground=color)
        self.text.tag_configure("wrong", background=WRONG)
        self.text.tag_raise("sel")
        self.scroll = ttk.Scrollbar(self, command=self.text.yview)
        self.text.configure(yscrollcommand=self.scrolled)
        self.numbers.pack(side="left", fill="y")
        self.scroll.pack(side="right", fill="y")
        self.text.pack(fill="both", expand=True)
        self.watch()

    def scrolled(self, first, last):
        self.scroll.set(first, last)
        self.numbers.yview_moveto(first)

    def source(self):
        return self.text.get("1.0", "end-1c")

    def load(self, source):
        self.text.configure(state="normal")
        self.text.replace("1.0", "end", source)
        self.text.mark_set("insert", "1.0")
        self.text.see("1.0")
        self.text.edit_reset()
        self.text.edit_modified(False)
        self.paint()

    def watch(self):  # tk.Text tidak punya event yang selalu muncul di setiap perubahan isi
        self.timer = self.after(120, self.watch)
        self.still += 1
        if self.source() != self.painted:
            self.paint()
        elif self.still == 4 and self.checked:
            self.checked(self.mark())

    def paint(self):
        source = self.painted = self.source()
        self.still = 0
        starts = [0] + [match.end() for match in re.finditer("\n", source)]
        self.numbers["state"] = "normal"
        self.numbers.replace("1.0", "end", "\n".join(map(str, range(1, len(starts) + 1))), "line")
        self.numbers["state"] = "disabled"
        self.numbers.yview_moveto(self.text.yview()[0])
        spans = {tag: [] for tag in CODE}
        for token in LUA.finditer(source):
            word = token["word"]
            tag = ("keyword" if word in KEYWORDS else "api" if word in API else None) if word else token.lastgroup
            if tag:
                for position in token.span():
                    line = bisect.bisect_right(starts, position)
                    spans[tag].append(f"{line}.{position - starts[line - 1]}")
        for tag, places in spans.items():
            self.text.tag_remove(tag, "1.0", "end")
            if places:
                self.text.tag_add(tag, *places)
        self.text.tag_remove("wrong", "1.0", "end")
        if self.changed:
            self.changed()

    def mark(self):
        """Cek isinya dan tandai baris yang bermasalah."""
        found = problem(self.painted)
        if found:
            for box in (self.text, self.numbers):
                box.tag_add("wrong", f"{found[0]}.0", f"{found[0] + 1}.0")
        return found

    def destroy(self):
        self.after_cancel(self.timer)
        super().destroy()


class Editor(tk.Toplevel):
    def __init__(self, app, path):
        raw = Path(path).read_bytes()  # sebelum jendela dibuat, supaya gagal baca tidak menyisakan jendela kosong
        try:
            self.encoding, text = "utf-8", raw.decode("utf-8-sig")
        except UnicodeDecodeError:
            self.encoding, text = "latin-1", raw.decode("latin-1")  # semua byte asli tetap utuh saat disimpan lagi
        self.newline = "\r\n" if b"\r\n" in raw else "\n"
        super().__init__(app, bg=GROUND)
        self.withdraw()
        self.app, self.path = app, path
        self.title(Path(path).name)
        px = self.winfo_pixels
        self.geometry(f"{px('520p')}x{px('430p')}")
        self.minsize(px("320p"), px("220p"))
        bar = tk.Frame(self, bg=GROUND, padx="10p", pady="8p")
        bar.pack(fill="x")
        self.save_button = Button(bar, "120p", self.save)
        self.save_button.pack(side="left")
        self.status = tk.Label(self, bg=GROUND, fg=MUTED, font=("Segoe UI", 10), anchor="w", padx="12p", pady="5p")
        self.status.pack(side="bottom", fill="x")
        self.code = Code(self, self.show, self.report)
        self.code.pack(fill="both", expand=True)
        self.text = self.code.text
        self.code.load(text.replace("\r\n", "\n"))
        self.text.bind("<<Modified>>", lambda _: self.show())
        for event in ("<Control-s>", "<Control-S>"):
            self.bind(event, lambda _: self.save())
        self.protocol("WM_DELETE_WINDOW", self.close)
        self.show()
        dark_title(self)
        self.deiconify()
        self.text.focus_set()

    def show(self):
        changed = self.text.edit_modified()
        self.save_button.show("Simpan (Ctrl+S)" if changed else "Tersimpan", MOON if changed else RAISED)

    def report(self, found):
        self.status["text"] = f"Baris {found[0]}: {found[1]}" if found else "Tidak ada error"
        self.status["fg"] = ERROR if found else MUTED

    def save(self):
        try:
            data = self.text.get("1.0", "end-1c").replace("\n", self.newline).encode(self.encoding)
            Path(self.path).write_bytes(data)
        except (OSError, UnicodeError) as e:
            messagebox.showerror("Gagal menyimpan", str(e), parent=self)
            return False
        self.text.edit_modified(False)
        self.app.reload(self.path)
        return True

    def close(self):
        """False kalau batal ditutup."""
        if self.text.edit_modified():
            answer = messagebox.askyesnocancel("Macro Lua", f"Simpan perubahan di {Path(self.path).name}?", parent=self)
            if answer is None or (answer and not self.save()):
                return False
        self.app.editor = None
        self.destroy()
        return True


class Ask(tk.Toplevel):
    """Formulir kecil. fields = {label: isi awal}, check(isian) mengembalikan pesan kalau ada yang salah.
    Hasilnya daftar isian di answer, None kalau batal."""

    def __init__(self, parent, title, fields, check, done="Simpan"):
        super().__init__(parent, bg=GROUND, padx="20p", pady="16p")
        self.withdraw()
        self.title(title)
        self.resizable(False, False)
        self.check, self.answer, self.entries = check, None, []
        for label, value in fields.items():
            tk.Label(self, text=label, bg=GROUND, fg=TEXT, font=("Segoe UI", 10)).pack(anchor="w")
            entry = tk.Entry(self, width=36, bg=DEEP, fg=TEXT, insertbackground=TEXT, bd=0, font=("Segoe UI", 11),
                             highlightthickness=1, highlightbackground=LINE, highlightcolor=TEXT,
                             selectbackground=MUTED, selectforeground=DEEP)
            entry.insert(0, value)
            entry.pack(fill="x", ipady="4p", pady=("4p", "6p"))
            entry.bind("<Return>", lambda _: self.submit())
            self.entries.append(entry)
        self.problem = tk.Label(self, bg=GROUND, fg=ERROR, font=("Segoe UI", 9))
        self.problem.pack(anchor="w")
        row = tk.Frame(self, bg=GROUND)
        row.pack(anchor="w", pady=("4p", 0))
        for text, color, command in ((done, MOON, self.submit), ("Batal", RAISED, self.destroy)):
            button = Button(row, "84p", command)
            button.show(text, color)
            button.pack(side="left")
        self.bind("<Escape>", lambda _: self.destroy())
        self.transient(parent)
        dark_title(self)
        self.geometry(f"+{parent.winfo_rootx() + 40}+{parent.winfo_rooty() + 80}")
        self.deiconify()
        self.entries[0].select_range(0, "end")
        self.entries[0].focus_set()
        self.grab_set()
        self.wait_window()

    def submit(self):
        values = [entry.get().strip() for entry in self.entries]
        self.problem["text"] = self.check(values)
        if not self.problem["text"]:
            self.answer = values
            self.destroy()


def name_check(taken):
    """Pengecek untuk Ask yang meminta satu nama baru."""
    taken = [name.lower() for name in taken]

    def check(values):
        name = values[0]
        return ("Namanya belum diisi." if not name else "Nama ini sudah dipakai." if name.lower() in taken else
                "Paling panjang 30 huruf." if len(name) > 30 else "")
    return check


def safe(name):
    """Nama file yang diterima Windows."""
    name = re.sub(r'[<>:"/\\|?*\x00-\x1f]', "", name).strip(" .")[:60]
    return f"_{name}" if re.fullmatch(r"(?i)(con|prn|aux|nul|com\d|lpt\d)(\..*)?", name) else name or "script"


def keep(name, data):
    """Simpan ke folder script. Isi yang sama tidak digandakan, dan nama yang sudah dipakai file lain diberi nomor."""
    SCRIPTS.mkdir(parents=True, exist_ok=True)
    for number in itertools.count(1):
        path = SCRIPTS / (f"{safe(name)}.lua" if number == 1 else f"{safe(name)} ({number}).lua")
        if not path.exists():
            path.write_bytes(data)
            return path
        if path.read_bytes() == data:
            return path


def about(source):
    """Nama, Oleh, dan Deskripsi dari komentar di awal script."""
    return dict(re.findall(r"^--[ \t]*(Nama|Oleh|Deskripsi):[ \t]*(.+?)[ \t\r]*$", source[:2000], re.M))


class Gallery(tk.Toplevel):
    """Script yang tersimpan di app ini, dan script dari pengguna lain di folder galeri repo GitHub."""

    def __init__(self, app):
        super().__init__(app, bg=GROUND)
        self.withdraw()
        self.app, self.online, self.names, self.urls, self.sources = app, False, [], None, {}
        self.jobs = queue.SimpleQueue()  # hasil unduhan, dijalankan di thread jendela oleh poll()
        self.title("Galeri script")
        px = self.winfo_pixels
        self.geometry(f"{px('600p')}x{px('420p')}")
        self.minsize(px("520p"), px("320p"))
        top = tk.Frame(self, bg=GROUND)
        top.pack(fill="x", padx="18p", pady=("14p", "8p"))
        self.tabs = [Button(top, width, lambda online=online: self.open_tab(online))
                     for width, online in (("84p", False), ("128p", True))]
        for tab in self.tabs:
            tab.pack(side="left")
        self.side_button = Button(top, "112p", self.side)
        self.side_button.pack(side="right")

        self.status = tk.Label(self, bg=GROUND, fg=MUTED, font=("Segoe UI", 9), anchor="w", justify="left")
        self.status.pack(side="bottom", fill="x", padx="20p", pady=("2p", "10p"))
        self.status.bind("<Configure>", lambda event: self.status.configure(wraplength=event.width))
        actions = tk.Frame(self, bg=GROUND)
        actions.pack(side="bottom", fill="x", padx="18p", pady=("8p", 0))
        self.use_button = Button(actions, "118p", self.use)
        self.use_button.show("Pakai script ini", MOON)
        self.share_button, self.delete_button, self.folder_button = (
            Button(actions, "68p", self.share), Button(actions, "58p", self.delete),
            Button(actions, "88p", self.open_folder))
        for column, (button, text) in enumerate(((self.use_button, None), (self.share_button, "Bagikan"),
                                                 (self.delete_button, "Hapus"), (self.folder_button, "Buka folder"))):
            if text:
                button.show(text)
            button.grid(row=0, column=column)

        self.list = tk.Listbox(self, width=22, bg=DEEP, fg=TEXT, selectbackground=SHADE, selectforeground=TEXT,
                               activestyle="none", bd=0, highlightthickness=1, highlightbackground=DEEP,
                               highlightcolor=MUTED, exportselection=False, font=("Segoe UI", 11))
        self.list.pack(side="left", fill="y", padx=("20p", "10p"))
        self.list.bind("<<ListboxSelect>>", lambda _: self.pick())
        for event in ("<Double-1>", "<Return>"):
            self.list.bind(event, lambda _: self.use())
        self.headline = tk.Label(self, bg=GROUND, fg=TEXT, font=("Segoe UI Semibold", 13), anchor="w")
        self.headline.pack(fill="x", padx=(0, "20p"))
        self.info = tk.Label(self, bg=GROUND, fg=MUTED, font=("Segoe UI", 10), anchor="w", justify="left")
        self.info.pack(fill="x", padx=(0, "20p"), pady=(0, "6p"))
        self.info.bind("<Configure>", lambda event: self.info.configure(wraplength=event.width))
        self.code = Code(self)
        self.code.pack(fill="both", expand=True, padx=(0, "20p"))
        self.protocol("WM_DELETE_WINDOW", self.close)
        self.bind("<Escape>", lambda _: self.close())
        self.open_tab(False)
        self.poll()
        dark_title(self)
        self.deiconify()
        self.list.focus_set()

    def poll(self):
        self.timer = self.after(100, self.poll)
        while not self.jobs.empty():
            self.jobs.get()()

    def fetch(self, url, done):
        def work():
            try:
                with urlopen(url, timeout=15) as reply:
                    data = reply.read(1_000_000)
                self.jobs.put(lambda: done(data))
            except Exception as e:
                message = (("Belum ada script di galeri.", "") if getattr(e, "code", 0) == 404 else
                           ("Galeri tidak bisa dimuat", f"Cek internetmu, lalu klik Muat ulang. ({e})"))
                self.jobs.put(lambda: self.online and self.preview(*message, ""))
        threading.Thread(target=work, daemon=True).start()

    def open_tab(self, online):
        self.online = online
        for tab, text, active in zip(self.tabs, ("Script saya", "Dari pengguna lain"), (not online, online)):
            tab.show(text, TEXT if active else RAISED)
        self.side_button.show("Muat ulang" if online else "Tambah file .lua")
        self.status["text"] = ""
        for button in (self.share_button, self.delete_button, self.folder_button):
            (button.grid_remove if online else button.grid)()
        if not online:
            self.fill(sorted((path.stem for path in SCRIPTS.glob("*.lua")), key=str.lower))
        elif self.urls is not None:
            self.fill(list(self.urls))
        elif REPO:
            self.fill([], "Memuat…")
            self.fetch(f"https://api.github.com/repos/{REPO}/contents/galeri", self.listed)
        else:
            self.fill([], "Galeri online hanya ada di MacroLua.exe dari GitHub.")

    def listed(self, data):
        self.urls = {Path(item["name"]).stem: item["download_url"] for item in json.loads(data)
                     if item["type"] == "file" and item["name"].lower().endswith(".lua")}
        if self.online:
            self.open_tab(True)

    def fill(self, names, empty="", chosen=None):
        self.names = names
        self.list.delete(0, "end")
        for name in names:
            self.list.insert("end", f" {name}")
        current = Path(self.app.path).stem if self.app.path else ""
        chosen = chosen or (current if current in names else names[0] if names else None)
        if chosen:
            self.list.selection_set(names.index(chosen))
            self.list.see(names.index(chosen))
            self.pick()
        else:
            if not self.online:
                hint = "Tambah file .lua, ambil dari pengguna lain, atau klik Buat Script Baru di jendela utama."
                self.preview("Belum ada script", hint, "")
            else:
                self.preview(empty or "Belum ada script di galeri.", "", "")

    def selected(self):
        index = self.list.curselection()
        return self.names[index[0]] if index else None

    def path(self):
        return SCRIPTS / f"{self.selected()}.lua"

    def pick(self):
        name = self.selected()
        if not name:
            return
        if not self.online:
            try:
                self.describe(name, self.path().read_text("utf-8-sig", errors="replace"))
            except OSError as e:
                self.preview(name, str(e), "")
        elif name in self.sources:
            self.describe(name, self.sources[name].decode("utf-8-sig", "replace"))
        else:
            def done(data):
                self.sources[name] = data
                if self.online and self.selected() == name:
                    self.pick()
            self.preview(name, "Memuat…", "")
            self.fetch(self.urls[name], done)

    def describe(self, name, source):
        details = about(source)
        parts = [f"Oleh {details['Oleh']}." if "Oleh" in details else "", details.get("Deskripsi", "")]
        if self.online:
            parts.append("Baca isinya dulu, karena script bisa menekan tombol dan mengklik apa saja.")
        self.preview(details.get("Nama", name), " ".join(filter(None, parts)), source)

    def preview(self, title, info, source):
        self.headline["text"], self.info["text"] = title, info
        self.code.load(source.replace("\r\n", "\n"))
        self.code.text["state"] = "disabled"

    def use(self):
        name = self.selected()
        if not name or (self.online and name not in self.sources):
            return
        try:
            path = keep(name, self.sources[name]) if self.online else self.path()
        except OSError as e:
            self.status["text"] = f"Gagal menyimpan: {e}"
            return
        self.app.select(str(path))
        self.status["text"] = (f"{path.name} dipakai di profil {self.app.profile}."
                               f"{' Sudah tersimpan di Script saya.' if self.online else ''}")

    def side(self):
        """Tombol kanan atas: tambah file di Script saya, muat ulang di Dari pengguna lain."""
        if self.online:
            self.urls, self.sources = None, {}
            return self.open_tab(True)
        paths = filedialog.askopenfilenames(parent=self, filetypes=[("Script Lua", "*.lua")])
        try:
            kept = [keep(Path(path).stem, Path(path).read_bytes()) for path in paths]
        except OSError as e:
            self.status["text"] = f"Gagal menambahkan: {e}"
            return
        if kept:
            self.open_tab(False)
            self.fill(self.names, chosen=kept[-1].stem)
            self.status["text"] = f"{len(kept)} script ditambahkan. File aslinya tidak berubah."

    def delete(self):
        name = self.selected()
        if not name:
            return
        path = str(self.path())
        if self.app.editor and self.app.editor.path == path:
            self.status["text"] = "Script ini sedang dibuka di editor. Tutup editornya dulu."
            return
        if messagebox.askyesno("Hapus script", f"Hapus {name}.lua dari app? Ini tidak bisa dikembalikan.", parent=self):
            try:
                Path(path).unlink()
            except OSError as e:
                self.status["text"] = f"Gagal menghapus: {e}"
                return
            if self.app.path == path:
                self.app.drop("File-nya sudah dihapus.")
            for profile in self.app.profiles.values():
                if profile["path"] == path:
                    profile["path"] = ""
            self.open_tab(False)
            self.status["text"] = f"{name}.lua dihapus."

    def open_folder(self):
        SCRIPTS.mkdir(parents=True, exist_ok=True)
        os.startfile(SCRIPTS)

    def share(self):
        """Buka halaman GitHub yang sudah terisi. Pengirim login di browser, jadi app tidak menyimpan akunnya."""
        name = self.selected()
        if not name:
            return
        if not REPO:
            self.status["text"] = "Bagikan hanya ada di MacroLua.exe dari GitHub."
            return
        source = self.code.source()
        found = problem(source)
        if found:
            self.status["text"] = f"Perbaiki dulu baris {found[0]}: {found[1]}."
            return
        details = about(source)
        answer = Ask(self, "Bagikan script", {
            "Nama script": details.get("Nama", name), "Namamu": details.get("Oleh", ""),
            "Kegunaannya, satu kalimat": details.get("Deskripsi", "")},
            lambda values: "" if all(values) else "Semua kolom harus diisi.", "Lanjut").answer
        if not answer:
            return
        body = re.sub(r"\A(?:--[ \t]*(?:Nama|Oleh|Deskripsi):[^\n]*\n)*\s*", "", source)
        content = "-- Nama: {}\n-- Oleh: {}\n-- Deskripsi: {}\n\n".format(*answer) + body
        slug = re.sub(r"[^a-z0-9]+", "-", answer[0].lower()).strip("-") or "script"
        self.clipboard_clear()
        self.clipboard_append(content)
        file, address = f"galeri/{slug}.lua", f"https://github.com/{REPO}/new/main?"
        url = address + urlencode({"filename": file, "value": content})
        if len(url) > 6000:  # GitHub menolak alamat yang terlalu panjang
            url = address + urlencode({"filename": file})
        webbrowser.open(url)
        self.status["text"] = (
            "Lanjutkan di browser: login GitHub, klik Propose changes, lalu Create pull request. Kalau halamannya "
            f"kosong, beri nama {file} dan tempel isinya dengan Ctrl+V. Script tampil di galeri setelah disetujui.")

    def close(self):
        self.after_cancel(self.timer)
        self.app.gallery = None
        self.destroy()


class Settings(tk.Toplevel):
    def __init__(self, app):
        super().__init__(app, bg=GROUND, padx="20p", pady="16p")
        self.withdraw()
        self.app, self.waiting = app, False
        self.title("Pengaturan")
        self.resizable(False, False)
        self.columnconfigure(0, weight=1)
        self.hotkey_button = Button(self, "110p", self.capture)
        self.text("Tombol start/stop").grid(row=0, sticky="w")
        self.hotkey_button.grid(row=0, column=1, columnspan=2, sticky="e")
        self.switches = []
        self.switch(1, "Bunyi saat start dan stop", "sound", gap="8p")
        self.switch(2, "Sembunyikan ke tray saat diminimalkan", "to_tray")
        self.heading = self.text("", font=("Segoe UI Semibold", 12))
        self.heading.grid(row=3, columnspan=3, sticky="w", pady=("20p", 0))
        self.switch(4, "Pemicunya klik kiri + kanan, bukan klik kiri saja", "both")
        self.switch(5, "Klik otomatis jalan terus tanpa ditahan", "free")
        self.text("Ganti profil otomatis", font=("Segoe UI Semibold", 12)).grid(
            row=6, columnspan=3, sticky="w", pady=("20p", 0))
        self.note = self.text("Profil langsung terpilih saat aplikasinya dibuka.", fg=MUTED)
        self.note.grid(row=7, columnspan=3, sticky="w")
        self.rules = tk.Frame(self, bg=GROUND)
        self.rules.grid(row=8, columnspan=3, sticky="ew", pady="4p")
        self.rules.columnconfigure(0, weight=1)
        add = Button(self, "200p", self.add_rule)
        add.show("Pasangkan profil ini ke aplikasi")
        add.grid(row=9, columnspan=3, sticky="w")
        self.draw_rules()
        self.sync()
        self.protocol("WM_DELETE_WINDOW", self.close)
        self.bind("<Escape>", lambda _: self.waiting or self.close())  # saat menunggu tombol, Escape hanya membatalkan
        dark_title(self)
        self.deiconify()
        self.focus_set()

    def text(self, text, parent=None, fg=TEXT, font=("Segoe UI", 10)):
        return tk.Label(parent or self, text=text, bg=GROUND, fg=fg, font=font)

    def switch(self, row, label, name, gap=0):
        self.text(label).grid(row=row, sticky="w", pady=(gap, 0))
        state = self.text("", fg=MUTED)
        state.grid(row=row, column=1, sticky="e", padx=("24p", "2p"), pady=(gap, 0))
        switch = Switch(self, getattr(self.app, name), lambda on: setattr(self.app, name, on))
        switch.grid(row=row, column=2, pady=(gap, 0))
        self.switches.append((name, switch, state))

    def capture(self):
        self.app.capturing = True

    def sync(self):  # tombol ditangkap di thread listen, dan profil bisa berganti sendiri saat jendela ini terbuka
        self.waiting = self.app.capturing
        self.hotkey_button.show("Tekan tombol…" if self.waiting else self.app.hotkey.upper(),
                                MOON if self.waiting else RAISED)
        self.heading["text"] = f"Profil {self.app.profile}"
        for name, switch, state in self.switches:
            on = getattr(self.app, name)
            state["text"] = "Nyala" if on else "Mati"
            if switch.on != on:
                switch.draw(on=on)
        self.app.after(100, self.poll)

    def poll(self):
        if self.app.settings is self:
            self.sync()

    def add_rule(self):
        self.note["text"] = "Pindah ke aplikasinya sekarang, ditunggu 5 detik…"
        self.app.after(5000, self.finish_rule, self.app.profile)

    def finish_rule(self, name):
        if self.app.settings is not self or name not in self.app.profiles:
            return
        exe = foreground()
        if exe and exe != Path(sys.executable).name.lower():
            self.app.rules[exe] = name
            self.note["text"] = f"{exe} sekarang memakai profil {name}."
            self.draw_rules()
        else:
            self.note["text"] = "Aplikasinya belum terbaca. Klik lagi, lalu pindah ke jendelanya."

    def draw_rules(self):
        for child in self.rules.winfo_children():
            child.destroy()
        for row, (exe, name) in enumerate(self.app.rules.items()):
            self.text(f"{exe}: {name}", self.rules).grid(row=row, sticky="w")
            button = Button(self.rules, "56p", lambda exe=exe: self.remove_rule(exe))
            button.show("Hapus")
            button.grid(row=row, column=1)
        if not self.app.rules:
            self.rules["height"] = 1  # Frame yang isinya dihapus tidak mengecil sendiri

    def remove_rule(self, exe):
        del self.app.rules[exe]
        self.draw_rules()

    def close(self):
        self.app.capturing = False
        self.app.settings = None
        self.destroy()


class App(tk.Tk):
    def __init__(self):
        super().__init__()
        self.withdraw()  # ditampilkan setelah title bar gelap terpasang, supaya tidak berkedip putih
        self.__dict__.update(load_settings())  # semua nama di PROFILE dan DEFAULTS
        self.macro = self.shown = self.editor = self.settings = self.gallery = self.sink = None
        self.capturing = self.hidden = self.reveal = False
        self.saved = self.active = ""  # pengaturan yang sudah tersimpan, exe yang sedang aktif
        self.updating = self.restart = False
        self.newest, self.instance, self.sliders = (BUILD, ""), None, {}
        self.lines = collections.deque(maxlen=300)
        self.title(f"Macro Lua v{VERSION}")
        self.configure(bg=GROUND)
        px = self.winfo_pixels  # ukuran dalam poin ("18p") ikut membesar di layar 125%, 150%, dst.
        self.geometry(f"{px('440p')}x{px('475p')}")
        self.minsize(px("420p"), px("395p"))
        animated = W.BOOL(True)
        u32.SystemParametersInfoW(0x1042, 0, C.byref(animated), 0)  # "Efek animasi" di Pengaturan Windows
        self.animated, self.step, self.gliding, self.moons = bool(animated), 0, False, {}

        # Langit: status dan satu tombol utama
        self.sky = tk.Canvas(self, height="140p", bg=SKY, highlightthickness=0)
        self.sky.pack(fill="x")
        self.stars = [self.sky.create_oval(0, 0, 0, 0, width=0) for _ in STARS]
        self.moon = self.sky.create_image(0, 0)
        self.headline = self.sky.create_text(px("20p"), px("16p"), anchor="nw", font=("Segoe UI Semibold", 21))
        self.detail = self.sky.create_text(px("21p"), px("50p"), anchor="nw", fill=MUTED, font=("Segoe UI", 10))
        self.main_button = Button(self.sky, "138p", lambda: self.toggle() if self.ready() or self.running()
                                  else self.open_gallery(), height="38p", radius=22,
                                  font=("Segoe UI Semibold", 12))
        self.sky.create_window(px("18p"), px("82p"), anchor="nw", window=self.main_button)
        self.profile_button = Button(self.sky, "132p", self.choose_profile)
        h = px("4p")  # segitiga digambar sendiri, karena hurufnya tidak ada di semua font
        self.arrow = image(2 * h, h, lambda x, y: (*rgb(MUTED), round(255 * cover((abs(x - h) - h + y) * 0.7))))
        self.profile_button.create_image(px("118p"), px("14p"), image=self.arrow)
        self.sky.create_window(px("158p"), px("87p"), anchor="nw", window=self.profile_button)
        self.sky.bind("<Configure>", lambda _: self.draw_sky())

        # Tanah: alat untuk script, lalu jitter, tarikan, dan klik otomatis
        tools = tk.Frame(self, bg=GROUND)
        tools.pack(fill="x", padx="18p", pady=("12p", 0))
        gallery_button = Button(tools, "60p", self.open_gallery)
        gallery_button.show("Galeri")
        self.edit_button = Button(tools, "56p", self.edit)
        self.edit_button.show("Edit")
        self.drop_button = Button(tools, "84p", self.drop)
        self.drop_button.show("Lepas script")
        new_button = Button(tools, "118p", self.new_script)
        new_button.show("Buat Script Baru")
        for column, button in enumerate((gallery_button, self.edit_button, self.drop_button, new_button)):
            button.grid(row=0, column=column)
        knobs = tk.Frame(self, bg=GROUND)
        knobs.pack(fill="x", padx="20p", pady=("16p", "14p"))
        # Tarikan itu kecepatan, jadi perlu halus. Getaran di bawah setengah piksel tidak terasa.
        for row, (name, label, step) in enumerate((("jitter", "Jitter", 0.5), ("pull", "Tarik ke bawah", 0.1),
                                                   ("clicks", "Klik otomatis", 1))):
            amount = tk.Label(knobs, bg=GROUND, fg=MUTED, font=("Segoe UI", 10))
            self.set_amount(name, amount, getattr(self, name))
            tk.Label(knobs, text=label, bg=GROUND, fg=TEXT, font=("Segoe UI", 10)).grid(row=row, sticky="w")
            self.sliders[name] = Slider(knobs, getattr(self, name), lambda value, name=name, amount=amount:
                                        self.set_amount(name, amount, value), step)
            self.sliders[name].grid(row=row, column=1, padx="8p")
            amount.grid(row=row, column=2, sticky="w")
        self.trigger = tk.Label(knobs, bg=GROUND, fg=MUTED, font=("Segoe UI", 9))
        self.trigger.grid(row=3, column=1, columnspan=2, sticky="w", padx="19p")

        # Kaki: hal yang jarang disentuh
        foot = tk.Frame(self, bg=GROUND)
        foot.pack(side="bottom", fill="x", padx="11p", pady="4p")
        self.update_button = Button(foot, "52p", self.start_update)
        self.update_button.pack(side="left")
        self.notice = tk.Label(foot, bg=GROUND, fg=MOON, font=("Segoe UI", 9))
        self.notice.pack(side="left", padx="4p")
        settings_button = Button(foot, "70p", self.open_settings)
        settings_button.show("Pengaturan", GROUND)
        settings_button.pack(side="right")

        style = ttk.Style(self)
        style.theme_use("clam")  # scrollbar bawaan Windows tidak bisa digelapkan
        style.layout("Vertical.TScrollbar", [("Vertical.Scrollbar.trough", {"sticky": "ns", "children": [
            ("Vertical.Scrollbar.thumb", {"expand": True, "sticky": "nswe"})]})])
        style.configure("Vertical.TScrollbar", gripcount=0, troughcolor=DEEP, bordercolor=DEEP, background=RAISED,
                        lightcolor=RAISED, darkcolor=RAISED)
        hidden = [("disabled", DEEP)]  # "disabled" = semua isi log sudah terlihat
        style.map("Vertical.TScrollbar", background=hidden, lightcolor=hidden, darkcolor=hidden)
        log = tk.Frame(self, bg=DEEP)
        log.pack(fill="both", expand=True)
        self.output = tk.Text(log, height=1, bg=DEEP, fg=TEXT, font=("Consolas", 10), bd=0, padx="20p", pady="12p",
                              spacing3="2p", highlightthickness=1, highlightbackground=DEEP, highlightcolor=MUTED,
                              selectbackground=MUTED, selectforeground=DEEP)
        scroll = ttk.Scrollbar(log, command=self.output.yview)
        scroll.pack(side="right", fill="y")
        self.output.pack(fill="both", expand=True)
        self.output.tag_configure("error", foreground=ERROR)
        self.output.tag_configure("hint", foreground=MUTED)
        self.output.tag_configure("warning", foreground=MOON)
        self.output.insert("end", "Pesan dari script muncul di sini.", "hint")
        self.output.configure(state="disabled", yscrollcommand=scroll.set)

        self.protocol("WM_DELETE_WINDOW", self.close)
        self.bind("<Unmap>", self.minimized)
        self.refresh()
        self.tick()
        dark_title(self)
        frame = int(self.wm_frame(), 16)
        # Bukan iconbitmap(): Tk memperkecil gambar 32 px, sedangkan LoadImage memilih ukuran yang pas dari icon.ico.
        # Kalau file itu tidak ada (macro.py diunduh sendirian), ikon bawaan Tk tetap dipakai.
        for index, metric in ((-14, 11), (-34, 49)):  # ikon besar, lalu ikon kecil untuk title bar dan tray
            size = u32.GetSystemMetrics(metric)
            if icon := u32.LoadImageW(None, str(Path(__file__).with_name("icon.ico")), 1, size, size, 0x10):
                u32.SetClassLongPtrW(frame, index, icon)
        self.deiconify()
        self.after(300, self.prepare)
        self.icon = (u32.SendMessageW(frame, 0x7F, 0, 0) or u32.GetClassLongPtrW(frame, -34)  # ikon jendela ini
                     or u32.LoadIconW(None, 32512))  # ikon bawaan Windows
        threading.Thread(target=listen, args=(self,), daemon=True).start()
        threading.Thread(target=shake, args=(self,), daemon=True).start()
        threading.Thread(target=click, args=(self,), daemon=True).start()
        threading.Thread(target=watch, args=(self,), daemon=True).start()

    def running(self):
        return bool(self.macro and self.macro.is_alive())

    def edit(self):
        if self.editor:
            if self.editor.path == self.path:
                self.editor.deiconify()
                self.editor.lift()
                return self.editor.text.focus_set()
            if not self.editor.close():
                return
        try:
            self.editor = Editor(self, self.path)
        except OSError as e:
            self.lines.append(f"Error: {e}")

    def drop(self, note="File-nya tidak terhapus."):
        """Profil ini tidak memakai script lagi. Slider yang menyala tetap jalan."""
        self.lines.append(f"{Path(self.path).name} dilepas dari profil {self.profile}. {note}")
        self.path = ""
        if self.running():
            if self.ready():
                self.restart_macro()
            else:
                self.macro.stop.set()

    def restart_macro(self):
        self.macro.stop.set()
        self.macro.join(1)
        self.toggle()

    def reload(self, path):  # script yang sedang berjalan langsung memakai isi yang baru disimpan
        if self.running() and self.macro.path == self.path == path:
            self.restart_macro()
        if self.gallery and not self.gallery.online:
            self.gallery.pick()

    def new_script(self):
        taken = [path.stem for path in SCRIPTS.glob("*.lua")]
        answer = Ask(self, "Buat Script Baru", {"Nama script": ""}, name_check(taken)).answer
        if not answer:
            return
        try:
            path = keep(answer[0], TEMPLATE.encode())
        except OSError as e:
            self.lines.append(f"Error: {e}")
            return
        self.select(str(path))
        self.edit()
        if self.gallery:
            self.gallery.open_tab(False)

    def open_gallery(self):
        if self.gallery:
            self.gallery.deiconify()
            self.gallery.lift()
            self.gallery.focus_set()
        else:
            self.gallery = Gallery(self)

    def open_settings(self):
        if self.settings:
            self.settings.lift()
            self.settings.focus_set()
        else:
            self.settings = Settings(self)

    def choose_profile(self):
        menu = tk.Menu(self, tearoff=False, bg=RAISED, fg=TEXT, activebackground=SHADE, activeforeground=TEXT,
                       disabledforeground=LINE, selectcolor=MOON, bd=0, font=("Segoe UI", 10))
        self.picked = tk.StringVar(self, self.profile)
        for name in self.profiles:
            menu.add_radiobutton(label=name, value=name, variable=self.picked, command=lambda name=name: self.use(name))
        menu.add_separator()
        menu.add_command(label="Profil baru…", command=self.new_profile)
        menu.add_command(label="Ganti nama…", command=self.rename_profile)
        menu.add_command(label="Hapus profil ini", command=self.delete_profile,
                         state="normal" if len(self.profiles) > 1 else "disabled")
        button = self.profile_button
        menu.tk_popup(button.winfo_rootx(), button.winfo_rooty() + button.size[1])

    def use(self, name):
        """Pindah profil. Script yang sedang berjalan ikut berganti."""
        self.store()  # simpan dulu isi profil yang ditinggalkan
        self.profile, values = name, self.profiles[name]
        self.path, self.both, self.free = values["path"], values["both"], values["free"]
        for knob, slider in self.sliders.items():
            slider.move_to(round(values[knob] / slider.step))
        if self.running() and self.macro.path != self.path:
            self.restart_macro()

    def new_profile(self):
        answer = Ask(self, "Profil baru", {"Nama profil": ""}, name_check(self.profiles)).answer
        if answer:
            self.store()
            self.profile = answer[0]  # berawal sebagai salinan profil sebelumnya, disimpan oleh store()
            self.store()

    def rename_profile(self):
        old = self.profile
        others = [name for name in self.profiles if name != old]
        answer = Ask(self, "Ganti nama profil", {"Nama profil": old}, name_check(others)).answer
        if answer:
            name = answer[0]
            self.profiles = {name if key == old else key: value for key, value in self.profiles.items()}
            self.rules = {exe: name if target == old else target for exe, target in self.rules.items()}
            self.profile = name
            if self.settings:
                self.settings.draw_rules()

    def delete_profile(self):
        old = self.profile
        if messagebox.askyesno("Hapus profil", f"Hapus profil {old}? File .lua-nya tidak ikut terhapus.", parent=self):
            self.use(next(name for name in self.profiles if name != old))
            del self.profiles[old]
            self.rules = {exe: target for exe, target in self.rules.items() if target != old}
            if self.settings:
                self.settings.draw_rules()

    def store(self):
        self.profiles[self.profile] = {name: getattr(self, name) for name in PROFILE}
        text = json.dumps({name: getattr(self, name) for name in DEFAULTS}, indent=2)
        if text != self.saved:
            self.saved = text
            try:
                SETTINGS.parent.mkdir(parents=True, exist_ok=True)
                draft = SETTINGS.with_suffix(".tmp")
                draft.write_text(text, "utf-8")
                draft.replace(SETTINGS)
            except OSError as e:
                self.lines.append(f"Error: pengaturan gagal disimpan ({e})")

    def tick(self):
        """Dua kali per detik: simpan pengaturan yang berubah, dan ganti profil sesuai aplikasi yang aktif."""
        self.store()
        exe = foreground() if self.rules else ""
        if exe != self.active:
            self.active = exe
            name = self.rules.get(exe, self.profile)
            if name != self.profile:
                self.use(name)
                self.lines.append(f"{exe}: memakai profil {name}")
        self.after(500, self.tick)

    def tray(self, add):
        icon = NotifyIcon(cbSize=C.sizeof(NotifyIcon), hWnd=self.sink, uID=1, uFlags=7, uCallbackMessage=TRAY,
                          hIcon=self.icon, szTip="Macro Lua")
        return self.sink and shell32.Shell_NotifyIconW(0 if add else 2, C.byref(icon))

    def minimized(self, event):
        # kalau ikonnya gagal dibuat, jendela tetap di taskbar supaya app tidak hilang
        if event.widget is self and self.to_tray and self.state() == "iconic" and self.tray(True):
            self.hidden = True
            self.withdraw()

    def ready(self):
        return bool(self.path or self.jitter or self.pull or self.clicks)

    def set_amount(self, name, label, value):
        setattr(self, name, value)
        label["text"] = f"{value:g} {UNITS[name]}".replace(".", ",") if value else "Mati"

    def start_update(self):
        if not self.updating:
            self.updating = True
            threading.Thread(target=update, args=(self,), daemon=True).start()

    def select(self, path):
        self.path = path
        if self.running():
            self.lines.append(f"{Path(path).name} dipakai saat Start berikutnya.")

    def toggle(self):  # dipanggil juga dari thread listen, jadi jangan sentuh widget di sini
        if self.running():
            self.macro.stop.set()
        elif self.ready():
            self.macro = Macro(self.path, self.lines.append)
            self.macro.start()
        else:
            self.lines.append("Pilih script atau geser salah satu slider dulu.")

    def show(self, running, path, chosen, failed, ready, updating, newest, hotkey, profile, both, free):
        self.update_button.show("Tunggu…" if updating else "Update", MOON if newest[0] > BUILD else GROUND)
        fix = "perbaikan " if newest[1] == f"v{VERSION}" else ""  # rilis ulang dengan nama versi yang sama
        self.notice["text"] = f"{fix}{newest[1]} tersedia" if newest[0] > BUILD else ""
        self.profile_button.show(f"Profil: {profile if len(profile) <= 11 else profile[:10] + '…'}")
        for button in (self.edit_button, self.drop_button):
            (button.grid if chosen else button.grid_remove)()
        self.trigger["text"] = (f"Bekerja selama klik kiri{' + kanan' if both else ''} ditahan"
                                f"{'. Klik otomatis jalan terus.' if free else ''}")
        if running or ready:
            headline = "Macro berjalan" if running else "Berhenti karena error" if failed else "Siap dijalankan"
            name = Path(path).name if path else "Tanpa script"
            detail = name if len(name) <= 40 else f"{name[:24]}…{name[-14:]}"
            self.main_button.show(f"{'Stop' if running else 'Start'} ({hotkey.upper()})", TEXT if running else MOON)
        else:
            headline, detail = "Pilih script Lua", "Belum ada script yang dipilih"
            self.main_button.show("Pilih script", MOON)
        self.sky.itemconfigure(self.headline, text=headline, fill=ERROR if failed and not running else TEXT)
        self.sky.itemconfigure(self.detail, text=detail)
        self.draw_sky()

    def moon_at(self, level):  # level 0 (sabit) sampai 4 (purnama)
        if level not in self.moons:
            self.moons[level] = moon(self.winfo_pixels("124p"), level / 4, 0.35)
        return self.moons[level]

    def prepare(self, level=1):  # fase lain digambar setelah jendela tampil, supaya app cepat terbuka
        self.moon_at(level)
        if level < 4:
            self.after(50, self.prepare, level + 1)

    def draw_sky(self):
        t, width, pt = self.step / STEPS, self.sky.winfo_width(), self.winfo_fpixels("1p")
        sky = mix(rgb(SKY), rgb(MOONLIT), t)
        color = "#%02x%02x%02x" % sky
        self.sky["bg"] = self.main_button["bg"] = self.profile_button["bg"] = color
        star = "#%02x%02x%02x" % mix(rgb(MUTED), sky, t)
        for item, (x, y, r) in zip(self.stars, STARS):
            self.sky.coords(item, x * width - r * pt, (y - r) * pt, x * width + r * pt, (y + r) * pt)
            self.sky.itemconfigure(item, fill=star)
        rise = t * t * (3 - 2 * t)
        self.sky.coords(self.moon, width - 84 * pt, (124 - 56 * rise) * pt)
        self.sky.itemconfigure(self.moon, image=self.moon_at(round(t * 4)))
        tint(self, color)

    def glide(self):
        """Bulan naik saat macro mulai, dan turun saat berhenti. Sekali jalan, 0,3 detik."""
        goal = STEPS if self.running() else 0
        self.gliding = self.step != goal
        if self.gliding:
            self.step = self.step + (1 if goal > self.step else -1) if self.animated else goal
            self.draw_sky()
            self.after(25, self.glide)

    def refresh(self):
        if self.restart:
            self.restart = False
            if self.close():
                k32.CloseHandle(self.instance)  # supaya exe baru tidak mengira app ini masih berjalan
                # tanpa variabel ini, PyInstaller mengira exe baru adalah proses anak dari exe lama
                subprocess.Popen([sys.executable], env=os.environ | {"PYINSTALLER_RESET_ENVIRONMENT": "1"})
                return
            self.lines.append("Versi baru dipakai saat app dibuka lagi.")
        if self.reveal:
            self.reveal = self.hidden = False
            self.tray(False)
            self.deiconify()
            self.lift()
            self.focus_force()
        macro = self.macro
        running = self.running()
        state = (running, macro.path if running else self.path, self.path,
                 bool(macro and macro.failed and macro.path == self.path), self.ready(), self.updating,
                 self.newest, self.hotkey, self.profile, self.both, self.free)
        if state != self.shown:
            if self.sound and self.shown and running != self.shown[0]:
                threading.Thread(target=winsound.Beep, args=(880 if running else 440, 90), daemon=True).start()
            self.shown = state
            self.show(*state)
        if not self.gliding:
            self.glide()
        if self.lines:
            self.output["state"] = "normal"
            if self.output.tag_ranges("hint"):
                self.output.delete("1.0", "end")
            for _ in range(len(self.lines)):
                line = self.lines.popleft()
                if line is None:  # ClearLog()
                    self.output.delete("1.0", "end")
                else:
                    line = str(line).rstrip("\n") + "\n"
                    self.output.insert("end", line, "error" if line.startswith("Error:") else
                                       "warning" if line.startswith("Peringatan:") else "")
            self.output.delete("1.0", "end-500l")
            self.output["state"] = "disabled"
            self.output.see("end")
        self.after(50, self.refresh)

    def close(self):
        """False kalau batal ditutup karena ada editan yang belum disimpan."""
        if self.editor and not self.editor.close():
            return False
        self.store()
        if self.macro:
            self.macro.stop.set()
            self.macro.join(1)
        if self.hidden:
            self.tray(False)
        self.destroy()
        return True


def main():
    instance = k32.CreateMutexW(None, False, "MacroLua")
    if C.get_last_error() in (5, 183):  # sudah berjalan (5: sebagai administrator), jadi munculkan jendelanya saja
        u32.AllowSetForegroundWindow(-1)
        u32.PostMessageW(0xFFFF, SHOW, 0, 0)
        return
    if getattr(sys, "frozen", False):
        with contextlib.suppress(OSError):  # sisa update; kalau masih terkunci, terhapus saat app dibuka lagi
            Path(sys.executable).with_suffix(".old").unlink()
    u32.SetProcessDPIAware()
    app = App()
    app.instance = instance
    app.mainloop()


if __name__ == "__main__":
    main()
