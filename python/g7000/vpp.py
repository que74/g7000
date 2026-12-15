"""Thomson EF9340 + EF9341 of the Videopac+ G7400 ("VPP" chip).

A teletext-like character display (40 columns x 24 rows plus a service row,
10 lines per row, 8 colours) that the G7400 lays over the picture of the
Intel 8245.  Which colour of which chip is shown is decided pixel by pixel
through two "mix" registers, written over the 8243 port expander.

Ported from MAME (src/devices/video/ef9340_1.cpp and the G7400 parts of
src/mame/philips/odyssey2.cpp, BSD-3-Clause, Wilbert Pol, hap) to Python;
names of registers follow the EF9340/41 datasheet as used there.

Simplifications: the picture of the EF9340 is built once per frame (MAME draws
it line by line), and its CX output to the collision logic of the 8245 is not
emulated.
"""

from .ef9341_charset import CHARSET
from .vdc import BRIGHT, FB_HEIGHT, FB_WIDTH, HUE

# position of the EF9340 picture in our 320x240 framebuffer: MAME places it at
# (15, 5) in its screen, which is (1, 3) here (MAME x = ours + 14, y = ours + 2)
OFFSET_X = 1
OFFSET_Y = 3

TRANSPARENT = 0            # pixel values of the EF9340 picture: colour | OPAQUE
OPAQUE = 8

# 8 pixels of a character row for every combination of foreground, background
# and row bits (bit 0 = leftmost pixel)
_PATTERNS = [[bytes(((fg if bits >> i & 1 else bg) | OPAQUE) for i in range(8))
              for bits in range(256)]
             for fg in range(8) for bg in range(8)]
_BOX = bytes(8)                       # outside a box: transparent
_CONCEAL = bytes((OPAQUE,)) * 8       # concealed: opaque black


def _reverse3(value):
    return (value & 1) << 2 | (value & 2) | (value >> 2 & 1)


def _double_width(bits):
    """Every pixel twice (MAME: bitswap<16>(c,7,7,6,6,...,0,0))."""
    out = 0
    for i in range(8):
        if bits >> i & 1:
            out |= 3 << (2 * i)
    return out


_DOUBLE = tuple(_double_width(b) for b in range(256))


def _c_addr(x, y):
    """Address in the 1 KB page memories of character position (x, y)."""
    if (y & 0x18) == 0x18:
        return 0x318 | ((x & 0x38) << 2) | (x & 0x07)
    if x & 0x20:
        return 0x300 | ((y & 0x07) << 5) | (y & 0x18) | (x & 0x07)
    return (y & 0x1F) << 5 | (x & 0x1F)


def _extram_address(offset):
    """G7400: address of the 2 KB extended character RAM
    (offset = A << 12 | B << 4 | slice, see MAME vpp_state)."""
    latch = (offset >> 12 & 0x80) | (offset >> 4 & 0x7F)
    address = (latch & 0x1F) | (offset << 9 & 0x200) | (latch << 3 & 0x400)
    if offset & 8:
        return address | (latch & 0x60)
    return address | (offset << 4 & 0x60) | (latch << 2 & 0x180)


class VPP:
    def __init__(self):
        # EF9341 ("GEN"): the CPU talks to it through the registers TA and TB
        self.ta = 0
        self.tb = 0
        # EF9340 ("VIN"): cursor X/Y, first row Y0, display register R, mode M
        self.x = 0
        self.y = 0
        self.y0 = 0
        self.r = 0
        self.m = 0
        self.blink = False
        self.blink_prescaler = 0
        self.ram_a = bytearray(0x400)       # attributes
        self.ram_b = bytearray(0x400)       # character codes
        self.extram = bytearray(0x800)      # user-defined characters
        # colour mix (8243 ports P4-P7): bit n set = colour n of the 8245
        # has priority / EF9340 colour n is shown dark
        self.mix_vdc = 0xFF
        self.mix_ef = 0xFF
        self.plane = bytes(FB_WIDTH * FB_HEIGHT)   # last picture of the EF9340
        self._dirty = True
        self._mix_cache = {}

    # ------------------------------------------------------------- CPU side
    def _inc_c(self):
        self.x += 1
        if self.x in (40, 48, 56, 64):
            self.y = (self.y + 1) & 0x1F
            if self.y == 24:
                self.y = 0
            self.x = 0

    def write(self, command, b, data):
        """MOVX @Ri,A with P15 low: A1 = command/data, A0 = register B/A."""
        self._dirty = True
        if not b:
            self.ta = data
            return
        self.tb = data
        if command:
            op = data & 0xE0
            if op == 0x00:                     # begin row
                self.x = 0
                self.y = self.ta & 0x1F
            elif op == 0x20:                   # load Y
                self.y = self.ta & 0x1F
            elif op == 0x40:                   # load X
                self.x = self.ta & 0x3F
            elif op == 0x60:                   # increment C
                self._inc_c()
            elif op == 0x80:                   # load M
                self.m = self.ta
            elif op == 0xA0:                   # load R
                self.r = self.ta
            elif op == 0xC0:                   # load Y0
                self.y0 = self.ta & 0x3F
            return

        addr = _c_addr(self.x, self.y) & 0x3FF
        mode = self.m & 0xE0
        if mode == 0x00:                       # write
            self.ram_a[addr] = self.ta
            self.ram_b[addr] = self.tb
            self._inc_c()
        elif mode == 0x40:                     # write without increment
            self.ram_a[addr] = self.ta
            self.ram_b[addr] = self.tb
        elif mode == 0x80:                     # write slice
            a, code = self.ram_a[addr], self.ram_b[addr]
            slice_ = self.m & 0x0F
            if code >= 0xA0:
                self.extram[_extram_address(a << 12 | code << 4 | slice_)] = self.ta
            self.m = (self.m & 0xF0) | ((slice_ + 1) % 10)

    def read(self, command, b):
        """MOVX A,@Ri with P15 low (A2 set)."""
        if command:
            return 0                           # status: never busy
        if not b:
            return self.ta
        data = self.tb
        addr = _c_addr(self.x, self.y) & 0x3FF
        mode = self.m & 0xE0
        if mode == 0x20:                       # read
            self.ta, self.tb = self.ram_a[addr], self.ram_b[addr]
            self._inc_c()
        elif mode == 0x60:                     # read without increment
            self.ta, self.tb = self.ram_a[addr], self.ram_b[addr]
        elif mode == 0xA0:                     # read slice
            a, code = self.ram_a[addr], self.ram_b[addr]
            slice_ = self.m & 0x0F
            self.ta = self.tb = 0xFF
            if code >= 0xA0:
                self.ta = self.extram[_extram_address(a << 12 | code << 4 | slice_)]
            elif code < 0x80 and slice_ < 10:
                self.ta = CHARSET[((a & 0x80) | (code & 0x7F)) * 10 + slice_]
            self.m = (self.m & 0xF0) | ((slice_ + 1) % 10)
        return data

    def write_expander(self, port, value):
        """8243 port P4-P7 (port = 0-3): the colour mix registers."""
        value &= 0x0F
        mask = 0x0F
        if not port & 1:
            value <<= 4
            mask = 0xF0
        if port & 2:
            self.mix_vdc = (self.mix_vdc & ~mask) | value
        else:
            self.mix_ef = (self.mix_ef & ~mask) | value

    # --------------------------------------------------------------- picture
    def end_frame(self):
        """Blink timer (about 0.5 s) at the end of every frame."""
        self.blink_prescaler = (self.blink_prescaler + 1) & 0x1F
        if self.r & 0x40 and self.blink_prescaler == 24:
            self.blink_prescaler = 0
        if self.blink_prescaler == 0:
            self.blink = not self.blink
            if self.r & 0x90:                  # blinking or cursor visible
                self._dirty = True

    def _exram(self, a, code, slice_):
        return self.extram[_extram_address(a << 12 | code << 4 | slice_)]

    def render(self):
        """Build the picture of the EF9340 (only if something changed)."""
        if not self._dirty:
            return self.plane
        self._dirty = False
        plane = bytearray(FB_WIDTH * FB_HEIGHT)
        self.h_parity = False
        for line in range(FB_HEIGHT - OFFSET_Y):
            row = self._render_line(line)
            if row is not None:
                start = (line + OFFSET_Y) * FB_WIDTH + OFFSET_X
                plane[start:start + len(row)] = row[:FB_WIDTH - OFFSET_X]
        self.plane = bytes(plane)
        return self.plane

    def _render_line(self, vpos):
        """One line of the EF9340 (MAME ef9340_1_device::draw_scanline)."""
        r = self.r
        zoom = 2 if (self.y0 & 0x20 and vpos >= 10) else 1
        slice_ = vpos % 10
        if zoom == 2:
            slice_ = ((vpos - 10) % 20) // 2
        dh = False
        if vpos == 0:
            self.h_parity = False

        max_vpos = 250 if r & 0x40 else 210
        if not (r & 0x01 and vpos < max_vpos):
            return None                         # display off: transparent

        if vpos < 10:                           # service row
            if not r & 0x08:
                return _CONCEAL * 40
            y_row = 31
        else:
            y_row = ((self.y0 & 0x1F) + (vpos - 10) // (10 * zoom)) % 24

        ram_a, ram_b = self.ram_a, self.ram_b
        char_data = 0
        fg = bg = 0
        conceal = False
        box = bool(r & 0x02)
        underline = False
        w_parity = False
        blink_on = bool(r & 0x80) and self.blink
        cursor_on = bool(r & 0x10) and y_row == self.y
        parts = []
        for x in range(40):
            s = slice_
            addr = _c_addr(x, y_row)
            a = ram_a[addr]
            b = ram_b[addr]
            blink = blink_on
            cursor = cursor_on and x == self.x
            invert = cursor and not blink
            dw = False
            delimiter = False

            if a & 0x80:                        # graphics (mosaic)
                if (b & 0xE0) != 0x80:
                    fg = a & 0x07
                    bg = a >> 4 & 0x07
                    if b & 0x80:
                        char_data = self._exram(a, b, s)
                    else:
                        char_data = CHARSET[(b | 0x80) * 10 + s]
                else:
                    char_data = 0xFF            # illegal
            elif (b & 0xE0) != 0x80:            # alphanumeric
                if a & 0x10:                    # double height
                    dh = True
                    if self.h_parity:
                        s += 10
                    if s > 0:
                        s = (s - 1) // 2
                fg = a & 0x07
                if b & 0x80:
                    c = self._exram(a, b, s)
                elif s == 9 and underline:
                    c = 0xFF
                else:
                    c = CHARSET[(b & 0x7F) * 10 + s]
                dw = bool(a & 0x20)             # double width
                if dw:
                    if not w_parity:
                        char_data = _DOUBLE[c]
                else:
                    char_data = c
                if a & 0x40:                    # inverted
                    invert = not invert
                    blink = bool(r & 0x80) and not self.blink
            else:                               # delimiter
                fg = a & 0x07
                bg = a >> 4 & 0x07
                char_data = 0xFF
                delimiter = True

            if blink and not cursor and (b & 0xE0) != 0x80 and not a & 0x08:
                char_data &= ~0xFF
            if invert:
                char_data ^= 0xFF
            w_parity = (not w_parity) if dw else False

            if box:
                parts.append(_BOX)
            elif conceal:
                parts.append(_CONCEAL)
            else:
                parts.append(_PATTERNS[fg << 3 | bg][char_data & 0xFF])
            char_data >>= 8

            if delimiter:
                conceal = bool(b & 0x01 and r & 0x04)
                box = bool(not b & 0x02 and r & 0x02)
                underline = bool(b & 0x04)

        if vpos >= 10 and vpos & 1 and slice_ == 9:
            self.h_parity = (not self.h_parity) if dh else False
        return b"".join(parts)

    def mix(self, pixels):
        """Combine the 8245 picture (palette indices) with the EF9340 picture.

        For every pixel: if the 8245 colour has its bit set in the mix
        register of the 8245, the 8245 wins, otherwise the EF9340 colour is
        shown (dark or bright according to the EF9340 mix register).
        Returns None if the 8245 picture is shown unchanged.
        """
        if self.mix_vdc == 0xFF:
            return None
        plane = self.render()
        key = (self.mix_vdc, self.mix_ef)
        tables = self._mix_cache.get(key)
        if tables is None:
            wins = bytes(0xFF if self.mix_vdc >> HUE[i] & 1 else 0 for i in range(256))
            ef = bytes(((0 if self.mix_ef >> (v & 7) & 1 else BRIGHT) + _reverse3(v & 7))
                       for v in range(256))
            tables = self._mix_cache[key] = (wins, ef)
        wins, ef = tables
        n = len(pixels)
        mask = int.from_bytes(pixels.translate(wins), "little")
        vdc = int.from_bytes(pixels, "little")
        other = int.from_bytes(plane.translate(ef), "little")
        everything = (1 << (8 * n)) - 1
        return ((vdc & mask) | (other & (mask ^ everything))).to_bytes(n, "little")
