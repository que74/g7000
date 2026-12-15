"""Keep the high score (and the name of its holder) of a game in a file.

The console has no battery-backed memory: games keep their record in RAM
until the power is switched off.  For games with a known RAM layout the
emulator watches the record and writes it to ``saves/<rom name>.json``
whenever it changes; after the next power-on the record is put back into
RAM as soon as the game has initialised it.

Supported games are recognised by the CRC32 of the ROM file.
"""

import json
import os

# character codes of the 8244 character set (the BIOS font)
CHARSET_TEXT = "0123456789:$ ?LP+WERTUIOQSDFGHJKAZXCVBM.-*/=YN"


def codes_to_text(codes):
    return "".join(CHARSET_TEXT[c] if c < len(CHARSET_TEXT) else "?" for c in codes)


class KCMunchkin:
    """K.C. Munchkin (Videopac 38).  All in the external RAM:

        $00-$03  record, 4 digits (character codes 0-9)
        $04      arrow
        $05-$0A  name of the record holder, 6 characters (bit 7: blinking)
        $0C-$0F  score of the running game
        $2F      cursor of the name entry (0-6; bit 7 while a key is down)

    After power-on the game clears the record and the name, and the first
    key (the game number) is written at the cursor into the name field.
    So the saved record is restored once that has happened; the cursor is
    then put behind the name so that later keys don't overwrite it.
    The game compares the score with $00-$03 at the end of a game, so a
    restored record is beaten like one played in this session.

    Every key, also the game number that starts the next game, is written
    into the name at the cursor (when the name is full: over its last
    character).  That is how the game works, so it is left alone in RAM;
    but digits written after the name entry (which lasts until the next
    game clears the score at $0C-$0F) are not taken into the file.
    """
    title = "K.C. Munchkin"
    RECORD = slice(0x00, 0x04)
    SCORE = slice(0x0C, 0x10)
    NAME = slice(0x05, 0x0B)
    ARROW = 0x04
    CURSOR = 0x2F

    def __init__(self, ram):
        self.ram = ram

    def read(self):
        """(record digits, name codes, name entry running);
        record None if there is none."""
        record = self.ram[self.RECORD]
        if not any(record) or max(record) > 9:
            return None, None, False
        name = [c & 0x7F for c in self.ram[self.NAME]]
        # right after a new record the score of that game is still shown
        entering = self.ram[self.SCORE] == record
        return list(record), name, entering

    def ready_to_restore(self):
        """The game is running and has no record in RAM."""
        ram = self.ram
        # cursor bit 7: a key is down and its character not yet written
        cursor = ram[self.CURSOR]
        return (ram[self.ARROW] == 0x36 and 1 <= cursor <= 6
                and not any(ram[self.RECORD]))

    def write(self, record, name):
        self.ram[self.RECORD] = record
        self.ram[self.NAME] = name
        self.ram[self.CURSOR] = 6


GAMES = {
    0x7108E058: KCMunchkin,       # kcmunch.bin
}


class HighScoreKeeper:
    """Watch one game; call frame() once per emulated frame."""

    def __init__(self, game, path):
        self.game = game
        self.path = path
        self.saved = self._load()           # (record, name) or None
        self.message = None                 # last event, for the status bar

    @classmethod
    def for_vm(cls, vm, save_dir):
        """A keeper for the game in ``vm``, or None if the game is not known."""
        game_class = GAMES.get(vm.rom_crc)
        if game_class is None:
            return None
        name = os.path.splitext(os.path.basename(vm.rom_path))[0] + ".json"
        return cls(game_class(vm.external_ram), os.path.join(save_dir, name))

    def _load(self):
        try:
            with open(self.path, encoding="utf-8") as f:
                data = json.load(f)
            record = [int(d) for d in data["record_codes"]]
            name = [int(c) & 0x7F for c in data["name_codes"]]
            if len(record) != 4 or len(name) != 6 or not any(record) \
                    or not all(0 <= d <= 9 for d in record):
                raise ValueError("ungültige Werte")
        except FileNotFoundError:
            return None
        except (OSError, ValueError, KeyError, TypeError) as e:
            print(f"Rekord-Datei {self.path} nicht lesbar: {e}")
            return None
        return record, name

    def _save(self, record, name):
        data = {
            "game": self.game.title,
            "record": codes_to_text(record),
            "name": codes_to_text(name),
            "record_codes": record,
            "name_codes": name,
        }
        try:
            os.makedirs(os.path.dirname(self.path), exist_ok=True)
            tmp = self.path + ".tmp"
            with open(tmp, "w", encoding="utf-8") as f:
                json.dump(data, f, indent=2)
                f.write("\n")
            os.replace(tmp, self.path)
        except OSError as e:
            print(f"Rekord konnte nicht gespeichert werden: {e}")
            return
        self.saved = (record, name)
        self.message = f"Rekord gespeichert: {data['record']} {data['name'].rstrip()}"
        print(self.message)

    def frame(self):
        game = self.game
        if self.saved is not None and game.ready_to_restore():
            # power-on or reset: the game has just cleared its record (a
            # record only ever grows, so there is no other way to lose it)
            record, name = self.saved
            game.write(list(record), list(name))
            self.message = (f"Rekord geladen: {codes_to_text(record)} "
                            f"{codes_to_text(name).rstrip()}")
            print(self.message)
            return
        record, name, entering = game.read()
        if record is None:
            return
        if self.saved is not None and record == self.saved[0] and not entering:
            # same record, name entry over: keep digits out of the name
            # (the game writes the number of the next game into it)
            name = [old if new <= 9 else new for old, new in zip(self.saved[1], name)]
        if (record, name) != self.saved:
            self._save(record, name)

