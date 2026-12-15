"""Keyboard and joystick input (replaces Keyboard.java).

G7000 keyboard matrix (Dan Boris, "Odyssey 2 Technical Specs", appendix A),
row = value the BIOS writes to P20-P22, column = 0-7:

    row 0: 0 1 2 3 4 5 6 7
    row 1: 8 9 - - Space ? L P
    row 2: + W E R T U I O
    row 3: Q S D F G H J K
    row 4: A Z X C V B M .
    row 5: - * / = Yes No Clr Enter

PC keys: the same characters; Yes = Y or F10, No = N or F11,
Clr = Backspace, Delete or F12, Enter = Return.

Joysticks: left = arrow keys (+ left Ctrl as fire button),
           right = Home / PageUp / End / PageDown (+ right Ctrl as fire button).
           Both can be swapped, see Keyboard.set_swapped.
F5 resets the console.
"""

KEY_MATRIX = (
    ("0", "1", "2", "3", "4", "5", "6", "7"),
    ("8", "9", None, None, " ", "?", "l", "p"),
    ("+", "w", "e", "r", "t", "u", "i", "o"),
    ("q", "s", "d", "f", "g", "h", "j", "k"),
    ("a", "z", "x", "c", "v", "b", "m", "."),
    ("-", "*", "/", "=", "y", "n", "clr", "enter"),
)
_KEY_POSITION = {key: (row, column)
                 for row, keys in enumerate(KEY_MATRIX)
                 for column, key in enumerate(keys) if key}
# PC keys without a printable character (Tk keysym names)
_KEYSYM_ALIASES = {
    "F10": "y", "F11": "n", "F12": "clr", "BackSpace": "clr", "Delete": "clr",
    "Return": "enter", "KP_Enter": "enter", "space": " ",
}


def key_position(event):
    """(row, column) of a Tk key event in the G7000 keyboard matrix, or None."""
    name = _KEYSYM_ALIASES.get(event.keysym)
    if name is None and event.char:
        name = event.char.lower()
    return _KEY_POSITION.get(name)


# joystick bits are active low
UP, RIGHT, DOWN, LEFT, FIRE = 0x01, 0x02, 0x04, 0x08, 0x10

LEFT_JOYSTICK = {"Up": UP, "Right": RIGHT, "Down": DOWN, "Left": LEFT, "Control_L": FIRE}
RIGHT_JOYSTICK = {"Prior": UP, "End": RIGHT, "Next": DOWN, "Home": LEFT, "Control_R": FIRE}


class Keyboard:
    def __init__(self, widget, vm):
        self.vm = vm
        self.held = set()
        self.pressed = {}          # keycode -> (row, column), for the release event
        self.swapped = False       # True: arrow keys drive the right controller
        self.gamepad_bits = (0, 0)  # (left, right) pressed on the gamepads
        widget.bind("<KeyPress>", self.key_pressed)
        widget.bind("<KeyRelease>", self.key_released)

    def key_pressed(self, event):
        keysym = event.keysym
        if keysym == "F5":
            self.vm.reset()
            return

        position = key_position(event)
        if position is not None:
            self.pressed[event.keycode] = position
            self.vm.key_down(*position)

        if keysym in LEFT_JOYSTICK or keysym in RIGHT_JOYSTICK:
            self.held.add(keysym)
            self._update_joysticks()

    def key_released(self, event):
        # look the key up by keycode: Shift may already be released (e.g. "?")
        position = self.pressed.pop(event.keycode, None)
        if position is not None:
            self.vm.key_up(*position)
        self.held.discard(event.keysym)
        self._update_joysticks()

    def _update_joysticks(self):
        left, right = self.gamepad_bits         # gamepads (see gamepad.py)
        for key in self.held:
            left |= LEFT_JOYSTICK.get(key, 0)
            right |= RIGHT_JOYSTICK.get(key, 0)
        if self.swapped:
            left, right = right, left
        self.vm.set_left_joystick(0xFF & ~left)
        self.vm.set_right_joystick(0xFF & ~right)

    def set_gamepads(self, left, right):
        """Directions/fire held on the first and second gamepad."""
        if (left, right) != self.gamepad_bits:
            self.gamepad_bits = (left, right)
            self._update_joysticks()

    def set_swapped(self, swapped):
        """Swap the two controllers (menu "Konsole → Controller tauschen")."""
        self.swapped = swapped
        self._update_joysticks()
