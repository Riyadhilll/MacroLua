-- Nama: Klik cepat tombol samping
-- Oleh: Macro Lua
-- Deskripsi: Tahan tombol samping depan untuk klik beruntun, tombol samping belakang untuk klik dua kali.

-- Tahan tombol samping depan (5) = auto click kiri
-- Tombol samping belakang (4)     = double click
-- F6                              = tekan Ctrl+C

function OnEvent(event, arg)
  if event == "MOUSE_BUTTON_PRESSED" and arg == 5 then
    while IsMouseButtonPressed(5) do
      PressMouseButton(1)
      Sleep(math.random(20, 30))
      ReleaseMouseButton(1)
      Sleep(math.random(40, 60))
    end

  elseif event == "MOUSE_BUTTON_PRESSED" and arg == 4 then
    PressAndReleaseMouseButton(1)
    Sleep(50)
    PressAndReleaseMouseButton(1)

  elseif event == "KEY_PRESSED" and arg == "f6" then
    PressKey("lctrl", "c")
    Sleep(20)
    ReleaseKey("c", "lctrl")
    OutputLogMessage("Ctrl+C ditekan di %d ms\n", GetRunningTime())
  end
end
