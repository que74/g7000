# G7000
Emulator of the Philips Videopac G7000 (Magnavox Odyssey²) and the Videopac+ G7400,
written in Python with a Tkinter GUI.

It started as a Java program; the Java sources were replaced by this Python port
(they are still in the git history, up to commit d8aeecc).

The emulator lives in `python/g7000/` (Python 3.8+, only the standard library incl. Tkinter).
Current version: 1.0 (`python3 -m g7000 --version`, or menu "Hilfe → Version").

-) clone the project
   git clone https://github.com/wagesreiterb/g7000
-) put the BIOS (`o2rom.bin`) into `python/bios/` and the game ROMs into `python/roms/` (or pass the paths);
   they are copyrighted and not part of the repository
   $ md5sum o2rom.bin
   562d5ebf9e030a40d6fabfc2f33139fd  o2rom.bin
-) start it from the `python` directory:
   cd python
   python3 -m g7000                                   # bios/o2rom.bin + roms/new_pong.bin
   python3 -m g7000 --bios PATH/o2rom.bin --rom PATH/game.bin
   python3 -m g7000 --headless 500                    # speed test without window
   python3 -m g7000 --trace                           # print every instruction (slow)

Controls: left joystick = arrow keys + left Ctrl (fire), right joystick = Home/PgUp/End/PgDn + right Ctrl,
keyboard = PC keys (Yes = Y/F10, No = N/F11, Clr = Backspace/Delete/F12, Enter = Return),
Gamepads (Linux, /dev/input/js*, no extra packages): the first gamepad is the left joystick, the second
the right one; D-pad or left stick = direction, every button except Select/Start/Home = fire. They can be
plugged in while running. `python3 -m g7000 --gamepad-test` shows what a gamepad reports.
F5 = reset, F9 = pause. "Konsole → Controller tauschen" swaps the two joysticks (arrow keys then drive the right one).
A different ROM can also be loaded via the menu "Datei → ROM laden", a different BIOS via the menu "BIOS" (lists the files in `python/bios/`, or "Andere Datei …")
(the game is restarted with it). The status bar shows the console model and the BIOS and ROM in use.
Videopac+ G7400: with the G7400 BIOS (recognised by its MD5) the additional Thomson EF9340/41
character chip and the 8243 port expander (colour mix of both video chips) are emulated, ported from
MAME's ef9340_1.cpp (BSD-3-Clause). Not emulated: collisions between the EF9340 picture and the 8245.
The 8048 event counter (STRT CNT, one count per scanline on T1) is emulated; G7400 games use it for raster effects.

Special cartridges: Videopac 31 (Musician) and 40 (4 in 1 Row / 4 en 1 Ligne) are recognised by their CRC32. Their program ROM is not bank switched; the game reads its data from the 4 KB ROM over the bus while P11 is high (as MAME's `o2_4in1`).

High scores: for K.C. Munchkin (`kcmunch.bin`, recognised by its CRC32) the record and the name of its holder are written to `python/saves/kcmunch.json` whenever they change, and put back into the game after the next start (as soon as the game number has been chosen). The console itself forgets them at power-off. Other games can be added in `g7000/hiscore.py` once their RAM layout is known.

The window starts in 2x size (1280×960); "Ansicht" switches to 640×480 or 960×720.
Sound: the 24 bit shift register of the VDC ($A7-$AA) is emulated. The audio is played through
pacat, pw-cat or aplay (Linux; on Ubuntu these are normally installed). Without one of them the
emulator runs silently. Sound can be switched off with "Konsole → Ton" or --no-sound.
The emulator implements the collision register $A2 (sprites, grid, characters),
based on "Odyssey 2 Technical Specs" by Daniel Boris.
