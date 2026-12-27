# Macro Lua

Aplikasi Windows untuk menjalankan macro mouse dan keyboard dari script Lua. Nama fungsinya mengikuti API Lua Logitech G HUB, jadi banyak script G HUB bisa dipakai di mouse merek apa pun.

**[Download MacroLua.exe](https://github.com/Riyadhilll/MacroLua/releases/latest/download/MacroLua.exe)** · Windows 64-bit, tidak perlu install

> [!WARNING]
> Banyak game online melarang macro. Akunmu bisa kena ban. Baca bagian [Risiko](#risiko) sebelum memakai.

## Cara pakai

1. Download dan buka `MacroLua.exe`.
2. Klik **Pilih file .lua**. Kalau belum punya script, coba [`contoh.lua`](contoh.lua), atau buat sendiri lewat **Rekam** atau **Script baru**.
3. Tekan **F8** untuk start, dan F8 lagi untuk stop. F8 juga berfungsi saat aplikasi lain sedang dibuka, dan bisa diganti di **Pengaturan**.

Kalau aplikasi atau game tujuannya berjalan sebagai administrator, jalankan `MacroLua.exe` sebagai administrator juga.

## Fitur

- **Script Lua**: klik, gerakan mouse, scroll, dan tombol keyboard, dengan pemicu dari tombol mouse atau keyboard.
- **Perekam**: klik **Rekam**, lakukan klik, scroll, dan shortcut keyboard seperti biasa, lalu tekan F8. Hasilnya menjadi file `.lua`. Huruf, angka, dan simbol yang diketik tidak direkam, kecuali kamu menyalakannya di **Pengaturan**. Kursor langsung melompat ke titik klik, jadi jalur gerakan mouse tidak ikut direkam.
- **Editor bawaan**: **Script baru** membuat file dari contoh singkat, dan tombol **Edit** membuka script di dalam aplikasi. Simpan dengan Ctrl+S, dan macro yang sedang berjalan langsung memakai isi yang baru.
- **Jitter**: mouse bergetar horizontal dan vertikal selama pemicunya ditahan, 0 sampai 20 px dengan langkah 0,5.
- **Tarik ke bawah**: kursor turun perlahan selama pemicunya ditahan, 0 sampai 20 px per 20 ms dengan langkah 0,1. Untuk angka yang pas, arahkan mouse ke slidernya lalu putar roda mouse, atau pakai tombol panah.
- **Klik otomatis**: 1 sampai 20 klik kiri per detik, selama pemicunya ditahan atau jalan terus.
- **Profil**: script, slider, dan pemicunya tersimpan sebagai satu paket bernama. Pilih dari tombol **Profil** di sebelah Start. Perubahan langsung tersimpan ke profil yang sedang dipakai.
- **Ganti profil otomatis**: pasangkan profil ke sebuah aplikasi, dan profil itu terpilih sendiri saat aplikasinya dibuka.
- **Stop aman**: tombol yang sedang ditahan macro otomatis dilepas saat macro berhenti.
- **Update dari aplikasi**: ada tulisan kecil kalau versi baru tersedia. Klik **Update** untuk memasangnya.

Jitter, Tarik ke bawah, dan Klik otomatis bisa dipakai tanpa file Lua.

### Pengaturan

| Pengaturan | Awalnya |
|---|---|
| Tombol start/stop | F8 |
| Pemicu per profil: klik kiri, atau klik kiri + kanan | Klik kiri |
| Klik otomatis per profil: jalan terus tanpa ditahan | Mati |
| Bunyi saat start dan stop | Nyala |
| Sembunyikan ke system tray saat diminimalkan | Mati |
| Rekam juga ketikan huruf dan angka | Mati |

Profil dan semua pengaturan tersimpan di `%APPDATA%\MacroLua\settings.json`, jadi tidak hilang saat aplikasi ditutup atau di-update.

## Contoh script

Auto click selama tombol samping depan ditahan:

```lua
function OnEvent(event, arg)
  if event == "MOUSE_BUTTON_PRESSED" and arg == 5 then
    while IsMouseButtonPressed(5) do
      PressAndReleaseMouseButton(1)
      Sleep(50)
    end
  end
end
```

### Nomor tombol mouse

Seperti di G HUB, nomor di `OnEvent` berbeda dengan nomor di fungsi lainnya.

| Tombol | `arg` di `OnEvent` | Fungsi seperti `PressMouseButton` |
|---|---|---|
| Kiri | 1 | 1 |
| Kanan | 2 | 3 |
| Tengah | 3 | 2 |
| Samping belakang | 4 | 4 |
| Samping depan | 5 | 5 |

Klik kiri baru masuk ke `OnEvent` setelah script memanggil `EnablePrimaryMouseButtonEvents(true)`.

### Fungsi yang didukung

- **Mouse**: `PressMouseButton`, `ReleaseMouseButton`, `PressAndReleaseMouseButton`, `IsMouseButtonPressed`, `MoveMouseRelative`, `MoveMouseTo`, `MoveMouseWheel`, `GetMousePosition`
- **Keyboard**: `PressKey`, `ReleaseKey`, `PressAndReleaseKey`, `IsModifierPressed`, `IsKeyLockOn`
- **Lainnya**: `Sleep`, `GetRunningTime`, `GetDate`, `OutputLogMessage`, `OutputDebugMessage`, `ClearLog`, `EnablePrimaryMouseButtonEvents`

Event yang tersedia: `MOUSE_BUTTON_PRESSED`, `MOUSE_BUTTON_RELEASED`, `PROFILE_ACTIVATED`, `PROFILE_DEACTIVATED`, serta `KEY_PRESSED` dan `KEY_RELEASED` dengan `arg` nama tombol, misalnya `"f6"`. Dua event terakhir tidak ada di G HUB.

Belum didukung: `PlayMacro`, tombol M, tombol G, dan pengaturan DPI.

## Risiko

- **Ban di game online.** Jitter, tarikan ke bawah, dan auto click termasuk hal yang dicari anti-cheat. Aplikasi ini tidak menyembunyikan diri dari anti-cheat. Cek aturan game-nya, dan risikonya kamu tanggung sendiri.
- **Script dari orang lain.** Script tidak bisa membuka file atau internet secara langsung, tetapi bisa menekan tombol dan mengklik apa saja atas namamu. Baca isinya dulu, dan jangan jalankan script yang tidak kamu pahami.
- **Password ikut terekam kalau rekam ketikan dinyalakan.** Awalnya pengaturan ini mati. Kalau dinyalakan, semua tombol yang kamu tekan selama merekam ditulis ke file `.lua`. Jangan ketik password, dan periksa isinya sebelum membagikan file itu.
- **Peringatan Windows atau antivirus.** Exe ini belum bertanda tangan digital, jadi Windows bisa menampilkan "Windows protected your PC". Download hanya dari halaman [Releases](https://github.com/Riyadhilll/MacroLua/releases) repo ini. Kalau ragu, jalankan dari kode sumbernya.
- **Masih dikembangkan.** Bisa ada bug. Kalau macro tidak terkendali, tekan tombol start/stop (awalnya **F8**).

### Privasi

Selama terbuka, aplikasi membaca tombol mouse dan keyboard untuk mengenali tombol start/stop dan pemicu macro. Tombol yang ditekan hanya disimpan saat kamu memakai **Rekam** (tanpa ketikan huruf dan angka, kecuali kamu menyalakannya), ke file yang kamu pilih sendiri, dan tidak dikirim ke mana pun. Kalau ganti profil otomatis dipakai, aplikasi juga membaca nama aplikasi yang sedang aktif. Aplikasi hanya terhubung ke GitHub, untuk mengecek dan mengunduh versi baru.

## Menjalankan dari kode sumber

Butuh Windows 64-bit dan Python 3.11 atau lebih baru.

```
pip install lupa
python macro.py
```

## Lapor bug

Buat laporan di [Issues](https://github.com/Riyadhilll/MacroLua/issues). Sertakan versi aplikasi (ada di judul jendela), isi script, dan pesan error di log.

---

Proyek ini tidak berafiliasi dengan Logitech.
