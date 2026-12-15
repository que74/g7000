"""Sound of the G7000 (part of the VDC) and audio output.

Hardware (Dan Boris, "Odyssey 2 Technical Specs", 4.10):
    $A7-$A9  24 bit shift register ($A7 = high byte, shifted out LSB first)
    $AA      control register
             bit 0-3  volume
             bit 4    noise
             bit 5    shift frequency: 0 = 983 Hz, 1 = 3933 Hz
             bit 6    recirculation: 0 = play the 24 bits once, 1 = loop
             bit 7    sound on
The output is high while the bit leaving the shift register is 1.

The sound is generated in step with the emulated CPU cycles: before a sound
register changes, all samples up to that moment are produced with the old
settings.  Each frame yields SAMPLES_PER_FRAME unsigned 8 bit mono samples.

The Java version (SoundSystem.java) never produced audible sound; this is a
new implementation.  Tkinter cannot play audio, so the samples are piped to a
system audio program (pacat / pw-cat / aplay, i.e. Linux).  Without one of
these the emulator runs silently.
"""

import queue
import random
import shutil
import subprocess
import threading

SAMPLE_RATE = 22050
FRAMES_PER_SECOND = 50
SAMPLES_PER_FRAME = SAMPLE_RATE // FRAMES_PER_SECOND     # 441
SHIFT_SLOW = 983.0
SHIFT_FAST = 3933.0
SILENCE = 128
AMPLITUDE_PER_VOLUME = 6                                  # 15 * 6 = 90 < 127


class SoundSystem:
    def __init__(self):
        self.shift_register = 0       # 24 bits, built from $A7 (high) .. $A9 (low)
        self.control = 0              # $AA
        self.bits_left = 0            # bits left to play in "play once" mode
        self.phase = 0.0              # fraction of the next shift
        self.noise_bit = 0
        self.position = 0             # samples produced in the current frame
        self.samples = bytearray()
        self.on_empty = None          # callback: shift register played out

    # ------------------------------------------------------------ registers
    def write_register(self, register, value, cycle):
        """CPU writes $A7-$AA; ``cycle`` = CPU cycles since the frame start."""
        self.catch_up(cycle)
        if register == 0xAA:
            self.control = value
            return
        shift = (0xA9 - register) * 8
        self.shift_register = (self.shift_register & ~(0xFF << shift)) | (value << shift)
        self.bits_left = 24

    # ------------------------------------------------------------ synthesis
    def catch_up(self, cycle, cycles_per_frame=7825):
        """Produce the samples up to CPU cycle ``cycle`` of the current frame."""
        target = min(cycle * SAMPLES_PER_FRAME // cycles_per_frame, SAMPLES_PER_FRAME)
        count = target - self.position
        if count <= 0:
            return
        self.position = target

        control = self.control
        if not control & 0x80:                          # sound off
            self.samples += bytes([SILENCE]) * count
            return

        amplitude = (control & 0x0F) * AMPLITUDE_PER_VOLUME
        high = SILENCE + amplitude
        low = SILENCE - amplitude
        step = (SHIFT_FAST if control & 0x20 else SHIFT_SLOW) / SAMPLE_RATE
        recirculate = control & 0x40
        noise = control & 0x10

        reg = self.shift_register
        phase = self.phase
        bits_left = self.bits_left
        noise_bit = self.noise_bit
        out = self.samples
        for _ in range(count):
            bit = (reg & 1) ^ noise_bit
            out.append(high if bit else low)
            phase += step
            while phase >= 1.0:
                phase -= 1.0
                low_bit = reg & 1
                reg >>= 1
                if recirculate:
                    reg |= low_bit << 23
                elif bits_left > 0:
                    bits_left -= 1
                    if bits_left == 0 and self.on_empty:
                        self.on_empty()
                if noise:
                    noise_bit = random.getrandbits(1)
        self.shift_register = reg
        self.phase = phase
        self.bits_left = bits_left
        self.noise_bit = noise_bit

    def end_frame(self):
        """Finish the frame and return its samples (bytes)."""
        self.catch_up(10 ** 9)
        data = bytes(self.samples)
        self.samples = bytearray()
        self.position = 0
        return data


# --------------------------------------------------------------------- output
_PLAYERS = (
    ("pacat", ["pacat", "--raw", "--format=u8", f"--rate={SAMPLE_RATE}",
               "--channels=1", "--latency-msec=60"]),
    ("pw-cat", ["pw-cat", "--playback", "--format", "u8", "--rate", str(SAMPLE_RATE),
                "--channels", "1", "-"]),
    ("aplay", ["aplay", "-q", "-t", "raw", "-f", "U8", "-r", str(SAMPLE_RATE),
               "-c", "1", "-B", "100000"]),
)


class AudioOutput:
    """Streams samples to a system audio program in a background thread.

    At most a few frames are queued; if the player falls behind, frames are
    dropped so the sound never lags far behind the picture.
    """

    def __init__(self):
        self.enabled = True
        self.process = None
        self.name = None
        self._queue = queue.Queue(maxsize=4)
        for name, command in _PLAYERS:
            if shutil.which(name):
                try:
                    self.process = subprocess.Popen(
                        command, stdin=subprocess.PIPE,
                        stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
                except OSError:
                    continue
                self.name = name
                break
        if self.process is None:
            print("Kein Audio-Programm (pacat, pw-cat, aplay) gefunden - kein Ton.")
            return
        threading.Thread(target=self._writer, daemon=True).start()

    @property
    def available(self):
        return self.process is not None

    def write(self, samples):
        if not self.available:
            return
        if not self.enabled:
            samples = bytes([SILENCE]) * len(samples)
        try:
            self._queue.put_nowait(samples)
        except queue.Full:
            pass                          # player is behind: drop this frame

    def _writer(self):
        stdin = self.process.stdin
        while True:
            data = self._queue.get()
            if data is None:
                break
            try:
                stdin.write(data)
                stdin.flush()
            except (BrokenPipeError, OSError, ValueError):
                print(f"Audio-Ausgabe über {self.name} beendet - kein Ton.")
                self.process = None
                break

    def close(self):
        if self.process is None:
            return
        self._queue.put(None)
        try:
            self.process.stdin.close()
        except OSError:
            pass
        self.process.terminate()
        self.process = None
