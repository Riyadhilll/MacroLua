# macro.py: jalankan script Lua gaya Logitech G HUB di mouse apa pun
# Windows 64-bit, Python 3.11+  |  pip install lupa  |  python macro.py
import collections, contextlib, ctypes as C, hashlib, json, math, os, queue, struct, subprocess, sys, threading, time
import tkinter as tk, zlib
from ctypes import wintypes as W
from pathlib import Path
from tkinter import filedialog, messagebox, ttk
from urllib.request import urlopen
from lupa.lua51 import LuaRuntime

# Dua baris ini diisi otomatis oleh .github/workflows/release.yml, jangan diubah manual
REPO = ""
VERSION = 0

HOTKEY = "f8"  # start/stop dari mana saja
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

u32 = C.WinDLL("user32", use_last_error=True)
u32.mouse_event.argtypes = [W.DWORD, C.c_long, C.c_long, C.c_long, C.c_size_t]
u32.keybd_event.argtypes = [C.c_ubyte, C.c_ubyte, W.DWORD, C.c_size_t]
u32.GetAsyncKeyState.restype = u32.GetKeyState.restype = C.c_short
u32.CreateWindowExW.restype = W.HWND
u32.CreateWindowExW.argtypes = [W.DWORD, W.LPCWSTR, W.LPCWSTR, W.DWORD] + [C.c_int] * 4 + [W.HWND] + [C.c_void_p] * 3
u32.GetRawInputData.argtypes = [W.LPARAM, W.UINT, C.c_void_p, C.POINTER(W.UINT), W.UINT]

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


def deny(*_):
    raise AttributeError("akses ditolak")


def vk(key):
    name = SCAN.get(key) if isinstance(key, (int, float)) else str(key).lower()
    if name not in VK:
        raise ValueError(f"tombol keyboard tidak dikenal: {key}")
    return VK[name]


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

    def position(self):
        p = W.POINT()
        u32.GetCursorPos(C.byref(p))
        return tuple(round(v * 65535 / (u32.GetSystemMetrics(i) - 1)) for i, v in enumerate((p.x, p.y)))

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
            GetMousePosition=self.position,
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
            if source.startswith("\x1b"):
                raise ValueError("file ini bytecode, bukan teks Lua")
            lua = LuaRuntime(unpack_returned_tuples=True, register_eval=False, register_builtins=False,
                             attribute_filter=deny)
            for key, fn in self.api().items():
                lua.globals()[key] = fn
            lua.execute(PRELUDE, self.check)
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


class RawDevice(C.Structure):
    _fields_ = [("page", W.USHORT), ("usage", W.USHORT), ("flags", W.DWORD), ("hwnd", W.HWND)]


def listen(app):
    """Baca input fisik lewat Raw Input: tidak menahan kursor, dan klik dari macro bisa dibedakan."""
    hwnd = u32.CreateWindowExW(0, "STATIC", None, 0, 0, 0, 0, 0, W.HWND(-3), None, None, None)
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
    if KEY_NAME[code] == HOTKEY:
        if down:
            app.toggle()
    elif app.macro and app.macro.is_alive():
        app.macro.events.put(("KEY_PRESSED" if down else "KEY_RELEASED", KEY_NAME[code], "kb"))


def shake(app):
    """Jitter dan tarikan ke bawah, selama macro berjalan dan klik kiri ditahan. Satu putaran = 20 ms."""
    side = 1  # berganti tiap putaran, jadi getarannya membentuk X: horizontal dan vertikal sekaligus
    while True:
        time.sleep(0.01)
        jitter, pull = app.jitter, app.pull
        if (jitter or pull) and 1 in mouse_down and app.running():
            u32.mouse_event(0x0001, side * jitter, pull // 2 - jitter, 0, 0)
            time.sleep(0.01)
            u32.mouse_event(0x0001, -side * jitter, pull - pull // 2 + jitter, 0, 0)
            side = -side


def latest():
    with urlopen(f"https://api.github.com/repos/{REPO}/releases/latest", timeout=15) as reply:
        release = json.load(reply)
    return int(release["tag_name"][1:]), release


def watch(app):
    """Cek versi baru saat dibuka, lalu tiap jam. Kalau gagal (misalnya offline), coba lagi di cek berikutnya."""
    while REPO:
        with contextlib.suppress(Exception):
            app.newest = latest()[0]
        time.sleep(3600)


def update(app):
    """Unduh rilis terbaru lalu tukar exe ini. Exe yang sedang jalan tidak bisa ditimpa, tapi bisa diganti nama."""
    log, exe = app.lines.append, Path(sys.executable)
    try:
        if not REPO or not getattr(sys, "frozen", False):  # tanpa cek ini, python.exe yang akan tertukar
            return log("Tombol Update aktif di MacroLua.exe yang diunduh dari halaman Releases GitHub.")
        newest, release = latest()
        if newest <= VERSION:
            return log(f"Sudah versi terbaru (v{VERSION}).")
        asset = next(a for a in release["assets"] if a["name"] == "MacroLua.exe")
        log(f"Mengunduh v{newest}, app akan terbuka ulang sendiri.")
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


# Tema: "lua" berarti bulan. Sabit = macro diam, purnama = macro berjalan, jadi status terbaca sekilas.
NIGHT, DEEP, RAISED = "#171B26", "#10131B", "#2B3142"  # latar, latar log, tombol biasa
TEXT, MUTED, MOON, ERROR = "#ECE8DD", "#A0A6B6", "#F3D488", "#FF9A8A"
CRATERS = ((-0.3, -0.35, 0.2), (0.35, 0.05, 0.27), (-0.2, 0.45, 0.14))  # x, y, radius (radius bulan = 1)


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


def moon(size, t):
    """t = 0 sabit, t = 1 purnama."""
    r, dark, light = size / 2, rgb(RAISED), mix(rgb(MUTED), rgb(MOON), t)
    crater_color = mix(light, dark, 0.2 * t)

    def paint(x, y):
        x, y = x / r - 1, y / r - 1
        alpha = cover((math.hypot(x, y) - 1) * r + 0.5)
        if not alpha:
            return 0, 0, 0, 0
        lit = cover((1 - math.hypot(x + 0.4 + 1.65 * t, y)) * r)
        crater = max(cover((math.hypot(x - a, y - b) - k) * r) for a, b, k in CRATERS)
        return *mix(dark, mix(light, crater_color, crater), lit), round(255 * alpha)
    return image(size, size, paint)


class Button(tk.Canvas):
    """Tombol bersudut halus: tk.Button di Windows selalu kotak."""

    def __init__(self, parent, width, command):
        super().__init__(parent, width=width, height="30p", bg=NIGHT, highlightthickness=0, cursor="hand2", takefocus=1)
        self.command, self.color, self.faces = command, RAISED, {}
        self.hover = self.pressed = self.focused = False
        self.size = self.winfo_reqwidth(), self.winfo_reqheight()
        self.face = self.create_image(0, 0, anchor="nw")
        self.label = self.create_text(self.size[0] / 2, self.size[1] / 2, font=("Segoe UI Semibold", 10))
        for event, state in (("<Enter>", {"hover": True}), ("<Leave>", {"hover": False}),
                             ("<FocusIn>", {"focused": True}), ("<FocusOut>", {"focused": False}),
                             ("<ButtonPress-1>", {"pressed": True})):
            self.bind(event, lambda _, state=state: self.draw(**state))
        self.bind("<ButtonRelease-1>", self.release)
        self.bind("<space>", lambda _: self.command())
        self.bind("<Return>", lambda _: self.command())

    def release(self, event):
        self.draw(pressed=False)
        if 0 <= event.x < self.size[0] and 0 <= event.y < self.size[1]:
            self.command()

    def show(self, text, color):
        self.itemconfigure(self.label, text=text, fill=TEXT if color == RAISED else DEEP)
        self.draw(color=color)

    def draw(self, **state):
        self.__dict__.update(state)
        key = self.color, self.hover, self.pressed, self.focused
        if key not in self.faces:
            self.faces[key] = self.paint_face()
        self.itemconfigure(self.face, image=self.faces[key])

    def paint_face(self):
        (w, h), unit = self.size, self.winfo_fpixels("0.75p")  # 1 unit = 1 piksel di layar 100%
        fill, ring = rgb(self.color), rgb(TEXT)
        if self.pressed or self.hover:
            fill = mix(fill, (0, 0, 0) if self.pressed else (255, 255, 255), 0.14)

        def edge(x, y, inset, radius):  # jarak ke tepi persegi bersudut bulat
            dx, dy = abs(x - w / 2) - w / 2 + inset + radius, abs(y - h / 2) - h / 2 + inset + radius
            return math.hypot(max(dx, 0), max(dy, 0)) + min(max(dx, dy), 0) - radius

        def paint(x, y):
            body = cover(edge(x, y, 3 * unit, 7 * unit))
            if body or not self.focused:
                return *fill, round(255 * body)
            return *ring, round(255 * cover(abs(edge(x, y, unit, 9 * unit)) - unit * 0.75))
        return image(w, h, paint)


def dark_title(window):
    window.update_idletasks()
    # 20 = DWMWA_USE_IMMERSIVE_DARK_MODE; Windows lama mengabaikannya
    C.WinDLL("dwmapi").DwmSetWindowAttribute(W.HWND(int(window.wm_frame(), 16)), 20, C.byref(C.c_int(1)), 4)


class Editor(tk.Toplevel):
    def __init__(self, app, path):
        raw = Path(path).read_bytes()  # sebelum jendela dibuat, supaya gagal baca tidak menyisakan jendela kosong
        try:
            self.encoding, text = "utf-8", raw.decode("utf-8-sig")
        except UnicodeDecodeError:
            self.encoding, text = "latin-1", raw.decode("latin-1")  # semua byte asli tetap utuh saat disimpan lagi
        self.newline = "\r\n" if b"\r\n" in raw else "\n"
        super().__init__(app, bg=NIGHT)
        self.withdraw()
        self.app, self.path = app, path
        self.title(Path(path).name)
        px = self.winfo_pixels
        self.geometry(f"{px('480p')}x{px('420p')}")
        self.minsize(px("300p"), px("200p"))
        bar = tk.Frame(self, bg=NIGHT, padx="12p", pady="10p")
        bar.pack(fill="x")
        self.save_button = Button(bar, "120p", self.save)
        self.save_button.pack(side="left")
        self.line = tk.Label(bar, bg=NIGHT, fg=MUTED, font=("Segoe UI", 10))
        self.line.pack(side="right")
        self.text = tk.Text(self, bg=DEEP, fg=TEXT, insertbackground=TEXT, font=("Consolas", 11), bd=0, padx="12p",
                            pady="10p", highlightthickness=0, selectbackground=MUTED, selectforeground=DEEP,
                            undo=True, wrap="none")
        scroll = ttk.Scrollbar(self, command=self.text.yview)
        scroll.pack(side="right", fill="y")
        self.text.pack(fill="both", expand=True)
        self.text.insert("1.0", text.replace("\r\n", "\n"))
        self.text.mark_set("insert", "1.0")
        self.text.edit_reset()
        self.text.edit_modified(False)
        self.text.configure(yscrollcommand=scroll.set)
        self.text.bind("<<Modified>>", lambda _: self.show())
        for event in ("<KeyRelease>", "<ButtonRelease-1>"):
            self.text.bind(event, lambda _: self.show_line())
        for event in ("<Control-s>", "<Control-S>"):
            self.bind(event, lambda _: self.save())
        self.protocol("WM_DELETE_WINDOW", self.close)
        self.show()
        self.show_line()
        dark_title(self)
        self.deiconify()
        self.text.focus_set()

    def show(self):
        changed = self.text.edit_modified()
        self.save_button.show("Simpan (Ctrl+S)" if changed else "Tersimpan", MOON if changed else RAISED)

    def show_line(self):  # pesan error Lua menyebut nomor baris
        self.line["text"] = f"Baris {self.text.index('insert').split('.')[0]}"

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


class App(tk.Tk):
    def __init__(self):
        super().__init__()
        self.withdraw()  # ditampilkan setelah title bar gelap terpasang, supaya tidak berkedip putih
        self.path = self.macro = self.shown = self.editor = None
        self.jitter = self.pull = 0  # piksel per putaran shake()
        self.updating = self.restart = False
        self.newest = VERSION
        self.lines = collections.deque(maxlen=300)
        self.title(f"Macro Lua v{VERSION}" if VERSION else "Macro Lua")
        self.configure(bg=NIGHT)
        px = self.winfo_pixels  # ukuran dalam poin ("18p") ikut membesar di layar 125%, 150%, dst.
        self.geometry(f"{px('420p')}x{px('350p')}")
        self.minsize(px("390p"), px("270p"))
        self.moons, self.phase = [moon(px("48p"), t / 4) for t in range(5)], 0
        self.iconphoto(True, self.moons[-1])

        top = tk.Frame(self, bg=NIGHT, padx="18p", pady="18p")
        top.pack(fill="x")
        top.columnconfigure(1, weight=1)
        self.moon = tk.Label(top, bg=NIGHT, image=self.moons[0])
        self.moon.grid(rowspan=2, padx=(0, "14p"))
        self.headline = tk.Label(top, bg=NIGHT, fg=TEXT, font=("Segoe UI Semibold", 17), anchor="w")
        self.headline.grid(row=0, column=1, sticky="sew")
        self.detail = tk.Label(top, bg=NIGHT, fg=MUTED, font=("Segoe UI", 10), anchor="w")
        self.detail.grid(row=1, column=1, sticky="new")
        self.update_button = Button(top, "75p", self.start_update)
        self.update_button.grid(row=0, column=2)
        self.notice = tk.Label(top, bg=NIGHT, fg=MOON, font=("Segoe UI", 9))
        self.notice.grid(row=1, column=2, sticky="n")
        bar = tk.Frame(top, bg=NIGHT)
        bar.grid(row=2, columnspan=3, sticky="w", pady=("14p", 0))
        self.main_button = Button(bar, "120p", lambda: self.toggle() if self.ready() or self.running()
                                  else self.choose())
        self.main_button.pack(side="left")
        self.file_button = Button(bar, "90p", self.choose)
        self.edit_button = Button(bar, "75p", self.edit)
        self.edit_button.show("Edit", RAISED)
        knobs = tk.Frame(top, bg=NIGHT)
        knobs.grid(row=3, columnspan=3, sticky="w", pady=("12p", 0))
        for row, (name, label) in enumerate((("jitter", "Jitter"), ("pull", "Tarik ke bawah"))):
            amount = tk.Label(knobs, text="Mati", bg=NIGHT, fg=MUTED, font=("Segoe UI", 10))
            tk.Label(knobs, text=label, bg=NIGHT, fg=TEXT, font=("Segoe UI", 10)).grid(row=row, sticky="w", pady="2p")
            ttk.Scale(knobs, from_=0, to=20, length=px("135p"), command=lambda value, name=name, amount=amount:
                      self.set_amount(name, amount, value)).grid(row=row, column=1, padx="10p")
            amount.grid(row=row, column=2, sticky="w")

        style = ttk.Style(self)
        style.theme_use("clam")  # scrollbar bawaan Windows tidak bisa digelapkan
        style.layout("Vertical.TScrollbar", [("Vertical.Scrollbar.trough", {"sticky": "ns", "children": [
            ("Vertical.Scrollbar.thumb", {"expand": True, "sticky": "nswe"})]})])
        style.configure("Vertical.TScrollbar", gripcount=0, troughcolor=DEEP, bordercolor=DEEP, background=RAISED,
                        lightcolor=RAISED, darkcolor=RAISED)
        hidden = [("disabled", DEEP)]  # "disabled" = semua isi log sudah terlihat
        style.map("Vertical.TScrollbar", background=hidden, lightcolor=hidden, darkcolor=hidden)
        style.configure("Horizontal.TScale", troughcolor=DEEP, bordercolor=DEEP, background=MUTED,
                        lightcolor=MUTED, darkcolor=MUTED)
        lit = [("focus", MOON), ("active", TEXT)]
        style.map("Horizontal.TScale", background=lit, lightcolor=lit, darkcolor=lit)
        log = tk.Frame(self, bg=DEEP)
        log.pack(fill="both", expand=True)
        self.output = tk.Text(log, height=1, bg=DEEP, fg=TEXT, font=("Consolas", 10), bd=0, padx="18p", pady="12p",
                              spacing3="2p", highlightthickness=1, highlightbackground=DEEP, highlightcolor=MUTED,
                              selectbackground=MUTED, selectforeground=DEEP)
        scroll = ttk.Scrollbar(log, command=self.output.yview)
        scroll.pack(side="right", fill="y")
        self.output.pack(fill="both", expand=True)
        self.output.tag_configure("error", foreground=ERROR)
        self.output.tag_configure("hint", foreground=MUTED)
        self.output.insert("end", "Pesan dari script muncul di sini.\n"
                                  "Jitter dan tarikan bekerja selama klik kiri ditahan.", "hint")
        self.output.configure(state="disabled", yscrollcommand=scroll.set)

        self.protocol("WM_DELETE_WINDOW", self.close)
        self.refresh()
        dark_title(self)
        self.deiconify()
        threading.Thread(target=listen, args=(self,), daemon=True).start()
        threading.Thread(target=shake, args=(self,), daemon=True).start()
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

    def reload(self, path):  # script yang sedang berjalan langsung memakai isi yang baru disimpan
        if self.running() and self.macro.path == self.path == path:
            self.macro.stop.set()
            self.macro.join(1)
            self.toggle()

    def ready(self):
        return bool(self.path or self.jitter or self.pull)

    def set_amount(self, name, label, value):
        size = round(float(value))
        setattr(self, name, size)
        label["text"] = f"{size} px" if size else "Mati"

    def start_update(self):
        if not self.updating:
            self.updating = True
            threading.Thread(target=update, args=(self,), daemon=True).start()

    def choose(self):
        path = filedialog.askopenfilename(filetypes=[("Script Lua", "*.lua")])
        if path:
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
            self.lines.append("Pilih file .lua atau geser jitter/tarikan dulu.")

    def show(self, running, path, failed, ready, updating, newest):
        self.update_button.show("Tunggu…" if updating else "Update", RAISED)
        self.notice["text"] = f"v{newest} tersedia" if newest > VERSION else ""
        if running or ready:
            name = Path(path).name if path else "Tanpa script"
            self.headline["text"] = ("Macro berjalan" if running else
                                     "Berhenti karena error" if failed else "Siap dijalankan")
            self.detail["text"] = name if len(name) <= 40 else f"{name[:24]}…{name[-14:]}"
            self.main_button.show(f"{'Stop' if running else 'Start'} ({HOTKEY.upper()})", TEXT if running else MOON)
            self.file_button.show("Ganti file" if self.path else "Pilih .lua", RAISED)
            self.file_button.pack(side="left", padx="6p")
            if self.path:
                self.edit_button.pack(side="left")
        else:
            self.file_button.pack_forget()
            self.headline["text"], self.detail["text"] = "Pilih script Lua", "Belum ada file yang dipilih"
            self.main_button.show("Pilih file .lua", MOON)

    def refresh(self):
        if self.restart:
            self.restart = False
            if self.close():
                # tanpa variabel ini, PyInstaller mengira exe baru adalah proses anak dari exe lama
                subprocess.Popen([sys.executable], env=os.environ | {"PYINSTALLER_RESET_ENVIRONMENT": "1"})
                return
            self.lines.append("Versi baru dipakai saat app dibuka lagi.")
        macro = self.macro
        running = self.running()
        state = (running, macro.path if running else self.path,
                 bool(macro and macro.failed and macro.path == self.path), self.ready(), self.updating,
                 self.newest)
        if state != self.shown:
            self.shown = state
            self.show(*state)
        goal = len(self.moons) - 1 if running else 0
        if self.phase != goal:
            self.phase += 1 if goal > self.phase else -1
            self.moon["image"] = self.moons[self.phase]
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
                    self.output.insert("end", line, "error" if line.startswith("Error:") else "")
            self.output.delete("1.0", "end-500l")
            self.output["state"] = "disabled"
            self.output.see("end")
        self.after(50, self.refresh)

    def close(self):
        """False kalau batal ditutup karena ada editan yang belum disimpan."""
        if self.editor and not self.editor.close():
            return False
        if self.macro:
            self.macro.stop.set()
            self.macro.join(1)
        self.destroy()
        return True


if __name__ == "__main__":
    if getattr(sys, "frozen", False):
        with contextlib.suppress(OSError):  # sisa update; kalau masih terkunci, terhapus saat app dibuka lagi
            Path(sys.executable).with_suffix(".old").unlink()
    u32.SetProcessDPIAware()
    App().mainloop()
