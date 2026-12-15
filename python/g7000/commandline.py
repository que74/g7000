"""Simple interactive debug console (port of CommandLine.java).

Commands:
    show int        dump the internal RAM of the 8048
    show ext        dump the external RAM
    show vdc        dump the VDC registers
    run 0xNNNN      single-step until the program counter reaches NNNN
"""

import re

_RUN = re.compile(r"^run 0x([0-9a-f]{4})$")


def command(cpu, vm, line=None):
    if line is None:
        line = input()
    line = line.strip()
    if line == "show int":
        cpu.debug(internal_ram=True)
    elif line == "show ext":
        cpu.debug(external_ram=True)
    elif line == "show vdc":
        cpu.debug(vdc=True)
    else:
        match = _RUN.match(line)
        if not match:
            print("command: something wrong")
            return cpu
        target = int(match.group(1), 16)
        cpu.stop_it = False
        while cpu.pc != target and not cpu.stop_it:
            cpu.step()
            cpu.debug(registers=True)
        cpu.stop_it = True
    return cpu
