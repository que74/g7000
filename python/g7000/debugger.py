"""Debugger output (port of Debugger.java): disassembly of executed
instructions and names of the BIOS routines."""

MNEMONICS = (
    'NOP', 'ILL', 'OUTL BUS,A', 'ADD A,#',  # 00-03
    'JMP $0', 'EN I', 'ILL', 'DEC A',  # 04-07
    'INS A,BUS', 'IN A,P1', 'IN A,P2', 'ILL',  # 08-0B
    'MOVD A,P4', 'MOVD A,P5', 'MOVD A,P6', 'MOVD A,P7',  # 0C-0F
    'INC @R0', 'INC @R1', 'JB0 $', 'ADDC A,#',  # 10-13
    'CALL $', 'DIS I', 'JTF $', 'INC A',  # 14-17
    'INC R0', 'INC R1', 'INC R2', 'INC R3',  # 18-1B
    'INC R4', 'INC R5', 'INC R6', 'INC R7',  # 1C-1F
    'XCH A,@R0', 'XCH A,@R1', 'ILL', 'MOV A,#',  # 20-23
    'JMP $1', 'EN TCNTI', 'JNT0 $', 'CLR A',  # 24-27
    'XCH A,R0', 'XCH A,R1', 'XCH A,R2', 'XCH A,R3',  # 28-2B
    'XCH A,R4', 'XCH A,R5', 'XCH A,R6', 'XCH A,R7',  # 2C-2F
    'XCHD A,@R0', 'XCHD A,@R1', 'JB1 $', 'ILL',  # 30-33
    'CALL $', 'DIS TCNTI', 'JT0 $', 'CPL A',  # 34-37
    'ILL', 'OUTL P1,A', 'OUTL P2,A', 'ILL',  # 38-3B
    'MOVD P4,A', 'MOVD P5,A', 'MOVD P6,A', 'MOVD P7,A',  # 3C-3F
    'ORL A,@R0', 'ORL A,@R1', 'MOV A,T', 'ORL A,#',  # 40-43
    'JMP $2', 'STRT CNT', 'JNT1 $', 'SWAP',  # 44-47
    'ORL A,R0', 'ORL A,R1', 'ORL A,R2', 'ORL A,R3',  # 48-4B
    'ORL A,R4', 'ORL A,R5', 'ORL A,R6', 'ORL A,R7',  # 4C-4F
    'ANL A,@R0', 'ANL A,@R1', 'JB2 $', 'ANL A,#',  # 50-53
    'CALL $', 'STRT T', 'JT1 $', 'ILL',  # 54-57
    'ANL A,R0', 'ANL A,R1', 'ANL A,R2', 'ANL A,R3',  # 58-5B
    'ANL A,R4', 'ANL A,R5', 'ANL A,R6', 'ANL A,R7',  # 5C-5F
    'ADD A,@R0', 'ADD A,@R1', 'MOV T,A', 'ILL',  # 60-63
    'JMP $3', 'STOP TCNT', 'ILL', 'RRC A',  # 64-67
    'ADD A,R0', 'ADD A,R1', 'ADD A,R2', 'ADD A,R3',  # 68-6B
    'ADD A,R4', 'ADD A,R5', 'ADD A,R6', 'ADD A,R7',  # 6C-6F
    'ADDC A,@R0', 'ADDC A,@R1', 'JB3 $', 'ILL',  # 70-73
    'CALL $', 'ENT0 CLK', 'JF1 $ ', 'RR A',  # 74-77
    'ADDC A,R0', 'ADDC A,R1', 'ADDC A,R2', 'ADDC A,R3',  # 78-7B
    'ADDC A,R4', 'ADDC A,R5', 'ADDC A,R6', 'ADDC A,R7',  # 7C-7F
    'MOVX A,@R0', 'MOVX A,@R1', 'ILL', 'RET',  # 80-83
    'JMP $4', 'CLR F0', 'JNI $', 'ILL',  # 84-87
    'ORL BUS,#', 'ORL P1,#', 'ORL P2,#', 'ILL',  # 88-8B
    'ORLD P4,A', 'ORLD P5,A', 'ORLD P6,A', 'ORLD P7,A',  # 8C-8F
    'MOVX @R0,A', 'MOVX @R1,A', 'JB4 $', 'RETR',  # 90-93
    'CALL $', 'CPL F0', 'JNZ $', 'CLR C',  # 94-97
    'ANL BUS,#', 'ANL P1,#', 'ANL P2,#', 'ILL',  # 98-9B
    'ANLD P4,A', 'ANLD P5,A', 'ANLD P6,A', 'ANLD P7,A',  # 9C-9F
    'MOV @R0,A', 'MOV @R1,A', 'ILL', 'MOVP A,@A',  # A0-A3
    'JMP $5', 'CLR F1', 'ILL', 'CPL C',  # A4-A7
    'MOV R0,A', 'MOV R1,A', 'MOV R2,A', 'MOV R3,A',  # A8-AB
    'MOV R4,A', 'MOV R5,A', 'MOV R6,A', 'MOV R7,A',  # AC-AF
    'MOV @R0,#', 'MOV @R1,#', 'JB5 $', 'JMPP @A',  # B0-B3
    'CALL $', 'CPL F1', 'JF0 $', 'ILL',  # B4-B7
    'MOV R0,#', 'MOV R1,#', 'MOV R2,#', 'MOV R3,#',  # B8-BB
    'MOV R4,#', 'MOV R5,#', 'MOV R6,#', 'MOV R7,#',  # BC-BF
    'ILL', 'ILL', 'ILL', 'ILL',  # C0-C3
    'JMP $6', 'SEL RB0', 'JZ $', 'MOV A,PSW',  # C4-C7
    'DEC R0', 'DEC R1', 'DEC R2', 'DEC R3',  # C8-CB
    'DEC R4', 'DEC R5', 'DEC R6', 'DEC R7',  # CC-CF
    'XRL A,@R0', 'XRL A,@R1', 'JB6 $', 'XRL A,#',  # D0-D3
    'CALL $', 'SEL RB1', 'ILL', 'MOV PSW,A',  # D4-D7
    'XRL A,R0', 'XRL A,R1', 'XRL A,R2', 'XRL A,R3',  # D8-DB
    'XRL A,R4', 'XRL A,R5', 'XRL A,R6', 'XRL A,R7',  # DC-DF
    'ILL', 'ILL', 'ILL', 'MOVP3 A,@A',  # E0-E3
    'JMP $7', 'SEL MB0', 'JNC $', 'RL A',  # E4-E7
    'DJNZ R0,$', 'DJNZ R1,$', 'DJNZ R2,$', 'DJNZ R3,$',  # E8-EB
    'DJNZ R4,$', 'DJNZ R5,$', 'DJNZ R6,$', 'DJNZ R7,$',  # EC-EF
    'MOV A,@R0', 'MOV A,@R1', 'JB7 $', 'ILL',  # F0-F3
    'CALL $', 'SEL MB1', 'JC $', 'RLC A',  # F4-F7
    'MOV A,R0', 'MOV A,R1', 'MOV A,R2', 'MOV A,R3',  # F8-FB
    'MOV A,R4', 'MOV A,R5', 'MOV A,R6', 'MOV A,R7',  # FC-FF
)

OPERAND_FLAG = (
    0, 3, 0, 1, 1, 0, 3, 0, 0, 0, 0, 3, 0, 0, 0, 0,  # 00
    0, 0, 1, 1, 1, 0, 1, 0, 0, 0, 0, 0, 0, 0, 0, 0,  # 10
    0, 0, 3, 1, 1, 0, 1, 0, 0, 0, 0, 0, 0, 0, 0, 0,  # 20
    0, 0, 1, 0, 1, 0, 1, 0, 3, 0, 0, 0, 2, 0, 0, 0,  # 30
    0, 0, 0, 1, 1, 0, 1, 0, 0, 0, 0, 0, 0, 0, 0, 0,  # 40
    0, 0, 1, 1, 1, 0, 1, 3, 0, 0, 0, 0, 0, 0, 0, 0,  # 50
    0, 0, 0, 3, 1, 0, 3, 0, 0, 0, 0, 0, 0, 0, 0, 0,  # 60
    0, 0, 1, 3, 1, 0, 1, 0, 0, 0, 0, 0, 0, 0, 0, 0,  # 70
    0, 0, 0, 0, 1, 0, 1, 3, 1, 1, 1, 3, 0, 0, 0, 0,  # 80
    0, 0, 1, 0, 1, 0, 1, 0, 1, 1, 1, 3, 0, 0, 0, 0,  # 90
    0, 0, 3, 0, 1, 0, 3, 0, 0, 0, 0, 0, 0, 0, 0, 0,  # A0
    1, 1, 1, 0, 1, 0, 1, 3, 1, 1, 1, 1, 1, 1, 1, 1,  # B0
    3, 3, 3, 3, 1, 0, 1, 0, 0, 0, 0, 0, 0, 0, 0, 0,  # C0
    0, 0, 1, 1, 1, 1, 3, 0, 0, 0, 0, 0, 0, 0, 0, 0,  # D0
    3, 3, 3, 0, 1, 0, 1, 0, 1, 1, 1, 1, 1, 1, 1, 1,  # E0
    0, 0, 1, 3, 1, 0, 1, 0, 0, 0, 0, 0, 0, 0, 0, 0,  # F0
)

# address ranges of known BIOS routines
BIOS_ROUTINES = (
    (0x000, 0x007, "VECTOREN"),
    (0x009, 0x018, "IRQ - VBlank Interrupt Routine 1"),
    (0x01A, 0x042, "VSYNCIRQ - VBlank Interrupt Routine 2 (Collision & Clock)"),
    (0x044, 0x088, "soundirq - VBlank Interrupt Routine 3 (Tune)"),
    (0x089, 0x0A2, "RAM to VDC VBlank Copying Check Code"),
    (0x0A3, 0x0AF, "Copying Code"),
    (0x0B0, 0x0E5, "Keyboard Check Routine"),
    (0x0E7, 0x0EB, "VDCENABLE"),
    (0x0EC, 0x0F0, "EXTRAMENABLE"),
    (0x0F1, 0x11B, "Reset the Odyssey II"),
    (0x11C, 0x126, "Turn off the Display"),
    (0x127, 0x131, "Turn the display back on"),
    (0x132, 0x13C, "tableend - Enable a Data Copy at the next VSYNC"),
    (0x13D, 0x14A, "Get Keystroke into A"),
    (0x14B, 0x16A, "calcchar23 - Convert for suitable use in VDC registers"),
    (0x16B, 0x175, "clearchar - Delete all characters by moving horizontal position to 248 "
                   "which is off the right hand side."),
    (0x176, 0x17A, "WAITVSYNC - Wait for Interrupt"),
    (0x17C, 0x1A0, "tablebcdbyte - Display BCD 2 digit A at VDC address R1."),
    (0x1A2, 0x1AF, "Start playing tune. Tune data at 03<Ac>"),
    (0x22C, 0x239, "tablechar23 - the BCD Version routine jumps in here. "
                   "R5 contains the character (from $01A0)"),
    (0x261, 0x269, "putchar23"),
    (0x376, 0x37D, "the tail of the keyboard code"),
    (0x2C3, 0x2F0, "Select Game Routine"),
    (0x3EA, 0x3FE, "printchar - Part of \"Select Game\" code"),
    (0x400, 0xF00, "_GAME_"),
)


def bios_routine(pc):
    return "".join("\t" + name for lo, hi, name in BIOS_ROUTINES if lo <= pc <= hi)


class Debugger:
    def format_step(self, previous_pc, opcode, data):
        has_operand = OPERAND_FLAG[opcode] == 1
        operand = f"{data:02x}" if has_operand else "  "
        mnemonic = MNEMONICS[opcode] + (f"{data:02x}" if has_operand else "   ")
        return f"0x{previous_pc:04x}; 0x{opcode:02x} {operand} ;{mnemonic} {bios_routine(previous_pc)}"

    def print_step(self, cpu):
        print(self.format_step(cpu.previous_pc, cpu.previous_opcode, cpu.data))
