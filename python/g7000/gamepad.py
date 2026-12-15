"""USB/Bluetooth gamepads as G7000 joysticks (Linux joystick API, /dev/input/js*).

Tkinter has no gamepad support, so the devices are read directly: every
event of the Linux joystick interface is 8 bytes (time, value, type, number).
No extra Python packages are needed.

The first gamepad drives the left G7000 joystick, the second one the right
joystick (the menu "Konsole -> Controller tauschen" swaps them, as for the
keyboard).  Direction: D-pad (hat or D-pad buttons) or left analog stick.
Fire: every button except Select, Start and Home (many cheap gamepads report
their buttons as a generic joystick, BTN_TRIGGER, BTN_THUMB, ..., not as A/B).
Gamepads can be connected and disconnected while the emulator runs.
"""

import fcntl
import glob
import os
import struct
import time

from .keyboard import DOWN, FIRE, LEFT, RIGHT, UP

DEVICE_PATTERN = "/dev/input/js*"
RESCAN_SECONDS = 2.0
THRESHOLD = 16384                  # analog stick: half way counts as pressed

_EVENT = struct.Struct("<IhBB")    # time (ms), value, type, number
JS_EVENT_BUTTON = 0x01
JS_EVENT_AXIS = 0x02
JS_EVENT_INIT = 0x80

# ioctls of linux/joystick.h
JSIOCGAXES = 0x80016A11
JSIOCGBUTTONS = 0x80016A12
JSIOCGAXMAP = 0x80406A32           # u8[64]: ABS_* code of every axis
JSIOCGBTNMAP = 0x84006A34          # u16[512]: KEY_*/BTN_* code of every button


def _jsiocgname(length):
    return 0x80006A13 | (length << 16)


# input event codes (linux/input-event-codes.h)
ABS_X, ABS_Y, ABS_HAT0X, ABS_HAT0Y = 0x00, 0x01, 0x10, 0x11
BTN_SOUTH, BTN_EAST, BTN_C, BTN_NORTH, BTN_WEST = 0x130, 0x131, 0x132, 0x133, 0x134
BTN_TL, BTN_TR = 0x136, 0x137
BTN_DPAD_UP, BTN_DPAD_DOWN, BTN_DPAD_LEFT, BTN_DPAD_RIGHT = 0x220, 0x221, 0x222, 0x223

BTN_SELECT, BTN_START, BTN_MODE = 0x13A, 0x13B, 0x13C
NOT_FIRE = {BTN_SELECT, BTN_START, BTN_MODE}

BUTTON_NAMES = {
    0x120: "TRIGGER", 0x121: "THUMB", 0x122: "THUMB2", 0x123: "TOP", 0x124: "TOP2",
    0x125: "PINKIE", 0x126: "BASE", 0x127: "BASE2", 0x128: "BASE3", 0x129: "BASE4",
    0x12A: "BASE5", 0x12B: "BASE6", BTN_SOUTH: "SOUTH", BTN_EAST: "EAST", BTN_C: "C",
    BTN_NORTH: "NORTH", BTN_WEST: "WEST", 0x135: "Z", BTN_TL: "TL", BTN_TR: "TR",
    0x138: "TL2", 0x139: "TR2", BTN_SELECT: "SELECT", BTN_START: "START",
    BTN_MODE: "MODE", 0x13D: "THUMBL", 0x13E: "THUMBR", BTN_DPAD_UP: "DPAD_UP",
    BTN_DPAD_DOWN: "DPAD_DOWN", BTN_DPAD_LEFT: "DPAD_LEFT", BTN_DPAD_RIGHT: "DPAD_RIGHT",
}
AXIS_NAMES = {0x00: "X", 0x01: "Y", 0x02: "Z", 0x03: "RX", 0x04: "RY", 0x05: "RZ",
              0x10: "HAT0X", 0x11: "HAT0Y"}
DPAD_BUTTONS = {BTN_DPAD_UP: UP, BTN_DPAD_DOWN: DOWN,
                BTN_DPAD_LEFT: LEFT, BTN_DPAD_RIGHT: RIGHT}


class Gamepad:
    """One opened /dev/input/jsN."""

    def __init__(self, path):
        self.path = path
        self.fd = os.open(path, os.O_RDONLY | os.O_NONBLOCK)
        self.name = self._ioctl_name()
        self.axis_codes, self.button_codes = self._maps()
        self.axes = {}               # axis number -> value
        self.buttons = set()         # numbers of the buttons held down

    def _ioctl_name(self):
        try:
            buf = fcntl.ioctl(self.fd, _jsiocgname(128), bytes(128))
            return buf.split(b"\0", 1)[0].decode(errors="replace") or self.path
        except OSError:
            return self.path

    def _maps(self):
        """ABS/BTN code of every axis and button number.  Without the ioctls
        (very old kernels) assume a common layout: axes 0/1 = stick,
        6/7 = D-pad, buttons 0-5 = fire."""
        try:
            axes = fcntl.ioctl(self.fd, JSIOCGAXES, bytes(1))[0]
            buttons = fcntl.ioctl(self.fd, JSIOCGBUTTONS, bytes(1))[0]
            axmap = fcntl.ioctl(self.fd, JSIOCGAXMAP, bytes(64))
            btnmap = struct.unpack("<512H", fcntl.ioctl(self.fd, JSIOCGBTNMAP, bytes(1024)))
            return list(axmap[:axes]), list(btnmap[:buttons])
        except OSError:
            axis_codes = {0: ABS_X, 1: ABS_Y, 6: ABS_HAT0X, 7: ABS_HAT0Y}
            return ([axis_codes.get(i, 0xFF) for i in range(8)],
                    [BTN_SOUTH] * 16)

    def read(self):
        """Read all pending events; False if the device is gone."""
        while True:
            try:
                data = os.read(self.fd, _EVENT.size * 64)
            except BlockingIOError:
                return True
            except OSError:
                return False
            if not data:
                return False
            for offset in range(0, len(data) - _EVENT.size + 1, _EVENT.size):
                _, value, kind, number = _EVENT.unpack_from(data, offset)
                kind &= ~JS_EVENT_INIT
                if kind == JS_EVENT_AXIS:
                    self.axes[number] = value
                elif kind == JS_EVENT_BUTTON:
                    if value:
                        self.buttons.add(number)
                    else:
                        self.buttons.discard(number)

    def bits(self):
        """Pressed directions and fire as G7000 joystick bits (active high)."""
        bits = 0
        for number, value in self.axes.items():
            code = self.axis_codes[number] if number < len(self.axis_codes) else None
            if code in (ABS_X, ABS_HAT0X):
                if value <= -THRESHOLD or (code == ABS_HAT0X and value < 0):
                    bits |= LEFT
                elif value >= THRESHOLD or (code == ABS_HAT0X and value > 0):
                    bits |= RIGHT
            elif code in (ABS_Y, ABS_HAT0Y):
                if value <= -THRESHOLD or (code == ABS_HAT0Y and value < 0):
                    bits |= UP
                elif value >= THRESHOLD or (code == ABS_HAT0Y and value > 0):
                    bits |= DOWN
        for number in self.buttons:
            code = self.button_codes[number] if number < len(self.button_codes) else None
            if code in DPAD_BUTTONS:
                bits |= DPAD_BUTTONS[code]
            elif code not in NOT_FIRE:
                bits |= FIRE
        return bits

    def close(self):
        try:
            os.close(self.fd)
        except OSError:
            pass


class Gamepads:
    """All connected gamepads; call poll() regularly (once per frame)."""

    def __init__(self, pattern=DEVICE_PATTERN):
        self.pattern = pattern
        self.pads = {}               # path -> Gamepad
        self._next_scan = 0.0
        self.failed = set()          # paths that could not be opened

    def _scan(self):
        for path in sorted(glob.glob(self.pattern)):
            if path in self.pads:
                continue
            try:
                self.pads[path] = Gamepad(path)
                self.failed.discard(path)
                pad = self.pads[path]
                print(f"Gamepad verbunden: {pad.name} ({path}, "
                      f"{len(pad.axis_codes)} Achsen, {len(pad.button_codes)} Tasten)")
            except OSError as e:
                if path not in self.failed:
                    print(f"Gamepad {path} kann nicht geöffnet werden: {e}")
                    self.failed.add(path)

    def poll(self):
        """Read all events; returns (left, right) joystick bits, active high."""
        now = time.monotonic()
        if now >= self._next_scan:
            self._next_scan = now + RESCAN_SECONDS
            self._scan()
        for path, pad in list(self.pads.items()):
            if not pad.read():
                print(f"Gamepad getrennt: {pad.name} ({path})")
                pad.close()
                del self.pads[path]
        pads = [self.pads[path] for path in sorted(self.pads)]
        left = pads[0].bits() if len(pads) > 0 else 0
        right = pads[1].bits() if len(pads) > 1 else 0
        return left, right

    def names(self):
        return [self.pads[path].name for path in sorted(self.pads)]

    def close(self):
        for pad in self.pads.values():
            pad.close()
        self.pads.clear()


def test(pattern=DEVICE_PATTERN):
    """python3 -m g7000 --gamepad-test: show what the gamepads report."""
    pads = Gamepads(pattern)
    pads.poll()
    if not pads.pads:
        print(f"Kein Gamepad gefunden ({pattern}).")
        return
    print("Tasten drücken und Steuerkreuz bewegen, Ende mit Strg+C.\n")
    last = {}
    try:
        while True:
            for path, pad in list(pads.pads.items()):
                old_axes, old_buttons = dict(pad.axes), set(pad.buttons)
                if not pad.read():
                    print(f"{path}: getrennt")
                    del pads.pads[path]
                    continue
                for number, value in pad.axes.items():
                    if old_axes.get(number) != value:
                        code = pad.axis_codes[number] if number < len(pad.axis_codes) else None
                        print(f"{path}: Achse {number} ({AXIS_NAMES.get(code, code)}) = {value}")
                for number in pad.buttons ^ old_buttons:
                    code = pad.button_codes[number] if number < len(pad.button_codes) else None
                    state = "gedrückt" if number in pad.buttons else "losgelassen"
                    name = BUTTON_NAMES.get(code, hex(code) if code is not None else "?")
                    print(f"{path}: Taste {number} ({name}) {state}")
                bits = pad.bits()
                if last.get(path) != bits:
                    last[path] = bits
                    names = [n for b, n in ((UP, "hoch"), (DOWN, "runter"), (LEFT, "links"),
                                            (RIGHT, "rechts"), (FIRE, "FEUER")) if bits & b]
                    print(f"{path}: -> G7000-Joystick: {', '.join(names) or '-'}")
            time.sleep(0.01)
    except KeyboardInterrupt:
        pass
    finally:
        pads.close()
