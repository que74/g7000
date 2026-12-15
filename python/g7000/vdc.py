"""Intel 8244 video display controller (VDC) of the G7000.

Python port of VDC.java.  Instead of drawing with java.awt.Graphics the VDC
renders into a framebuffer of 320x240 pixels (palette indices, see PALETTE).
The Java code worked on a 640x480 surface; every coordinate there is even, so the half-resolution buffer
is exact and the GUI scales it up by a factor of 2.

Drawing order (as in Java): characters/quads, sprites ("minor systems"), grid.

The picture is built line by line in step with the electron beam: before the
CPU changes a display register, all lines the beam has passed are drawn with
the old register values (``render_until``).  Games use this to reuse the 12
character registers several times per frame (e.g. playfield objects at the
top, the score at the bottom).  FIX: Java drew the whole frame at its end, so
everything written before that was lost.
"""

SCREEN_WIDTH = 640           # size of the original Java panel
SCREEN_HEIGHT = 480
FB_WIDTH = SCREEN_WIDTH // 2
FB_HEIGHT = SCREEN_HEIGHT // 2

DOT_WIDTH = 4
DOT_HEIGHT = 2

COLOR_TABLE = (
    (0, 0, 0),          # black
    (255, 65, 85),      # red
    (60, 243, 121),     # green
    (219, 174, 93),     # yellow
    (105, 162, 255),    # blue
    (255, 154, 255),    # violet
    (48, 255, 255),     # cyan
    (255, 255, 255),    # white
)
# character/sprite colour 0 is dark grey (Dan Boris, appendix B), not black
_OBJECT_COLORS = ((95, 110, 107),) + COLOR_TABLE[1:]

# background and grid colours of the colour register $A3 (appendix B):
# dark and bright variants of black, blue, green, light green, red, violet,
# orange and light grey
BACKGROUND_TABLE = (
    (0, 0, 0), (14, 61, 212), (0, 152, 27), (0, 187, 217),
    (199, 0, 8), (204, 22, 179), (157, 135, 16), (225, 222, 225),
)
BRIGHT_TABLE = (
    (95, 110, 107), (106, 161, 255), (61, 240, 122), (49, 255, 255),
    (255, 66, 85), (255, 152, 255), (217, 173, 93), (255, 255, 255),
)

# The picture is drawn as colour indices (one byte per pixel) into this
# palette and converted to RGB at the end.  The G7400 mixes the pictures of
# its two video chips by colour, which needs the index of every pixel.
#   0-7   background colours ($A3 bits 3-5), dark grid colours
#   8-15  bright grid colours ($A3 bit 6)
#   16-23 colours of characters and sprites
PALETTE = BACKGROUND_TABLE + BRIGHT_TABLE + _OBJECT_COLORS
BRIGHT = 8                 # index offset of the bright colours
OBJECT = 16                # index offset of the character/sprite colours
_RGB_PLANES = tuple(bytes(PALETTE[i][c] if i < len(PALETTE) else 0 for i in range(256))
                    for c in range(3))


def _reverse3(value):
    return (value & 1) << 2 | (value & 2) | (value >> 2 & 1)


# The colour of a pixel as the hardware sees it: 3 bits red (bit 0), green
# (bit 1) and blue (bit 2), see MAME's i8244 palette.  The background and grid
# colour numbers of $A3 have these bits in reverse order.
HUE = bytes(([_reverse3(i) for i in range(8)] * 2 + list(range(8)) + [0] * 232))

# bits of the collision register $A2 (Dan Boris, "Odyssey 2 Technical Specs", 4.8)
COLL_SPRITE = (0x01, 0x02, 0x04, 0x08)
COLL_VGRID = 0x10
COLL_HGRID = 0x20          # horizontal grid and dots
COLL_CHARS = 0x80          # single characters and quads

# translation tables: _OR_TABLES[bit][m] == m | bit (fast OR on a bytearray slice)
_OR_TABLES = {bit: bytes(m | bit for m in range(256))
              for bit in COLL_SPRITE + (COLL_VGRID, COLL_HGRID, COLL_CHARS)}

# character ROM of the VDC: 64 characters with 8 rows each
CHARSET = (
    0x7C, 0xC6, 0xC6, 0xC6, 0xC6, 0xC6, 0x7C, 0x00,  # 0x00 - 0 (Zero)
    0x18, 0x38, 0x18, 0x18, 0x18, 0x18, 0x3C, 0x00,  # 0x01 - 1
    0x3C, 0x66, 0x0C, 0x18, 0x30, 0x60, 0x7E, 0x00,  # 0x02 - 2
    0x7C, 0xC6, 0x06, 0x3C, 0x06, 0xC6, 0x7C, 0x00,  # 0x03 - 3
    0xCC, 0xCC, 0xCC, 0xFE, 0x0C, 0x0C, 0x0C, 0x00,  # 0x04 - 4
    0xFE, 0xC0, 0xC0, 0x7C, 0x06, 0xC6, 0x7C, 0x00,  # 0x05 - 5
    0x7C, 0xC6, 0xC0, 0xFC, 0xC6, 0xC6, 0x7C, 0x00,  # 0x06 - 6
    0xFE, 0x06, 0x0C, 0x18, 0x30, 0x60, 0xC0, 0x00,  # 0x07 - 7
    0x7C, 0xC6, 0xC6, 0x7C, 0xC6, 0xC6, 0x7C, 0x00,  # 0x08 - 8
    0x7C, 0xC6, 0xC6, 0x7E, 0x06, 0xC6, 0x7C, 0x00,  # 0x09 - 9
    0x00, 0x18, 0x18, 0x00, 0x18, 0x18, 0x00, 0x00,  # 0x0a - :
    0x18, 0x7E, 0x58, 0x7E, 0x1A, 0x7E, 0x18, 0x00,  # 0x0b - $
    0x00, 0x00, 0x00, 0x00, 0x00, 0x00, 0x00, 0x00,  # 0x0c - <SPACE>
    0x3C, 0x66, 0x0C, 0x18, 0x18, 0x00, 0x18, 0x00,  # 0x0d - ?
    0xC0, 0xC0, 0xC0, 0xC0, 0xC0, 0xC0, 0xFE, 0x00,  # 0x0e - L
    0xFC, 0xC6, 0xC6, 0xFC, 0xC0, 0xC0, 0xC0, 0x00,  # 0x0f - P
    0x00, 0x18, 0x18, 0x7E, 0x18, 0x18, 0x00, 0x00,  # 0x10 - +
    0xC6, 0xC6, 0xC6, 0xD6, 0xFE, 0xEE, 0xC6, 0x00,  # 0x11 - W
    0xFE, 0xC0, 0xC0, 0xF8, 0xC0, 0xC0, 0xFE, 0x00,  # 0x12 - E
    0xFC, 0xC6, 0xC6, 0xFC, 0xD8, 0xCC, 0xC6, 0x00,  # 0x13 - R
    0x7E, 0x18, 0x18, 0x18, 0x18, 0x18, 0x18, 0x00,  # 0x14 - T
    0xC6, 0xC6, 0xC6, 0xC6, 0xC6, 0xC6, 0x7C, 0x00,  # 0x15 - U
    0x3C, 0x18, 0x18, 0x18, 0x18, 0x18, 0x3C, 0x00,  # 0x16 - I
    0x7C, 0xC6, 0xC6, 0xC6, 0xC6, 0xC6, 0x7C, 0x00,  # 0x17 - O
    0x7C, 0xC6, 0xC6, 0xC6, 0xDE, 0xCC, 0x76, 0x00,  # 0x18 - Q
    0x7C, 0xC6, 0xC0, 0x7C, 0x06, 0xC6, 0x7C, 0x00,  # 0x19 - S
    0xFC, 0xC6, 0xC6, 0xC6, 0xC6, 0xC6, 0xFC, 0x00,  # 0x1a - D
    0xFE, 0xC0, 0xC0, 0xF8, 0xC0, 0xC0, 0xC0, 0x00,  # 0x1b - F
    0x7C, 0xC6, 0xC0, 0xC0, 0xCE, 0xC6, 0x7E, 0x00,  # 0x1c - G
    0xC6, 0xC6, 0xC6, 0xFE, 0xC6, 0xC6, 0xC6, 0x00,  # 0x1d - H
    0x06, 0x06, 0x06, 0x06, 0x06, 0xC6, 0x7C, 0x00,  # 0x1e - J
    0xC6, 0xCC, 0xD8, 0xF0, 0xD8, 0xCC, 0xC6, 0x00,  # 0x1f - K
    0x38, 0x6C, 0xC6, 0xC6, 0xFE, 0xC6, 0xC6, 0x00,  # 0x20 - A
    0x7E, 0x06, 0x0C, 0x18, 0x30, 0x60, 0x7E, 0x00,  # 0x21 - Z
    0xC6, 0xC6, 0x6C, 0x38, 0x6C, 0xC6, 0xC6, 0x00,  # 0x22 - X
    0x7C, 0xC6, 0xC0, 0xC0, 0xC0, 0xC6, 0x7C, 0x00,  # 0x23 - C
    0xC6, 0xC6, 0xC6, 0xC6, 0xC6, 0x6C, 0x38, 0x00,  # 0x24 - V
    0xFC, 0xC6, 0xC6, 0xFC, 0xC6, 0xC6, 0xFC, 0x00,  # 0x25 - B
    0xC6, 0xEE, 0xFE, 0xD6, 0xC6, 0xC6, 0xC6, 0x00,  # 0x26 - M
    0x00, 0x00, 0x00, 0x00, 0x00, 0x18, 0x18, 0x00,  # 0x27 - .
    0x00, 0x00, 0x00, 0x7E, 0x00, 0x00, 0x00, 0x00,  # 0x28 - -
    0x00, 0x66, 0x3C, 0x18, 0x3C, 0x66, 0x00, 0x00,  # 0x29 - x (multiply)
    0x00, 0x18, 0x00, 0x7E, 0x00, 0x18, 0x00, 0x00,  # 0x2a - /. (divide)
    0x00, 0x00, 0x7E, 0x00, 0x7E, 0x00, 0x00, 0x00,  # 0x2b - =
    0x66, 0x66, 0x66, 0x3C, 0x18, 0x18, 0x18, 0x00,  # 0x2c - Y
    0xC6, 0xE6, 0xF6, 0xFE, 0xDE, 0xCE, 0xC6, 0x00,  # 0x2d - N
    0x03, 0x06, 0x0C, 0x18, 0x30, 0x60, 0xC0, 0x00,  # 0x2e - /
    0xFF, 0xFF, 0xFF, 0xFF, 0xFF, 0xFF, 0xFF, 0x00,  # 0x2f - block
    0xCE, 0xDB, 0xDB, 0xDB, 0xDB, 0xDB, 0xCE, 0x00,  # 0x30 - 10
    0x00, 0x00, 0x3C, 0x7E, 0x7E, 0x7E, 0x3C, 0x00,  # 0x31 - ball
    0x1C, 0x1C, 0x18, 0x1E, 0x18, 0x18, 0x1C, 0x00,  # 0x32 - man right
    0x1C, 0x1C, 0x18, 0x1E, 0x18, 0x34, 0x26, 0x00,  # 0x33 - man rigt walk
    0x38, 0x38, 0x18, 0x78, 0x18, 0x2C, 0x64, 0x00,  # 0x34 - man left walk
    0x38, 0x38, 0x18, 0x78, 0x18, 0x18, 0x38, 0x00,  # 0x35 - man left
    0x00, 0x18, 0x0C, 0xFE, 0x0C, 0x18, 0x00, 0x00,  # 0x36 - arrow rigt
    0x18, 0x3C, 0x7E, 0xFF, 0xFF, 0x18, 0x18, 0x00,  # 0x37 - tree
    0x03, 0x07, 0x0F, 0x1F, 0x3F, 0x7F, 0xFF, 0x00,  # 0x38 - slope left
    0xC0, 0xE0, 0xF0, 0xF8, 0xFC, 0xFE, 0xFF, 0x00,  # 0x39 - slope rigt
    0x38, 0x38, 0x12, 0xFE, 0xB8, 0x28, 0x6C, 0x00,  # 0x3a - man front
    0xC0, 0x60, 0x30, 0x18, 0x0C, 0x06, 0x03, 0x00,  # 0x3b - \
    0x00, 0x00, 0x0C, 0x08, 0x08, 0x7F, 0x3E, 0x00,  # 0x3c - ship 1
    0x00, 0x03, 0x63, 0xFF, 0xFF, 0x18, 0x08, 0x00,  # 0x3d - plane
    0x00, 0x00, 0x00, 0x10, 0x38, 0xFF, 0x7E, 0x00,  # 0x3e - ship 2
    0x00, 0x00, 0x00, 0x06, 0x6E, 0xFF, 0x7E, 0x00,  # 0x3f - ship 3
)


def _bit_runs(bit_of):
    """For every byte value the runs of set pixels as (first column, length),
    so a row of an object is drawn with one fill per run instead of one per
    pixel."""
    table = []
    for value in range(256):
        runs, start = [], None
        for col in range(9):
            on = col < 8 and value & bit_of(col)
            if on and start is None:
                start = col
            elif not on and start is not None:
                runs.append((start, col - start))
                start = None
        table.append(tuple(runs))
    return tuple(table)


_RUNS_MSB = _bit_runs(lambda col: 0x80 >> col)    # characters: bit 7 = left
_RUNS_LSB = _bit_runs(lambda col: 1 << col)       # sprites: bit 0 = left


class VDC:
    def __init__(self):
        self.ram = [0] * 256
        self.pixels = bytearray(FB_WIDTH * FB_HEIGHT)      # palette indices
        # the picture shown, if it is not ``pixels`` (G7400: mixed with the
        # picture of the EF9340/41)
        self.output = None
        # per pixel: which objects (collision bits) were drawn there
        self.object_map = bytearray(FB_WIDTH * FB_HEIGHT)
        self.collision_select = 0       # last value written to $A2
        self._overlaps = set()          # object masks of pixels with 2+ objects
        self.clip_top = 0               # framebuffer rows drawn by the current band
        self.clip_bottom = FB_HEIGHT
        self.rendered_line = 0          # lines [0, rendered_line) are finished

    # ------------------------------------------------------- collision ($A2)
    def write_collision(self, value):
        """Select the objects whose collisions are reported."""
        self.collision_select = value
        self.ram[0xA2] = value

    def read_collision(self):
        """Report every object that touched one of the selected objects.

        Collisions are taken from the last drawn frame, i.e. the register is
        valid during VBLANK, as on the real hardware.  Reading clears it
        (as in the Java version).
        """
        select = self.collision_select
        result = 0
        for mask in self._overlaps:
            hit = mask & select
            if hit:
                result |= mask & ~select
                if hit & (hit - 1):          # two selected objects collided
                    result |= hit
        self._overlaps.clear()
        self.ram[0xA2] = result
        return result

    # ---------------------------------------------------------------- drawing
    def begin_frame(self):
        """Clear the picture; the beam is at the top again."""
        self.pixels[:] = bytes(len(self.pixels))
        self.output = None
        self.object_map[:] = bytes(len(self.object_map))
        self.rendered_line = 0

    def render_until(self, line):
        """Draw the lines [rendered_line, line) with the current registers."""
        line = min(line, FB_HEIGHT)
        if line <= self.rendered_line:
            return
        self.clip_top = self.rendered_line
        self.clip_bottom = line
        self.rendered_line = line

        ram = self.ram
        control, colors = ram[0xA0], ram[0xA3]
        # background colour: $A3 bits 3-5
        # FIX: Java ignored $A3 (black background, grid in the last sprite colour)
        background = (colors >> 3) & 0x07
        start = self.clip_top * FB_WIDTH
        end = self.clip_bottom * FB_WIDTH
        self.pixels[start:end] = bytes((background,)) * (end - start)

        # $A0 bit 3: grid, bit 5: foreground (characters and sprites)
        if control & 0x08:
            grid = (BRIGHT if colors & 0x40 else 0) + (colors & 0x07)
            self._draw_grid(grid, fill_mode=control & 0x80, dots=control & 0x40)
        if control & 0x20:
            self._draw_characters()
            self._draw_minor_systems()

    def end_frame(self):
        """Draw the rest of the frame and collect the collisions."""
        self.render_until(FB_HEIGHT)
        self._overlaps = {m for m in set(self.object_map) if m & (m - 1)}

    def render(self):
        """Draw the whole frame with the current registers."""
        self.begin_frame()
        self.end_frame()

    def ppm(self):
        """Framebuffer as binary PPM (P6), ready for tkinter.PhotoImage."""
        return b"P6 %d %d 255\n" % (FB_WIDTH, FB_HEIGHT) + bytes(self.framebuffer)

    @property
    def framebuffer(self):
        """The picture as RGB bytes (3 per pixel)."""
        return self.to_rgb(self.pixels if self.output is None else self.output)

    @staticmethod
    def to_rgb(pixels):
        rgb = bytearray(len(pixels) * 3)
        for c in range(3):
            rgb[c::3] = pixels.translate(_RGB_PLANES[c])
        return rgb

    def _fill_rect(self, x, y, w, h, color, obj):
        """Fill a rectangle given in 640x480 coordinates (clipped) and mark
        it in the object map with the collision bit ``obj``."""
        x0 = max(x, 0) >> 1
        y0 = max(max(y, 0) >> 1, self.clip_top)
        x1 = min(x + w, SCREEN_WIDTH) >> 1
        y1 = min(min(y + h, SCREEN_HEIGHT) >> 1, self.clip_bottom)
        if x1 <= x0 or y1 <= y0:
            return
        line = bytes((color,)) * (x1 - x0)
        fb = self.pixels
        objects = self.object_map
        table = _OR_TABLES[obj]
        width = x1 - x0
        for row in range(y0, y1):
            o = row * FB_WIDTH + x0
            fb[o:o + width] = line
            objects[o:o + width] = objects[o:o + width].translate(table)

    def _draw_characters(self):
        ram = self.ram
        fill = self._fill_rect
        charset_len = len(CHARSET)
        top, bottom = self.clip_top, self.clip_bottom
        # 0x10-0x3F: 12 single characters, 0x40-0x7F: 4 quads with 4 characters each
        for p in range(0x10, 0x7F, 4):
            dot_y = ram[p]
            if dot_y + 16 <= top or dot_y - 1 >= bottom:
                continue                       # not in the lines being drawn
            dot_x = ram[p + 1] * DOT_WIDTH - DOT_WIDTH
            if p >= 0x40:
                dot_x += ((p - 0x40) // 4 % 4) * 16 * DOT_WIDTH

            pointer = ram[p + 2] | ((ram[p + 3] & 0x01) << 8)
            pointer = (pointer + dot_y // 2) % 0x200
            color = OBJECT + ((ram[p + 3] // 2) & 0x07)

            # A character ends at the end of its 8 byte block in the character
            # ROM; games start in the middle of a block to show only the lower
            # part of a shape (e.g. the cheese in Mousecat).
            # FIX: Java always drew 8 rows and ran into the next character.
            for i in range(8 - pointer % 8):
                row_top = dot_y - 1 + 2 * i            # framebuffer row
                if row_top + 2 <= top or row_top >= bottom:
                    continue
                y = (dot_y + i * DOT_HEIGHT) * DOT_HEIGHT - DOT_HEIGHT
                for col, length in _RUNS_MSB[CHARSET[(pointer + i) % charset_len]]:
                    fill(dot_x + col * DOT_WIDTH, y, length * DOT_WIDTH, 2 * DOT_HEIGHT,
                         color, COLL_CHARS)

    def _draw_minor_systems(self):
        """Draw the 4 sprites."""
        ram = self.ram
        fill = self._fill_rect
        top, bottom = self.clip_top, self.clip_bottom
        for sprite in range(4):
            base = 4 * sprite
            color = OBJECT + ((ram[base + 2] & 0x38) >> 3)
            double = (ram[base + 2] & 0x04) == 0x04
            first = ram[base] - 2
            if first + (32 if double else 16) <= top or first >= bottom:
                continue                       # not in the lines being drawn
            obj = COLL_SPRITE[sprite]
            x0 = (ram[base + 1] - 2) * DOT_WIDTH
            scale = 2 if double else 1
            for row in range(8):
                row_top = first + 2 * row * scale      # framebuffer row
                if row_top + 2 * scale <= top or row_top >= bottom:
                    continue
                y = (ram[base] + row * 2 - DOT_HEIGHT) * DOT_HEIGHT + (row * 2 * DOT_HEIGHT if double else 0)
                for k, length in _RUNS_LSB[ram[0x80 + 8 * sprite + row]]:
                    fill(x0 + k * DOT_WIDTH * scale, y, length * DOT_WIDTH * scale,
                         DOT_HEIGHT * 2 * scale, color, obj)

    def _draw_grid(self, color, fill_mode=False, dots=False):
        ram = self.ram
        fill = self._fill_rect
        left, top = 26, 44
        y_spacer, x_spacer = 24 * 2, 64
        h_width, h_height = DOT_WIDTH * 18, DOT_HEIGHT * 3
        v_width, v_height = DOT_WIDTH * 2, DOT_HEIGHT * 27

        # horizontal segments
        for element in range(0xC0, 0xC9):
            x = left + (element & 0x0F) * x_spacer
            for row in range(8):
                if ram[element] & (1 << row):
                    fill(x, top + y_spacer * row, h_width, h_height, color, COLL_HGRID)
        for element in range(0xD0, 0xD9):
            if ram[element] & 0x01:
                fill(left + (element & 0x0F) * x_spacer, top + y_spacer * 8, h_width, h_height, color,
                     COLL_HGRID)

        # vertical segments; in fill mode ($A0 bit 7) the box to the right of
        # each segment is filled as well
        # FIX: Java tested bit 0x80 twice and never bit 0x08
        width = x_spacer if fill_mode else v_width
        for element in range(0xE0, 0xEA):
            x = left + (element & 0x0F) * x_spacer
            for row in range(8):
                if ram[element] & (1 << row):
                    fill(x, top + y_spacer * row, width, v_height, color, COLL_VGRID)

        # dot grid ($A0 bit 6): a dot at every grid intersection
        if dots:
            for column in range(10):
                for row in range(9):
                    fill(left + column * x_spacer, top + row * y_spacer, v_width, h_height,
                         color, COLL_HGRID)
