"""Tkinter GUI (replaces Chase.java and Panel.java)."""

import os
import time
import tkinter as tk
from tkinter import filedialog, messagebox

from . import BIOS_DIR, ROM_DIR, SAVE_DIR, __version__
from .gamepad import Gamepads
from .hiscore import HighScoreKeeper
from .keyboard import Keyboard
from .sound import AudioOutput
from .vdc import FB_HEIGHT, FB_WIDTH
from .vm import VirtualMachine, bios_model

FRAME_TIME = 1.0 / 50          # PAL: 50 frames per second
MAX_BACKLOG = 2                # at most this many frames are emulated per tick

# window sizes: label, zoom factor of the 320x240 framebuffer
SIZES = (
    ("Normal (640×480)", 2),
    ("1,5-fach (960×720)", 3),
    ("2-fach (1280×960)", 4),
)
DEFAULT_ZOOM = 4               # the window starts in 2x size


class EmulatorWindow:
    def __init__(self, root, vm, sound=True):
        self.root = root
        self.vm = vm
        self.paused = False
        self.audio = AudioOutput() if sound else None
        vm.audio = self.audio
        vm.high_score = HighScoreKeeper.for_vm(vm, SAVE_DIR)
        self.sound_on = tk.BooleanVar(value=sound and self.audio.available)
        self._fps_frames = 0
        self._fps_time = time.perf_counter()
        self._last_ppm = None

        root.title(f"Que's G7000 Emu {__version__}")
        # Tk up to 8.6.13 draws the file names in the file dialog in the
        # foreground colour of the X resources (e.g. white with a dark desktop
        # theme), but always on a white background: force black text.
        root.option_add("*TkFDialog*Canvas.foreground", "black")
        root.resizable(False, False)
        root.protocol("WM_DELETE_WINDOW", self.quit)
        self.zoom = tk.IntVar(value=DEFAULT_ZOOM)
        self._build_menu()

        # the VDC renders 320x240; Tk scales it up by the selected zoom factor
        self.frame_image = tk.PhotoImage(width=FB_WIDTH, height=FB_HEIGHT)
        self.screen_image = tk.PhotoImage(width=FB_WIDTH * DEFAULT_ZOOM,
                                          height=FB_HEIGHT * DEFAULT_ZOOM)
        self.screen = tk.Label(root, image=self.screen_image, bd=0, bg="black",
                               takefocus=True)
        self.screen.pack()
        self.status = tk.Label(root, anchor="w", text="")
        self.status.pack(fill="x")

        self.keyboard = Keyboard(root, vm)
        self.gamepads = Gamepads()
        self._show_files()
        self.screen.focus_set()
        self._next_frame = time.perf_counter()
        root.after(0, self._tick)

    def _build_menu(self):
        menubar = tk.Menu(self.root)
        file_menu = tk.Menu(menubar, tearoff=False)
        file_menu.add_command(label="ROM laden …", command=self.load_rom)
        file_menu.add_separator()
        file_menu.add_command(label="Beenden", command=self.quit)
        menubar.add_cascade(label="Datei", menu=file_menu)

        console_menu = tk.Menu(menubar, tearoff=False)
        console_menu.add_command(label="Reset (F5)", command=lambda: self.vm.reset())
        console_menu.add_command(label="Pause (F9)", command=self.toggle_pause)
        self.swap_controllers = tk.BooleanVar(value=False)
        console_menu.add_checkbutton(
            label="Controller tauschen", variable=self.swap_controllers,
            command=lambda: self.keyboard.set_swapped(self.swap_controllers.get()))
        console_menu.add_checkbutton(
            label="Ton", variable=self.sound_on, command=self.apply_sound,
            state="normal" if self.audio and self.audio.available else "disabled")
        menubar.add_cascade(label="Konsole", menu=console_menu)

        # the BIOS menu lists the files in the bios folder; it is rebuilt each
        # time it opens, so new files show up without a restart
        self.bios_menu = tk.Menu(menubar, tearoff=False, postcommand=self._fill_bios_menu)
        self.bios_choice = tk.StringVar()
        menubar.add_cascade(label="BIOS", menu=self.bios_menu)

        view_menu = tk.Menu(menubar, tearoff=False)
        for label, zoom in SIZES:
            view_menu.add_radiobutton(label=label, variable=self.zoom, value=zoom,
                                      command=self.apply_size)
        menubar.add_cascade(label="Ansicht", menu=view_menu)

        help_menu = tk.Menu(menubar, tearoff=False)
        help_menu.add_command(label="Version", command=self.show_version)
        menubar.add_cascade(label="Hilfe", menu=help_menu)
        self.root.config(menu=menubar)
        self.root.bind("<F9>", lambda e: self.toggle_pause())

    # ------------------------------------------------------------- actions
    def apply_size(self):
        """Resize the screen to the zoom factor chosen in the menu."""
        zoom = self.zoom.get()
        self.screen_image = tk.PhotoImage(width=FB_WIDTH * zoom, height=FB_HEIGHT * zoom)
        self.screen.config(image=self.screen_image)
        self._show_frame(force=True)

    def show_version(self):
        messagebox.showinfo(
            "Version",
            f"Que's G7000 Emu\nVersion {__version__}\n\n"
            "Emulator der Philips Videopac G7000 (Magnavox Odyssey²)\n"
            "Python/Tkinter-Portierung der Java-Version",
            parent=self.root)

    def apply_sound(self):
        if self.audio:
            self.audio.enabled = self.sound_on.get()

    def quit(self):
        self.gamepads.close()
        if self.audio:
            self.audio.close()
        self.root.destroy()

    def toggle_pause(self):
        self.paused = not self.paused

    def load_rom(self):
        path = filedialog.askopenfilename(
            parent=self.root, title="Spiel-ROM wählen", initialdir=ROM_DIR,
            filetypes=[("G7000 ROM", "*.bin *.rom"), ("Alle Dateien", "*")])
        if path:
            self._start(self.vm.bios_path, path)

    def _fill_bios_menu(self):
        menu = self.bios_menu
        menu.delete(0, "end")
        current = os.path.abspath(self.vm.bios_path)
        self.bios_choice.set(current)
        files = sorted(p for p in BIOS_DIR.glob("*")
                       if p.is_file() and p.suffix.lower() in (".bin", ".rom"))
        for path in files:
            menu.add_radiobutton(
                label=f"{path.name}   ({bios_model(path)})",
                variable=self.bios_choice, value=str(path.resolve()),
                command=lambda p=str(path): self._start(p, self.vm.rom_path))
        if not files:
            menu.add_command(label=f"(keine BIOS-Dateien in {BIOS_DIR})", state="disabled")
        menu.add_separator()
        menu.add_command(label="Andere Datei …", command=self.load_bios)

    def load_bios(self):
        """Choose another BIOS image; the current game is restarted with it."""
        path = filedialog.askopenfilename(
            parent=self.root, title="BIOS wählen", initialdir=BIOS_DIR,
            filetypes=[("BIOS", "*.bin *.rom"), ("Alle Dateien", "*")])
        if path:
            self._start(path, self.vm.rom_path)

    def _start(self, bios_path, rom_path):
        """Power on a new console with the given BIOS and game."""
        try:
            vm = VirtualMachine(bios_path, rom_path, trace=self.vm.trace)
        except OSError as e:
            messagebox.showerror("Fehler", f"Datei konnte nicht geladen werden:\n{e}",
                                 parent=self.root)
            return
        self.vm = vm
        self.keyboard.vm = vm
        self.keyboard.set_swapped(self.keyboard.swapped)
        vm.audio = self.audio
        vm.high_score = HighScoreKeeper.for_vm(vm, SAVE_DIR)
        self._show_files()

    def _show_files(self):
        self.files = (f"{self.vm.model}   BIOS: {os.path.basename(self.vm.bios_path)}   "
                      f"ROM: {os.path.basename(self.vm.rom_path)}")

    # ----------------------------------------------------------- main loop
    def _tick(self):
        now = time.perf_counter()
        if self.paused:
            self._next_frame = now
        else:
            # Emulate all frames that are due according to a fixed 50 Hz clock,
            # so game speed and sound stay steady even if Tk wakes up late.
            # If we fall far behind, drop the backlog instead of rushing.
            if now - self._next_frame > MAX_BACKLOG * FRAME_TIME:
                self._next_frame = now
            self.keyboard.set_gamepads(*self.gamepads.poll())
            frames = 0
            while self._next_frame <= now and frames < MAX_BACKLOG:
                self.vm.run_frame()
                self._next_frame += FRAME_TIME
                frames += 1
            if frames:
                # only the newest frame is shown (frame skip), and only if
                # the picture actually changed
                self._show_frame()
                self._fps_frames += 1

        if now - self._fps_time >= 1.0:
            fps = self._fps_frames / (now - self._fps_time)
            state = "  (Pause)" if self.paused else ""
            pads = len(self.gamepads.pads)
            pads = f"     {pads} Gamepad{'s' if pads != 1 else ''}" if pads else ""
            self.status.config(text=f"{fps:4.1f} fps{state}     {self.files}{pads}")
            self._fps_frames = 0
            self._fps_time = now

        delay_ms = (self._next_frame - time.perf_counter()) * 1000
        self.root.after(max(int(delay_ms), 1), self._tick)

    def _show_frame(self, force=False):
        ppm = self.vm.vdc.ppm()
        if ppm == self._last_ppm and not force:
            return
        self._last_ppm = ppm
        self.frame_image.configure(data=ppm, format="PPM")
        self.screen_image.tk.call(self.screen_image, "copy", self.frame_image,
                                  "-zoom", self.zoom.get(), self.zoom.get())

def run_gui(vm, sound=True):
    root = tk.Tk()
    EmulatorWindow(root, vm, sound=sound)
    root.mainloop()
