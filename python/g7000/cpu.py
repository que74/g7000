"""Intel 8048 CPU of the Philips Videopac G7000 / Magnavox Odyssey2.

Python port of CPU.java.  Instead of one huge ``switch`` the opcodes are
dispatched through a table of 256 small functions (``self.ops``).

Cycle counts and the special G7000 bus behaviour (VDC / external RAM selected
via P13/P14/P16) follow the Java original.  Differences to the Java code are
marked with ``FIX:`` comments.
"""


class CPU:
    def __init__(self, memory, external_ram, vdc_ram, vm):
        self.memory = memory            # program memory (BIOS + game ROM)
        self.external_ram = external_ram
        self.vdc_ram = vdc_ram
        self.vm = vm
        self.internal_ram = [0] * 64     # on-chip RAM of the 8048
        self.stop_it = False             # debug only
        self.ops = self._build_op_table()
        self.reset()

    # ------------------------------------------------------------------ reset
    def reset(self):
        self.pc = 0
        self.a = 5
        self.bus = 0
        self.port1 = 0xFF
        self.port2 = 0xFF
        self.dbf = 0                     # memory bank flip-flop
        self.cy = 0                      # carry           (PSW bit 7)
        self.ac = 0                      # auxiliary carry (PSW bit 6)
        self.f0 = 0                      # flag 0          (PSW bit 5)
        self.bs = 0                      # register bank   (PSW bit 4)
        self.sp = 0                      # stack pointer   (PSW bits 0-2)
        self.f1 = 1
        self.rb = 0                      # register bank offset: 0 or 0x18

        self.timer = 0
        self.timer_prescaler = 0
        self.timer_started = False
        self.event_counter_started = False
        self.timer_flag = False
        self.timer_overflow_flag = False
        self.timer_irq_enabled = False
        self.timer_irq_pending = False

        self.external_irq_enabled = False
        self.external_irq_pending = False
        self.irq = 0                     # 0 = none, 1 = external, 2 = timer in progress

        self.cycles = 1
        self.clock = -2
        self.data = 0                    # operand of the last instruction (debugger)
        self.previous_pc = 0
        self.previous_opcode = 0
        for i in range(64):
            self.internal_ram[i] = 0
        self.vm.select_bank(self.port1)

    # ----------------------------------------------------------------- helpers
    @property
    def psw(self):
        # bit 3 is unused and always reads as 1
        return (self.cy << 7) | (self.ac << 6) | (self.f0 << 5) | (self.bs << 4) | 0x08 | self.sp

    def _set_port1(self, value):
        old = self.port1
        self.port1 = value & 0xFF
        if (old ^ value) & 0x03:          # P10/P11 select the cartridge bank
            self.vm.select_bank(self.port1)

    def _push_pc(self):
        ram = self.internal_ram
        sp = self.sp
        ram[sp * 2 + 8] = self.pc & 0xFF
        # FIX: the stack holds the full 12 bit PC (bits 8-11) plus PSW bits 4-7;
        #      Java mixed the DBF flag into bit 11 of the return address
        ram[sp * 2 + 9] = ((self.pc >> 8) & 0x0F) | (self.psw & 0xF0)
        self.sp = (sp + 1) & 0x07

    def _a11(self):
        """Bit 11 for JMP/CALL: DBF, but always 0 inside an interrupt routine."""
        return 0 if self.irq else self.dbf << 11

    def _set_bank(self, bs):
        self.bs = bs
        self.rb = 0x18 if bs else 0

    # --------------------------------------------------------------- one step
    def step(self):
        """Execute one instruction (CPU.nextStep in the Java original)."""
        pc = self.pc & 0xFFF
        self.pc = pc
        self.previous_pc = pc
        op = self.memory[pc]
        self.previous_opcode = op
        self.ops[op]()

        cycles = self.cycles
        self.clock += cycles
        if self.timer_started:
            self.timer_prescaler += cycles
            if self.timer_prescaler >= 32:
                self.timer += 1
                self.timer_prescaler = 0
                if self.timer > 0xFF:
                    self.timer = 0
                    self.timer_overflow_flag = True
                    self.timer_flag = True   # FIX: Java never set the flag tested by JTF
                    self.trigger_timer_irq()

    # ------------------------------------------------------------- interrupts
    def trigger_external_irq(self):
        if self.external_irq_enabled and self.irq == 0:
            self.irq = 1
            self.external_irq_pending = False
            self._push_pc()
            self.pc = 0x003
        self.cycles = 2

    def trigger_timer_irq(self):
        if self.timer_irq_enabled and self.irq == 0:
            self.irq = 2
            self._push_pc()
            self.timer_irq_pending = False
            self.pc = 0x007
        elif self.timer_irq_enabled:
            # FIX: an overflow during another interrupt was lost; the 8048
            # keeps it pending until RETR (as MAME's mcs48 core does)
            self.timer_irq_pending = True
        self.cycles = 2

    # ------------------------------------------------------------- bus access
    def _read_bus(self, register):
        """MOVX A,@Ri: read VDC or external RAM (or the G7400's EF9341)."""
        vpp = self.vm.vpp
        if vpp is not None and not self.port1 & 0x20 and register & 0x04:
            # P15 low: EF9341 selected, A2 = read, A1 = command, A0 = B/A
            value = vpp.read(register & 0x02, register & 0x01)
            if not self.port1 & 0x10:
                value &= self.external_ram[register]
            return value
        cart = self.vm.cart_data
        if cart is not None and self.port1 & 0x02:
            # Videopac 31/40: P11 high puts ROM byte P20-P23:A0-A7 on the bus
            value = cart[(self.port2 & 0x0F) << 8 | register]
            if not self.port1 & 0x10 and register < 0x80:
                value &= self.external_ram[register]
            return value
        p13 = (self.port1 >> 3) & 1
        p16 = (self.port1 >> 6) & 1
        if p13 == 0 and p16 == 0:
            if register == 0xA2:              # collision register
                return self.vm.vdc.read_collision()
            if register == 0xA4 or register == 0xA5:
                # beam position (FIX: not emulated in Java, games waiting for
                # a scanline looped forever); latched while $A0 bit 1 is set
                if self.vdc_ram[0xA0] & 0x02:
                    return self.vdc_ram[register]
                y, x = self.vm.beam_position()
                return y if register == 0xA4 else x
            vdc = self.vdc_ram
            value = vdc[register]
            if register == 0xA1:              # status register
                h = self.vm.hsync
                if 4 <= h <= 17:
                    vdc[0xA1] |= 0x01
                else:
                    vdc[0xA1] &= 0xFE
                vdc[0xA1] &= 0xF7             # bit 3 is cleared after reading
            return value
        return self.external_ram[register]

    def _write_bus(self, register, value):
        """MOVX @Ri,A: write VDC or external RAM (or the G7400's EF9341)."""
        vpp = self.vm.vpp
        if vpp is not None and not self.port1 & 0x20 and not register & 0x04:
            vpp.write(register & 0x02, register & 0x01, value)
        p13 = (self.port1 >> 3) & 1
        p14 = (self.port1 >> 4) & 1
        if p13 == 0:
            if register < 0xA1 or register == 0xA3 or 0xC0 <= register < 0xF0:
                # display register: draw the lines the beam has passed first
                vdc = self.vm.vdc
                line = self.vm.display_line()
                if line > vdc.rendered_line:
                    vdc.render_until(line)
            if register == 0xA2:
                self.vm.vdc.write_collision(value)   # select objects for collision check
            elif register == 0xA0:            # control register
                # FIX: Java ignored it; needed for the beam position latch
                if value & 0x02:              # every write with bit 1 strobes
                    self.vdc_ram[0xA4], self.vdc_ram[0xA5] = self.vm.beam_position()
                self.vdc_ram[0xA0] = value
            elif 0xA7 <= register <= 0xAA:    # sound (FIX: Java had no working sound)
                self.vm.write_sound(register, value)
            elif register == 0xA3:            # colour register (FIX: ignored in Java)
                self.vdc_ram[0xA3] = value
            elif 0x40 <= register <= 0x7F and (register & 2) == 0:
                # simulate the quads: one write updates all four characters
                register &= 0x71
                if (register & 1) == 0:
                    value &= 0xFE
                vdc = self.vdc_ram
                vdc[register] = value
                vdc[register + 4] = value
                vdc[register + 8] = value
                vdc[register + 12] = value
            else:
                self.vdc_ram[register] = value
        # FIX: Java kept a pointer to "the" RAM that only changed when exactly
        # one of P13/P14 was low, so with both low (4 in 1 Row) VDC writes went
        # to the external RAM.  On the console both chips decode on their own:
        # the VDC with P13 low, the external RAM with P14 and P16 low.
        if p14 == 0 and not self.port1 & 0x40:
            self.external_ram[register] = value

    # --------------------------------------------------------- opcode table
    def _build_op_table(self):
        ops = [None] * 256
        mem = self.memory
        ram = self.internal_ram
        cpu = self

        def fetch():
            """Read the operand byte, leaving pc on the operand."""
            cpu.pc += 1
            cpu.data = mem[cpu.pc & 0xFFF]
            return cpu.data

        def jump_if(cond):
            """Conditional jump within the page of the operand byte."""
            d = fetch()
            if cond:
                cpu.pc = (cpu.pc & 0xF00) | d
            else:
                cpu.pc += 1
            cpu.cycles = 2

        def add(value, carry):
            a = cpu.a
            cpu.ac = 1 if (a & 0x0F) + (value & 0x0F) + carry > 0x0F else 0
            a = a + value + carry
            cpu.cy = 1 if a > 0xFF else 0
            cpu.a = a & 0xFF

        def illegal(op):
            def f():
                cpu.pc += 1
                cpu.cycles = 1
                print(f"0x{op:02x}; ILL - Illegal OpCode")
            return f

        # ----- illegal opcodes
        for op in (0x01, 0x06, 0x0B, 0x22, 0x33, 0x38, 0x3B, 0x63, 0x66, 0x73, 0x82,
                   0x87, 0x8B, 0x9B, 0xA2, 0xA6, 0xB7, 0xC0, 0xC1, 0xC2, 0xC3, 0xD6,
                   0xE0, 0xE1, 0xE2, 0xF3):
            ops[op] = illegal(op)

        # ----- NOP
        def nop():
            cpu.pc += 1
            cpu.cycles = 1
        ops[0x00] = nop

        # ----- accumulator
        def outl_bus():
            cpu.pc += 1
            cpu.bus = cpu.a
            cpu.cycles = 2
        ops[0x02] = outl_bus

        def add_imm():
            d = fetch(); cpu.pc += 1
            add(d, 0); cpu.cycles = 2
        ops[0x03] = add_imm

        def addc_imm():
            d = fetch(); cpu.pc += 1
            add(d, cpu.cy); cpu.cycles = 2
        ops[0x13] = addc_imm

        def dec_a():
            cpu.pc += 1; cpu.a = (cpu.a - 1) & 0xFF; cpu.cycles = 1
        ops[0x07] = dec_a

        def inc_a():
            cpu.pc += 1; cpu.a = (cpu.a + 1) & 0xFF; cpu.cycles = 1
        ops[0x17] = inc_a

        def clr_a():
            cpu.pc += 1; cpu.a = 0; cpu.cycles = 1
        ops[0x27] = clr_a

        def cpl_a():
            cpu.pc += 1; cpu.a = ~cpu.a & 0xFF; cpu.cycles = 1
        ops[0x37] = cpl_a

        def swap_a():
            cpu.pc += 1
            cpu.a = ((cpu.a << 4) & 0xF0) | ((cpu.a >> 4) & 0x0F)
            cpu.cycles = 1
        ops[0x47] = swap_a

        def da_a():
            cpu.pc += 1
            a = cpu.a
            if (a & 0x0F) > 0x09 or cpu.ac == 1:
                a += 0x06
                if a > 0xFF:
                    cpu.cy = 1
                    a &= 0xFF
            if ((a & 0xF0) >> 4) > 0x09 or cpu.cy == 1:
                cpu.cy = 1
                a += 0x60
            cpu.a = a & 0xFF               # FIX: Java did not mask the result
            cpu.cycles = 1
        ops[0x57] = da_a

        def rrc_a():
            cpu.pc += 1
            low = cpu.a & 0x01
            cpu.a = (cpu.a >> 1) | (0x80 if cpu.cy else 0)
            cpu.cy = low
            cpu.cycles = 1
        ops[0x67] = rrc_a

        def rr_a():
            cpu.pc += 1
            cpu.a = (cpu.a >> 1) | ((cpu.a & 1) << 7)
            cpu.cycles = 1
        ops[0x77] = rr_a

        def rl_a():
            cpu.pc += 1
            cpu.a = ((cpu.a << 1) & 0xFF) | (cpu.a >> 7)
            cpu.cycles = 1                 # FIX: Java kept the previous cycle count
        ops[0xE7] = rl_a

        def rlc_a():
            cpu.pc += 1
            old = cpu.cy
            cpu.cy = (cpu.a >> 7) & 1
            cpu.a = ((cpu.a << 1) & 0xFF) | old
            cpu.cycles = 1
        ops[0xF7] = rlc_a

        def orl_imm():
            d = fetch(); cpu.pc += 1; cpu.a |= d; cpu.cycles = 2
        ops[0x43] = orl_imm

        def anl_imm():
            d = fetch(); cpu.pc += 1; cpu.a &= d; cpu.cycles = 2
        ops[0x53] = anl_imm

        def xrl_imm():
            d = fetch(); cpu.pc += 1; cpu.a ^= d; cpu.cycles = 2
        ops[0xD3] = xrl_imm

        def mov_a_imm():
            d = fetch(); cpu.pc += 1; cpu.a = d; cpu.cycles = 2
        ops[0x23] = mov_a_imm

        # ----- register (Rn) and indirect (@Ri) instructions
        for r in range(8):
            def inc_r(r=r):
                cpu.pc += 1
                i = r + cpu.rb
                ram[i] = (ram[i] + 1) & 0xFF
                cpu.cycles = 1
            ops[0x18 + r] = inc_r

            def dec_r(r=r):
                cpu.pc += 1
                i = r + cpu.rb
                ram[i] = (ram[i] - 1) & 0xFF
                cpu.cycles = 1
            ops[0xC8 + r] = dec_r

            def xch_a_r(r=r):
                cpu.pc += 1
                i = r + cpu.rb
                cpu.a, ram[i] = ram[i], cpu.a
                cpu.cycles = 1
            ops[0x28 + r] = xch_a_r

            def orl_a_r(r=r):
                cpu.pc += 1; cpu.a |= ram[r + cpu.rb]; cpu.cycles = 1
            ops[0x48 + r] = orl_a_r

            def anl_a_r(r=r):
                cpu.pc += 1; cpu.a &= ram[r + cpu.rb]; cpu.cycles = 1
            ops[0x58 + r] = anl_a_r

            def add_a_r(r=r):
                cpu.pc += 1; add(ram[r + cpu.rb], 0); cpu.cycles = 1
            ops[0x68 + r] = add_a_r

            def addc_a_r(r=r):
                cpu.pc += 1; add(ram[r + cpu.rb], cpu.cy); cpu.cycles = 1
            ops[0x78 + r] = addc_a_r

            def mov_r_a(r=r):
                cpu.pc += 1; ram[r + cpu.rb] = cpu.a; cpu.cycles = 1
            ops[0xA8 + r] = mov_r_a

            def mov_r_imm(r=r):
                d = fetch(); cpu.pc += 1; ram[r + cpu.rb] = d; cpu.cycles = 2
            ops[0xB8 + r] = mov_r_imm

            def xrl_a_r(r=r):
                cpu.pc += 1; cpu.a ^= ram[r + cpu.rb]; cpu.cycles = 1
            ops[0xD8 + r] = xrl_a_r

            def djnz(r=r):
                i = r + cpu.rb
                ram[i] = (ram[i] - 1) & 0xFF
                jump_if(ram[i] != 0)
            ops[0xE8 + r] = djnz

            def mov_a_r(r=r):
                cpu.pc += 1; cpu.a = ram[r + cpu.rb]; cpu.cycles = 1
            ops[0xF8 + r] = mov_a_r

        for r in range(2):
            def inc_ind(r=r):
                cpu.pc += 1
                i = ram[r + cpu.rb] & 0x3F
                ram[i] = (ram[i] + 1) & 0xFF
                cpu.cycles = 1
            ops[0x10 + r] = inc_ind

            def xch_a_ind(r=r):
                cpu.pc += 1
                i = ram[r + cpu.rb] & 0x3F
                cpu.a, ram[i] = ram[i], cpu.a
                cpu.cycles = 1
            ops[0x20 + r] = xch_a_ind

            def xchd_a_ind(r=r):
                cpu.pc += 1
                i = ram[r + cpu.rb] & 0x3F
                a = cpu.a
                cpu.a = (a & 0xF0) | (ram[i] & 0x0F)
                ram[i] = (ram[i] & 0xF0) | (a & 0x0F)
                cpu.cycles = 1             # FIX: Java kept the previous cycle count
            ops[0x30 + r] = xchd_a_ind

            def orl_a_ind(r=r):
                cpu.pc += 1; cpu.a |= ram[ram[r + cpu.rb] & 0x3F]; cpu.cycles = 1
            ops[0x40 + r] = orl_a_ind

            def anl_a_ind(r=r):
                cpu.pc += 1; cpu.a &= ram[ram[r + cpu.rb] & 0x3F]; cpu.cycles = 1
            ops[0x50 + r] = anl_a_ind

            def add_a_ind(r=r):
                cpu.pc += 1; add(ram[ram[r + cpu.rb] & 0x3F], 0); cpu.cycles = 1
            ops[0x60 + r] = add_a_ind

            def addc_a_ind(r=r):
                cpu.pc += 1; add(ram[ram[r + cpu.rb] & 0x3F], cpu.cy); cpu.cycles = 1
            ops[0x70 + r] = addc_a_ind

            def movx_a_ind(r=r):
                cpu.pc += 1; cpu.a = cpu._read_bus(ram[r + cpu.rb]); cpu.cycles = 2
            ops[0x80 + r] = movx_a_ind

            def movx_ind_a(r=r):
                cpu.pc += 1; cpu._write_bus(ram[r + cpu.rb], cpu.a); cpu.cycles = 2
            ops[0x90 + r] = movx_ind_a

            def mov_ind_a(r=r):
                cpu.pc += 1; ram[ram[r + cpu.rb] & 0x3F] = cpu.a; cpu.cycles = 1
            ops[0xA0 + r] = mov_ind_a

            def mov_ind_imm(r=r):
                d = fetch(); cpu.pc += 1; ram[ram[r + cpu.rb] & 0x3F] = d; cpu.cycles = 2
            ops[0xB0 + r] = mov_ind_imm

            def xrl_a_ind(r=r):               # FIX: missing in Java ("fixme")
                cpu.pc += 1; cpu.a ^= ram[ram[r + cpu.rb] & 0x3F]; cpu.cycles = 1
            ops[0xD0 + r] = xrl_a_ind

            def mov_a_ind(r=r):
                cpu.pc += 1; cpu.a = ram[ram[r + cpu.rb] & 0x3F]; cpu.cycles = 1
            ops[0xF0 + r] = mov_a_ind

        # ----- JMP / CALL (8 pages each)
        for page in range(8):
            def jmp(page=page):
                cpu.data = mem[(cpu.pc + 1) & 0xFFF]
                cpu.pc = cpu.data | (page << 8) | cpu._a11()
                cpu.cycles = 2
            ops[0x04 + page * 0x20] = jmp

            def call(page=page):
                d = fetch()
                cpu.pc += 1
                cpu._push_pc()
                cpu.pc = cpu._a11() | (page << 8) | d
                cpu.cycles = 2
            ops[0x14 + page * 0x20] = call

            def jb(bit=1 << page):
                jump_if(cpu.a & bit)
            ops[0x12 + page * 0x20] = jb

        def ret():
            cpu.sp = (cpu.sp - 1) & 0x07
            sp = cpu.sp
            cpu.pc = ((ram[sp * 2 + 9] & 0x0F) << 8) | ram[sp * 2 + 8]   # FIX: no DBF
            cpu.cycles = 2
        ops[0x83] = ret

        def retr():
            # FIX: Java read the stack before wrapping the stack pointer
            cpu.sp = (cpu.sp - 1) & 0x07
            sp = cpu.sp
            hi = ram[sp * 2 + 9]
            cpu.pc = ((hi & 0x0F) << 8) | ram[sp * 2 + 8]                # FIX: no DBF
            cpu.cy = (hi >> 7) & 1
            cpu.ac = (hi >> 6) & 1
            cpu.f0 = (hi >> 5) & 1
            cpu._set_bank((hi >> 4) & 1)
            cpu.irq = 0
            cpu.cycles = 2
        ops[0x93] = retr

        def jmpp():
            page = cpu.pc & 0xF00
            cpu.pc = page | mem[page | cpu.a]
            cpu.cycles = 2
        ops[0xB3] = jmpp

        # ----- conditional jumps
        ops[0x16] = lambda: _jtf()

        def _jtf():
            jump_if(cpu.timer_flag)
            cpu.timer_flag = False

        def jnt0():                           # FIX: Java did not advance the pc (endless loop)
            jump_if(not cpu.vm.read_t0())
        ops[0x26] = jnt0

        def jt0():
            jump_if(cpu.vm.read_t0()); cpu.cycles = 1
        ops[0x36] = jt0

        def jnt1():                           # FIX: missing in Java ("fixme")
            jump_if(not cpu.vm.read_t1())
        ops[0x46] = jnt1

        def jt1():
            jump_if(cpu.vm.read_t1()); cpu.cycles = 1
        ops[0x56] = jt1

        ops[0x76] = lambda: jump_if(cpu.f1 == 1)        # JF1
        ops[0xB6] = lambda: jump_if(cpu.f0 == 1)        # JF0
        ops[0x86] = lambda: jump_if(cpu.external_irq_pending)  # JNI   FIX: missing in Java
        ops[0x96] = lambda: jump_if(cpu.a != 0)         # JNZ
        ops[0xC6] = lambda: jump_if(cpu.a == 0)         # JZ
        ops[0xE6] = lambda: jump_if(cpu.cy != 1)        # JNC
        ops[0xF6] = lambda: jump_if(cpu.cy == 1)        # JC

        # ----- flags, banks, interrupts, timer
        def simple(action, cycles=1):
            def f():
                cpu.pc += 1
                action()
                cpu.cycles = cycles
            return f

        def _set(attr, value):
            return lambda: setattr(cpu, attr, value)

        ops[0x05] = simple(_set("external_irq_enabled", True))     # EN I
        ops[0x15] = simple(_set("external_irq_enabled", False))    # DIS I
        ops[0x25] = simple(_set("timer_irq_enabled", True))        # EN TCNTI

        def dis_tcnti():
            cpu.timer_irq_enabled = False
            cpu.timer_irq_pending = False
        ops[0x35] = simple(dis_tcnti)

        def strt_cnt():
            cpu.event_counter_started = True
            cpu.timer_started = False
        ops[0x45] = simple(strt_cnt)

        def strt_t():
            cpu.timer_started = True
            cpu.event_counter_started = False
        ops[0x55] = simple(strt_t)

        def stop_tcnt():
            cpu.timer_started = False
            cpu.event_counter_started = False
        ops[0x65] = simple(stop_tcnt)

        ops[0x42] = simple(lambda: setattr(cpu, "a", cpu.timer))   # MOV A,T
        ops[0x62] = simple(lambda: setattr(cpu, "timer", cpu.a))   # MOV T,A
        ops[0x75] = simple(lambda: None)                           # ENT0 CLK  FIX: missing in Java

        ops[0x85] = simple(_set("f0", 0))                          # CLR F0
        ops[0x95] = simple(lambda: setattr(cpu, "f0", cpu.f0 ^ 1)) # CPL F0
        ops[0xA5] = simple(_set("f1", 0))                          # CLR F1
        ops[0xB5] = simple(lambda: setattr(cpu, "f1", cpu.f1 ^ 1)) # CPL F1
        ops[0x97] = simple(_set("cy", 0))                          # CLR C
        ops[0xA7] = simple(lambda: setattr(cpu, "cy", cpu.cy ^ 1)) # CPL C
        ops[0xC5] = simple(lambda: cpu._set_bank(0))               # SEL RB0
        ops[0xD5] = simple(lambda: cpu._set_bank(1))               # SEL RB1
        ops[0xE5] = simple(_set("dbf", 0))                         # SEL MB0

        # FIX: Java refused SEL MB1 inside an interrupt routine and printed "0xf5".
        # On the 8048 the flag is always set; it only takes effect with the next
        # JMP/CALL outside the interrupt routine (see _a11).
        ops[0xF5] = simple(_set("dbf", 1))

        def mov_a_psw():                       # FIX: missing in Java ("fixme")
            cpu.a = cpu.psw
        ops[0xC7] = simple(mov_a_psw)

        def mov_psw_a():                       # FIX: missing in Java ("fixme")
            a = cpu.a
            cpu.cy = (a >> 7) & 1
            cpu.ac = (a >> 6) & 1
            cpu.f0 = (a >> 5) & 1
            cpu._set_bank((a >> 4) & 1)
            cpu.sp = a & 0x07
        ops[0xD7] = simple(mov_psw_a)

        # ----- ports and bus
        def ins_a_bus():
            cpu.pc += 1
            p1 = cpu.port1
            cpu.a = cpu.vm.read_bus((p1 >> 2) & 1, (p1 >> 3) & 1, (p1 >> 4) & 1, cpu.port2)
            cpu.cycles = 2
        ops[0x08] = ins_a_bus

        ops[0x09] = simple(lambda: setattr(cpu, "a", cpu.port1), 2)         # IN A,P1
        ops[0x0A] = simple(lambda: setattr(cpu, "a", cpu.vm.read_port2(cpu.port1, cpu.port2)), 2)  # IN A,P2
        ops[0x39] = simple(lambda: cpu._set_port1(cpu.vm.write_port1(cpu.a)), 2)  # OUTL P1,A
        ops[0x3A] = simple(lambda: setattr(cpu, "port2", cpu.a), 2)         # OUTL P2,A

        def imm_op(action):
            def f():
                d = fetch()
                cpu.pc += 1
                action(d)
                cpu.cycles = 2
            return f

        ops[0x88] = imm_op(lambda d: setattr(cpu, "bus", cpu.bus | d))      # ORL BUS,#  FIX
        ops[0x89] = imm_op(lambda d: cpu._set_port1(cpu.port1 | d))         # ORL P1,#
        ops[0x8A] = imm_op(lambda d: setattr(cpu, "port2", cpu.port2 | d))  # ORL P2,#
        ops[0x98] = imm_op(lambda d: setattr(cpu, "bus", cpu.bus & d))      # ANL BUS,#  FIX
        ops[0x99] = imm_op(lambda d: cpu._set_port1(cpu.port1 & d))         # ANL P1,#
        ops[0x9A] = imm_op(lambda d: setattr(cpu, "port2", cpu.port2 & d))  # ANL P2,#   FIX

        # 8243 port expander P4-P7 (only in the G7400): MOVD / ORLD / ANLD
        # FIX: Java stopped with "fixme".  The 8048 sends the operation and
        # then the data over P20-P23, so the low nibble of P2 is changed.
        expander = self.expander = [0x0F] * 4

        def expander_op(port, combine):
            def op():
                cpu.pc += 1
                value = combine(expander[port], cpu.a & 0x0F) & 0x0F
                expander[port] = value
                cpu.port2 = (cpu.port2 & 0xF0) | (cpu.a & 0x0F)
                cpu.vm.write_expander(port, value)
                cpu.cycles = 2
            return op

        def movd_read(port):
            def op():
                cpu.pc += 1
                cpu.a = expander[port]
                cpu.port2 = (cpu.port2 & 0xF0) | 0x0F
                cpu.cycles = 2
            return op

        for port in range(4):
            ops[0x0C + port] = movd_read(port)                          # MOVD A,Pp
            ops[0x3C + port] = expander_op(port, lambda old, a: a)      # MOVD Pp,A
            ops[0x8C + port] = expander_op(port, lambda old, a: old | a)  # ORLD Pp,A
            ops[0x9C + port] = expander_op(port, lambda old, a: old & a)  # ANLD Pp,A

        # ----- MOVP
        def movp():
            cpu.pc += 1
            cpu.a = mem[(cpu.pc & 0xF00) | cpu.a]
            cpu.cycles = 2
        ops[0xA3] = movp

        def movp3():
            cpu.pc += 1
            cpu.a = mem[cpu.a | 0x300]
            cpu.cycles = 2
        ops[0xE3] = movp3

        missing = [i for i, f in enumerate(ops) if f is None]
        assert not missing, f"opcodes without implementation: {missing}"
        return ops

    # ------------------------------------------------------------ debug output
    def debug(self, registers=False, internal_ram=False, external_ram=False, vdc=False):
        ram = self.internal_ram
        if registers:
            print(f"\t\tPC:0x{self.pc:04x}  A:{self.a:02X}h  BUS:{self.bus:02X}h  DBF:{self.dbf}  "
                  f"T:{self.timer:02X}h\tF1:{self.f1:x}")
            print(f"\t\tPSW:{self.psw:02x}h (CY:{self.cy} AC:{self.ac} F0:{self.f0} BS:{self.bs} "
                  f"SP:{self.sp})")
            print("\t\t" + " ".join(f"R{i}: {ram[i]:02X}h" for i in range(8)))
            print("\t\t" + " ".join(f"R{i}':{ram[i + 0x18]:02X}h" for i in range(8)))
            print(f"\t\tP1:{self.port1:02X}h  P2:{self.port2:02X}h")
            print(f"\t\textIRQEnabled: {self.external_irq_enabled}   clock: {self.clock}")
        if internal_ram:
            _dump("internalRAM", ram, 8)
        if external_ram:
            _dump("externalRAM", self.external_ram, 16)
        if vdc:
            _dump("VDC", self.vdc_ram, 16)


def _dump(title, data, width):
    print(f"\n\t\t{title} ", end="")
    for i, value in enumerate(data):
        if i % width == 0:
            print(f"\n\t\t0x{i:02x}: ", end="")
        print(f"{value:02x} ", end="")
    print()
