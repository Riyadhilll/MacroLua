# Tes otomatis, dijalankan GitHub sebelum setiap rilis.
#   python tes.py                     mesin script, pengaturan, dan jendela
#   python tes.py dist/MacroLua.exe   exe hasil build benar-benar bisa terbuka
import ctypes as C, json, os, subprocess, sys, tempfile, time
from pathlib import Path

TEMP = Path(tempfile.mkdtemp())
os.environ["APPDATA"] = str(TEMP)  # jangan sentuh pengaturan asli
import macro as m

failures = []


def check(name, ok, info=""):
    if not ok:
        failures.append(name)
        print("GAGAL:", name, info)


class Input:
    """user32 yang mencatat klik, gerakan, dan ketikan, tanpa benar-benar mengirimnya."""
    real, sent = m.u32, []

    def __getattr__(self, name):
        return getattr(self.real, name)

    def mouse_event(self, *args):
        self.sent.append(args)

    def keybd_event(self, *args):
        self.sent.append(args)


def run(source, act=lambda app: None, wait=0.3):
    """Jalankan script, lakukan act, lalu stop. Hasilnya (log, gagal)."""
    path, log = TEMP / "x.lua", []
    path.write_text(source, "utf-8")
    macro = m.Macro(str(path), log.append)
    app = type("App", (), dict(macro=macro, capturing=False, hotkey="f8"))
    macro.start()
    macro.join(wait)
    act(app)
    macro.join(0.1)
    macro.stop.set()
    macro.join(2)
    check(f"bisa di-stop: {source[:40]}", not macro.is_alive())
    return [str(line).strip() for line in log[1:-1]], macro.failed


def test_checker():
    for source, expected in {
        "x = = 1": (1, "'=' tidak pada tempatnya", True),
        "if a then\n b=1\n": (3, "kurang 'end' untuk menutup 'if' di baris 1", True),
        "print(1": (1, "kurang ')' di akhir script", True),
        "\x1bLua": (1, "file ini bytecode, bukan teks Lua", True),
        "function OnEvent()\n Slep(10)\nend": (2, "fungsi Slep tidak dikenal atau belum didukung", False),
        "x = 'Slep(1)' -- Slep(1)\nlocal function a() end a() string.rep('a', 2)": None,
        m.TEMPLATE: None,
        Path(__file__).with_name("contoh.lua").read_text("utf-8"): None,
    }.items():
        check(f"cek error: {source[:30]!r}", m.problem(source) == expected, m.problem(source))


def test_script():
    for source in ("while true do end", "while true do pcall(Sleep, 5) end", "Sleep(100000)",
                   "coroutine.wrap(function() while true do end end)()"):
        run(source)
    Input.sent.clear()
    run('PressMouseButton(1) PressKey("w") Sleep(100000)')
    check("tombol dilepas saat stop", len(Input.sent) == 4, Input.sent)
    for source, expected in {
        "\nPressMouseButton(6)": "Error: x.lua:2: nomor tombol mouse harus 1-5, bukan 6",
        '\n\nPressKey("zz")': "Error: x.lua:3: tombol keyboard tidak dikenal: zz",
        'x = 1\nOutputLogMessage("%d", "a")':
            "Error: x.lua:2: OutputLogMessage: bad argument #2 to format (number expected, got string)",
        '\nGetDate("%Q")': "Error: x.lua:2: format tanggal tidak dikenal: %Q",
        '\nos.date("%")': "Error: x.lua:2: format tanggal tidak dikenal: %",
        "local t = {} while true do t[#t + 1] = {1, 2, 3} end":
            "Error: script memakai memori lebih dari 256 MB",
    }.items():
        log, failed = run(source, wait=20)
        check(f"pesan error: {source.strip()[:30]}", failed and log == [expected], log)
    for source, expected in {
        'OutputLogMessage("%d %s%%", 3.7, "x")': "3 x%",
        'OutputLogMessage("%d %d", select("#", GetMousePosition()), select("#", GetMKeyState()))': "2 1",
        'OutputLogMessage("%s", tostring(pcall(PressKey, "zz")))': "false",
        'SetMKeyState(3) OutputLogMessage("%d", GetMKeyState())': "3",
        'OutputLogMessage("%s", type(os.date("*t").year) .. #GetDate("!%Y-%m-%d", 0))': "number10",
    }.items():
        log, failed = run(source)
        check(f"hasil: {source[:40]}", log == [expected] and not failed, log)
    for letter in "aAbBcCdDeFgGhHIjmMnpRrStTuUVwWxXyYzZ%":  # format yang tidak didukung Windows akan menutup tes ini
        log, failed = run(f'OutputLogMessage("%s", GetDate("%{letter}"))')
        check(f"GetDate %{letter}", not failed, log)
    for code in ('os.execute("x")', 'io.open("x")', 'require("os")', 'python.eval("1")', 'loadstring("x")()',
                 "return Sleep.__globals__", "return GetMousePosition.__globals__"):
        check(f"tertutup untuk script: {code}", run(code)[1])


def test_events():
    def act(app):
        m.on_mouse(app, 0x10)
        m.on_key(app, 0x57, True, True)
        m.on_key(app, 0x57, False, True)
    show = 'OutputLogMessage("%s %s", event, tostring(arg))'
    log, _ = run(f"function OnEvent(event, arg) {show} end", act)
    check("script G HUB tidak menerima keyboard", log == ["PROFILE_ACTIVATED 0", "MOUSE_BUTTON_PRESSED 3",
                                                         "PROFILE_DEACTIVATED 0"], log)
    log, _ = run(f'function OnEvent(event, arg) if event == "KEY_PRESSED" then {show} end end', act)
    check("script yang memakai keyboard menerimanya", log == ["KEY_PRESSED w"], log)
    m.mouse_down.clear()


def test_settings():
    m.SETTINGS.parent.mkdir(parents=True, exist_ok=True)
    fresh = m.DEFAULTS | {"profiles": {"Utama": m.PROFILE}}
    check("tanpa file", m.load_settings() == fresh | {"unread": False})
    m.SETTINGS.write_text("{rusak")
    check("file rusak", m.load_settings() == fresh | {"unread": True})
    saved = dict(path="Z:\\belum-ada.lua", jitter=2.5, pull="x", hotkey="mouse 4", rules={"game.exe": "C:\\lain.lua"})
    m.SETTINGS.write_text(json.dumps(saved))
    values = m.load_settings()
    check("script yang belum terpasang tidak dilupakan", values["path"] == saved["path"], values)
    check("isi pengaturan", (values["jitter"], values["pull"], values["hotkey"]) == (2.5, 0, "mouse 4"), values)
    check("aturan versi lama dipindahkan", values["rules"] == {"game.exe": "game"}, values)
    read, tries = Path.read_text, []

    def locked(path, *args):
        tries.append(path)
        if len(tries) <= limit:
            raise PermissionError(13, "terkunci")
        return read(path, *args)
    Path.read_text = locked
    limit = 3
    check("terkunci sebentar", m.load_settings()["jitter"] == 2.5)
    tries.clear()
    limit = 99
    check("terkunci terus", m.load_settings()["unread"])
    Path.read_text = read


def test_window():
    def wait(seconds):
        end = time.perf_counter() + seconds
        while time.perf_counter() < end:
            app.update()
            time.sleep(0.01)

    script = TEMP / "x.lua"
    script.write_text("function OnEvent() end", "utf-8")
    work, game = m.PROFILE | dict(path=str(script), jitter=2), m.PROFILE | dict(path="game.lua", pull=9)
    m.SETTINGS.write_text(json.dumps(work | dict(profile="Kerja", profiles={"Kerja": work, "Game": game}, sound=False)))
    app = m.App()
    wait(1)

    class Ask:  # profil berganti sendiri selama namanya ditanyakan
        def __init__(self, *_):
            app.use("Game")
            self.answer = "Kantor"
    real, m.Ask = m.Ask, Ask
    app.rename_profile()
    m.Ask = real
    app.store()
    check("ganti nama tidak menimpa profil", app.profiles == {"Kantor": work, "Game": game}, app.profiles)
    app.use("Kantor")

    replace = Path.replace

    def locked(*_):
        raise PermissionError(13, "terkunci")
    Path.replace, app.hotkey = locked, "f7"
    wait(1.2)
    Path.replace = replace
    check("gagal menyimpan dilaporkan sekali", app.output.get("1.0", "end").count("gagal disimpan") == 1)
    app.store()
    check("penyimpanan dicoba lagi", json.loads(m.SETTINGS.read_text())["hotkey"] == "f7")

    m.SETTINGS.write_text("isi lama")
    app.unread, app.hotkey = True, "f8"
    app.store()
    check("isi lama yang tidak terbaca disisihkan", m.SETTINGS.with_suffix(".bak").read_text() == "isi lama")

    app.open_settings()
    wait(0.3)
    for name, expected in (("f9", "f9"), ("alt", "f9"), ("mouse 5", "mouse 5")):
        app.settings.capture()
        m.is_hotkey(app, name, True)
        check(f"tombol start/stop: {name}", app.hotkey == expected and not app.capturing, app.hotkey)
    app.settings.capture()
    app.settings.event_generate("<FocusOut>")
    check("batal saat jendela ditinggalkan", not app.capturing)
    app.settings.close()

    app.path = str(script)
    app.edit()
    wait(0.8)
    app.editor.text.insert("end", "\nSlep(1)")
    wait(1)
    status = app.editor.status["text"]
    check("editor menandai error", status.startswith("Baris 2: fungsi Slep"), status)
    app.editor.text.edit_modified(False)
    app.editor.close()

    app.toggle()
    wait(0.5)
    check("start", app.running())
    over, app.jitter, app.pull = m.over_app, 0, 5
    m.mouse_down.add(1)
    for above, moves in ((True, False), (False, True)):
        m.over_app = lambda: above
        time.sleep(0.05)
        Input.sent.clear()
        time.sleep(0.3)
        check(f"tarikan di {'atas app' if above else 'luar app'}", bool(Input.sent) == moves, len(Input.sent))
    m.mouse_down.clear()
    m.over_app = over
    app.toggle()
    wait(0.8)
    check("stop", not app.running())
    check("ditutup", app.close())


def test_exe(path):
    """App harus menampilkan jendelanya. Kalau gagal terbuka, pengguna juga tidak bisa memakai tombol Update."""
    process = subprocess.Popen([path])
    find = C.WinDLL("user32").FindWindowW
    for _ in range(120):
        window = find("TkTopLevel", f"Macro Lua v{m.VERSION}")
        if window or process.poll() is not None:
            break
        time.sleep(0.5)
    check("exe terbuka", bool(window))
    subprocess.run(["taskkill", "/f", "/t", "/pid", str(process.pid)], capture_output=True)


if sys.argv[1:]:
    test_exe(sys.argv[1])
else:
    m.REPO, m.u32 = "", Input()
    for test in (test_checker, test_script, test_events, test_settings, test_window):
        test()
print("GAGAL" if failures else "Semua tes lolos.")
sys.stdout.flush()
os._exit(bool(failures))  # thread app tidak perlu ditunggu
