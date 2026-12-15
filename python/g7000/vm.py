"""Virtual machine: glues CPU, VDC, RAM, keyboard and sound together.

Python port of VirtualMachine.java.  The Java version ran its own thread;
here ``run_frame()`` emulates exactly one video frame and is called by the
Tkinter GUI (or by a headless loop).

Timing (PAL):
    XTAL 5.91 MHz, one CPU cycle = 15 XTAL periods = 2.538 us
    50 frames per second -> 7825 cycles per frame (313 lines, 25 cycles per line)
"""

import hashlib
import zlib

from .cpu import CPU
from .debugger import Debugger
from .sound import SoundSystem
from .vdc import VDC
from .vpp import VPP

VSYNC = 7825        # cycles per frame
VBI = 625           # vertical blank interval (50 lines)
HSYNC = 25          # cycles per line
# lines between the VBLANK interrupt and the first visible line: 313 PAL lines,
# of which about 240 are visible (as on NTSC).  Mousecat needs this: its timer
# interrupt rewrites the character registers between the playfield and the score.
DISPLAY_START = VSYNC // HSYNC - 240        # = 73
# the event counter (T1) counts the lines from DISPLAY_START on
EVENT_COUNT_VSYNC = VSYNC - DISPLAY_START * HSYNC

KEY_MIN_FRAMES = 5      # a short key tap is held for at least 5 frames (100 ms)

ADDRESS_SPACE = 0x1000   # the 8048 addresses 4 KB of program memory
BIOS_SIZE = 0x400
BANK_SIZE = 0x800        # one cartridge bank

# MD5 of BIOS images of the Videopac+ G7400; with one of these the console has
# the additional EF9340/41 video chip and the 8243 port expander
G7400_BIOS_MD5 = {
    "c500ff71236068e0dc0d0603d265ae76",     # Philips Videopac+ G7400
}


# CRC32 of the Videopac 31/40 cartridges (Musician, 4 in 1 Row / 4 en 1 Ligne):
# their program ROM is not bank switched, the data in the whole 4 KB ROM is
# read through the bus (MOVX) while P11 is high, 256 bytes selected by P20-P23
# (MAME bus/odyssey2/4in1.cpp, "o2_4in1")
CART_4IN1_CRC = {0x3BFEF56B, 0x9B5E9356, 0xAFB23F89}


def bios_model(path):
    """"G7000" or "G7400" for a BIOS file (by its MD5), "?" if unreadable."""
    try:
        with open(path, "rb") as f:
            digest = hashlib.md5(f.read()).hexdigest()
    except OSError:
        return "?"
    return "G7400" if digest in G7400_BIOS_MD5 else "G7000"


class VirtualMachine:
    def __init__(self, bios_path, rom_path, trace=False):
        self.bios_path = bios_path
        self.rom_path = rom_path
        self.trace = trace

        self.external_ram = [0] * 256       # P13=1, P14=0
        self.left_joystick = 0xFF
        self.right_joystick = 0xFF
        self.bus = 0xFF

        self.vsync = VSYNC
        self.hsync = HSYNC
        self.frame = 0

        self.keys_held = set()          # (row, column) of the keys held down
        self.keys_hold_until = {}       # (row, column) -> frame until a tap is held
        self.keys_active = {}           # row -> column, valid for the current frame

        memory = self.load_memory()
        self.vdc = VDC()
        self.cpu = CPU(memory, self.external_ram, self.vdc.ram, self)
        self.sound = SoundSystem()
        self.sound.on_empty = self._sound_register_empty
        self.audio = None                   # AudioOutput, set by the GUI
        self.debugger = Debugger()
        # Videopac+ G7400: EF9340/41 video chip, chosen by the BIOS image
        self.vpp = VPP() if self.model == "G7400" else None
        self.high_score = None              # HighScoreKeeper, set by the GUI

    # ----------------------------------------------------------------- loading
    def load_memory(self):
        """Build the 4 KB program memory and one memory image per cartridge bank.

        Memory map (Dan Boris, "Odyssey 2 Technical Specs", 2.0):
            $000-$3FF  BIOS (internal ROM of the 8048)
            $400-$FFF  cartridge; it uses A0-A9 and A11 but not A10, so
                       $400-$7FF -> bank offset $000-$3FF
                       $800-$BFF -> bank offset $400-$7FF
                       $C00-$FFF -> bank offset $400-$7FF (mirror)
        Cartridges bigger than 2 KB consist of 2 KB banks selected with
        P10 (4 KB) or P10/P11 (8 KB).

        FIX: Java appended the ROM file directly behind the BIOS, which only
        works for 2 KB cartridges.
        """
        with open(self.bios_path, "rb") as f:
            bios = f.read()
        with open(self.rom_path, "rb") as f:
            game = f.read()
        self.rom_crc = zlib.crc32(game)
        self.model = "G7400" if hashlib.md5(bios).hexdigest() in G7400_BIOS_MD5 else "G7000"
        print(f"BIOS: {len(bios)} bytes ({self.model}), game: {len(game)} bytes")

        bios = list(bios[:BIOS_SIZE].ljust(BIOS_SIZE, b"\0"))
        self.cart_data = None
        if len(game) == 0x1000 and zlib.crc32(game) in CART_4IN1_CRC:
            # Videopac 31/40: $400-$FFF is the ROM as it is, no banks
            print("cartridge type: Videopac 31/40 (data ROM on the bus)")
            self.cart_data = list(game)
            self.banks = [bios + list(game[BIOS_SIZE:])]
            self.bank_mask = 0
            self.bank = None
            self.memory = list(self.banks[0])
            return self.memory
        if len(game) < BANK_SIZE:                    # small ROMs are mirrored
            game = (game * (BANK_SIZE // max(len(game), 1) + 1))[:BANK_SIZE]
        bank_count = 1
        while bank_count * BANK_SIZE < len(game) and bank_count < 4:
            bank_count *= 2
        game = game[:bank_count * BANK_SIZE].ljust(bank_count * BANK_SIZE, b"\0")

        self.banks = []
        for i in range(bank_count):
            bank = list(game[i * BANK_SIZE:(i + 1) * BANK_SIZE])
            self.banks.append(bios + bank[:0x400] + bank[0x400:] + bank[0x400:])
        self.bank_mask = bank_count - 1
        self.bank = None
        self.memory = list(self.banks[-1])
        return self.memory

    def select_bank(self, port1):
        """Called by the CPU when P10/P11 change."""
        bank = port1 & self.bank_mask
        if bank != self.bank:
            self.bank = bank
            self.memory[BIOS_SIZE:] = self.banks[bank][BIOS_SIZE:]

    def reset(self):
        self.keys_held.clear()
        self.keys_hold_until.clear()
        self.cpu.reset()

    # --------------------------------------------------------------- one frame
    def run_frame(self):
        cpu = self.cpu
        vdc_ram = self.vdc.ram
        step = cpu.step
        trace = self.trace

        self._update_keys()
        self.vdc.begin_frame()

        # "bit 3 of A1 is kept high until A1 has been read" (Rene_G7400)
        vdc_ram[0xA1] |= 0x08

        if trace:
            self._run_traced()
        else:
            self._run_fast()

        cpu.external_irq_pending = True      # VBLANK interrupt for the next frame
        samples = self.sound.end_frame()
        if self.audio is not None:
            self.audio.write(samples)
        self.vdc.end_frame()
        if self.vpp is not None:
            self.vdc.output = self.vpp.mix(self.vdc.pixels)
            self.vpp.end_frame()
        self.frame += 1
        if self.high_score is not None:
            self.high_score.frame()

    def write_expander(self, port, value):
        """MOVD/ORLD/ANLD Pp,A: 8243 port expander, port = 0-3 for P4-P7.
        Only the G7400 has one (colour mix of the two video chips)."""
        if self.vpp is not None:
            self.vpp.write_expander(port, value)

    def _run_traced(self):
        """Frame loop with the debugger trace (slow)."""
        cpu = self.cpu
        self.vsync = VSYNC
        self.hsync = HSYNC
        while self.vsync > 0:
            if self.hsync <= 0:
                self.hsync = HSYNC if self.hsync == 0 else HSYNC - 1
                if cpu.event_counter_started and self.vsync <= EVENT_COUNT_VSYNC:
                    self._count_event()

            cpu.step()
            self.debugger.print_step(cpu)

            cycles = cpu.cycles
            self.vsync -= cycles
            self.hsync -= cycles

            if cpu.external_irq_pending:
                cpu.trigger_external_irq()
            if cpu.timer_irq_pending:
                cpu.trigger_timer_irq()

    def _run_fast(self):
        """Same as _run_traced, with CPU.step inlined and the hot values in
        local variables: this loop runs about 4500 times per frame and is
        where most of the time goes."""
        cpu = self.cpu
        mem = cpu.memory               # bank switching changes it in place
        ops = cpu.ops
        vsync = VSYNC
        hsync = HSYNC
        while vsync > 0:
            if hsync <= 0:
                hsync = HSYNC if hsync == 0 else HSYNC - 1
                if cpu.event_counter_started and vsync <= EVENT_COUNT_VSYNC:
                    self._count_event()
            # the instruction may read the beam position or write sound
            self.vsync = vsync
            self.hsync = hsync

            pc = cpu.pc & 0xFFF
            cpu.pc = pc
            ops[mem[pc]]()

            cycles = cpu.cycles
            if cpu.timer_started:
                prescaler = cpu.timer_prescaler + cycles
                if prescaler >= 32:
                    cpu.timer_prescaler = 0
                    if cpu.timer == 0xFF:
                        cpu.timer = 0
                        cpu.timer_overflow_flag = True
                        cpu.timer_flag = True
                        cpu.trigger_timer_irq()
                        cycles = cpu.cycles    # as in CPU.step: the IRQ sets it
                    else:
                        cpu.timer += 1
                else:
                    cpu.timer_prescaler = prescaler
            vsync -= cycles
            hsync -= cycles

            if cpu.external_irq_pending:
                cpu.trigger_external_irq()
            if cpu.timer_irq_pending:
                cpu.trigger_timer_irq()
        self.vsync = vsync
        self.hsync = hsync

    def _count_event(self):
        """STRT CNT: the 8048 counts falling edges on T1.  T1 is HBLANK or
        VBLANK of the VDC, so outside VBLANK the counter advances once per
        line.  G7400 games use it to find a scanline.
        FIX: Java only printed "Event Counter is started"."""
        cpu = self.cpu
        if cpu.timer == 0xFF:
            cpu.timer = 0
            cpu.timer_overflow_flag = True
            cpu.timer_flag = True
            cpu.trigger_timer_irq()
        else:
            cpu.timer += 1

    # ------------------------------------------------------------------ sound
    def write_sound(self, register, value):
        """CPU writes a sound register ($A7-$AA)."""
        self.vdc.ram[register] = value
        if register != 0xAA:
            self.vdc.ram[0xA1] &= ~0x04 & 0xFF          # sound register no longer empty
        self.sound.write_register(register, value, VSYNC - self.vsync)

    def _sound_register_empty(self):
        self.vdc.ram[0xA1] |= 0x04                      # $A1 bit 2: sound register empty
        if self.vdc.ram[0xA0] & 0x04:                   # $A0 bit 2: sound interrupt
            self.cpu.external_irq_pending = True

    # ------------------------------------------------------------ bus and pins
    def read_bus(self, p12, p13, p14, port2):
        """INS A,BUS: read the joysticks."""
        self.bus = 0xFF
        if p13 == 1 and p14 == 1 and p12 == 0:      # VDC and RAM off, keyboard scanner on
            if (port2 & 0x07) == 0:                 # !P20 && !P21 && !P22
                self.bus = self.right_joystick
            else:
                self.bus = self.left_joystick
        return self.bus

    def beam_position(self):
        """Current (scanline, x) of the electron beam for $A4/$A5.

        A frame starts with the vertical blank; the visible lines are
        counted from DISPLAY_START.
        """
        line = self.display_line() % (VSYNC // HSYNC)
        x = (HSYNC - self.hsync) * 228 // HSYNC
        return line & 0xFF, max(0, min(x, 0xFF))

    def display_line(self):
        """Visible line the beam is on (negative during vertical blank)."""
        return (VSYNC - self.vsync) // HSYNC - DISPLAY_START

    def read_t1(self):
        # NOTE: inaccurate ("Stimmt nicht" in the Java code).  The expression
        # (vsync + 1 % 25 == 0) is kept as it behaved in Java: vsync + 1 == 0.
        return (self.vsync > (VSYNC - VBI)
                or self.vsync % 25 == 0
                or self.vsync + 1 == 0)

    def read_t0(self):
        return False

    def write_port1(self, value):
        return value

    # ------------------------------------------------------------------- input
    def set_left_joystick(self, value):
        self.left_joystick = value

    def set_right_joystick(self, value):
        self.right_joystick = value

    # keyboard (Dan Boris, "Odyssey 2 Technical Specs", 1.2 and appendix A):
    # the BIOS writes a row number (0-5) to P20-P22 and reads P2 with P12 = 0.
    # P24 = 0 means "a key in this row is pressed", P25-P27 hold its column
    # (inverted: column 0 reads as 7).
    # FIX: Java forced a fixed value into P2 regardless of the scanned row, so
    # the BIOS always found the key in row 0 (digits) and letters were lost.
    def key_down(self, row, column):
        self.keys_held.add((row, column))
        self.keys_hold_until[(row, column)] = self.frame + KEY_MIN_FRAMES

    def key_up(self, row, column):
        self.keys_held.discard((row, column))

    def tap_key(self, row, column):
        """Press and release a key (it stays down for KEY_MIN_FRAMES)."""
        self.key_down(row, column)
        self.key_up(row, column)

    def _update_keys(self):
        frame = self.frame
        for key, until in list(self.keys_hold_until.items()):
            if until <= frame and key not in self.keys_held:
                del self.keys_hold_until[key]
        active = {}
        for row, column in sorted(self.keys_held | set(self.keys_hold_until)):
            active.setdefault(row, column)
        self.keys_active = active

    def read_port2(self, port1, port2):
        """IN A,P2: port latch combined with the keyboard scanner."""
        if port1 & 0x04:                                # P12 = 1: scanner off
            return port2
        column = self.keys_active.get(port2 & 0x07)
        keyboard = 0xF0 if column is None else (7 - column) << 5
        return (port2 & 0x0F) | (port2 & keyboard)
