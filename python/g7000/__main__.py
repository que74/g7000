"""Start the emulator:  python3 -m g7000 [--bios FILE] [--rom FILE]"""

import argparse
import sys
import time

from . import BIOS_DIR, ROM_DIR, __version__
from .vm import VirtualMachine


def main(argv=None):
    parser = argparse.ArgumentParser(
        prog="g7000",
        description="Emulator of the Philips Videopac G7000 (Magnavox Odyssey²)")
    parser.add_argument("--version", action="version",
                        version=f"%(prog)s {__version__}")
    parser.add_argument("--bios", default=str(BIOS_DIR / "o2rom.bin"),
                        help="BIOS image (default: bios/o2rom.bin)")
    parser.add_argument("--rom", default=str(ROM_DIR / "new_pong.bin"),
                        help="game ROM (default: roms/new_pong.bin)")
    parser.add_argument("--no-sound", action="store_true",
                        help="no audio output")
    parser.add_argument("--trace", action="store_true",
                        help="print every executed instruction (very slow)")
    parser.add_argument("--gamepad-test", action="store_true",
                        help="show what the connected gamepads report and exit")
    parser.add_argument("--headless", type=int, metavar="FRAMES",
                        help="run FRAMES frames without a window and print the timing")
    args = parser.parse_args(argv)

    if args.gamepad_test:
        from .gamepad import test
        test()
        return 0

    try:
        vm = VirtualMachine(args.bios, args.rom, trace=args.trace)
    except OSError as e:
        print(f"Fehler: {e}", file=sys.stderr)
        return 1

    if args.headless is not None:
        start = time.perf_counter()
        for _ in range(args.headless):
            vm.run_frame()
        elapsed = time.perf_counter() - start
        print(f"{args.headless} frames in {elapsed:.2f} s "
              f"({args.headless / elapsed:.1f} fps, real hardware: 50 fps)")
        return 0

    from .gui import run_gui
    run_gui(vm, sound=not args.no_sound)
    return 0


if __name__ == "__main__":
    sys.exit(main())
