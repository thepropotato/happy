"""On macOS, the microphone through the system's voice processing, which takes out whatever the speakers are playing."""

import logging
import threading
import time

import numpy as np

log = logging.getLogger("happy.microphone")

# THE ECHO-CANCELLED MICROPHONE RUNNING NOW, IF ANY. ANOTHER SOUND STREAM OPENED BESIDE IT STOPS ITS ENGINE DEAD, SO
# HAPPY'S VOICE PLAYS THROUGH THIS ONE ENGINE INSTEAD; IT ALSO GIVES THE ECHO CANCELLER THE VERY SOUND IT IS TO TAKE OUT.
current = None
# TOLD EACH TIME current CHANGES, WITH THE NEW ONE OR None.
watchers = []
# THE VOICE'S RATE (POCKET TTS SPEAKS AT 24 kHz). ITS PLAYER IS JOINED BEFORE THE ENGINE STARTS: JOINING ONE TO A RUNNING
# ENGINE STOPS IT FOR A MOMENT, AND THE VOICE'S FIRST WORDS WITH IT.
VOICE_RATE = 24000


def announce(mic):
    global current
    current = mic
    for watcher in list(watchers):
        try:
            watcher(mic)
        except Exception:
            log.exception("could not tell of the microphone changing")

RATE = 16000
BLOCK = 1600
TAPS = 63


class Resampler:
    """Any input rate down to exactly 16 kHz, a block at a time, filtered first so nothing above the new rate folds back."""

    def __init__(self, source_rate):
        self.ratio = source_rate / RATE
        middle = np.arange(TAPS) - (TAPS - 1) / 2
        cutoff = 0.45 / self.ratio
        taps = 2 * cutoff * np.sinc(2 * cutoff * middle) * np.hamming(TAPS)
        self.taps = (taps / taps.sum()).astype(np.float32)
        self.history = np.zeros(TAPS - 1, np.float32)
        self.left = np.zeros(0, np.float32)
        self.at = 0.0

    def __call__(self, samples):
        joined = np.concatenate([self.history, samples])
        self.history = joined[-(TAPS - 1):]
        smooth = np.convolve(joined, self.taps, mode="valid").astype(np.float32)
        source = np.concatenate([self.left, smooth])
        count = int(np.floor((len(source) - 1 - self.at) / self.ratio)) + 1 if len(source) - 1 >= self.at else 0
        where = self.at + np.arange(count) * self.ratio
        out = np.interp(where, np.arange(len(source)), source).astype(np.float32)
        after = self.at + count * self.ratio
        drop = min(int(after), len(source))
        self.left = source[drop:]
        self.at = after - drop
        return out


class EchoCancelled:
    """Hands over 16 kHz blocks of what the person said, with the video or music the Mac is playing removed."""

    def __init__(self, deliver):
        self.deliver = deliver
        self.engine = None
        self.players = {}
        self.pending = np.zeros(0, np.float32)
        self.lock = threading.Lock()

    def start(self):
        from AVFoundation import AVAudioEngine

        self.engine = AVAudioEngine.alloc().init()
        node = self.engine.inputNode()
        # THE OUTPUT IS MADE BEFORE VOICE PROCESSING IS TURNED ON, AND WIRED UP; AFTER, IT WOULD NOT START (-10875).
        output, mixer = self.engine.outputNode(), self.engine.mainMixerNode()
        ok, error = node.setVoiceProcessingEnabled_error_(True, None)
        if not ok:
            raise RuntimeError(f"voice processing would not start: {error}")
        try:
            node.setVoiceProcessingOtherAudioDuckingConfiguration_((False, 10))
        except Exception:
            log.info("this macOS cannot turn down the ducking of other audio")
        source = node.outputFormatForBus_(0)
        self.resample = Resampler(source.sampleRate())
        log.info("the microphone hands over %d Hz", source.sampleRate())
        # A FIXED SAMPLE COUNT IS A LONGER WAIT ON A SLOWER DEVICE, SO EACH DELIVERY IS ONE BLOCK'S WORTH OF TIME.
        node.installTapOnBus_bufferSize_format_block_(0, round(source.sampleRate() * BLOCK / RATE), source, self.arrived)
        self.engine.connect_to_format_(mixer, output, output.inputFormatForBus_(0))
        self.join_player(VOICE_RATE)
        self.engine.prepare()
        ok, error = self.engine.startAndReturnError_(None)
        if not ok:
            raise RuntimeError(f"the microphone would not start: {error}")
        announce(self)
        threading.Thread(target=self.keep_running, args=(self.engine,), name="echo-cancelled engine", daemon=True).start()

    def keep_running(self, engine):
        """The system stops the engine whenever the sound setup changes, and leaves starting it again to the app. Done here
        within half a second, rather than after the listener has heard nothing for many seconds."""
        while self.engine is engine:
            time.sleep(0.5)
            if self.engine is engine and not engine.isRunning():
                self.revive()

    def running(self):
        engine = self.engine
        return engine is not None and bool(engine.isRunning())

    def revive(self):
        """Starts the engine again after the system stopped it, as it does when the sound devices change."""
        with self.lock:
            if self.engine is None or self.engine.isRunning():
                return
            ok, error = self.engine.startAndReturnError_(None)
            if not ok:
                log.debug("the echo-cancelled engine would not start again yet: %s", error)
            if ok:
                log.info("the echo-cancelled engine was stopped; started it again")
                for player in self.players.values():
                    player.play()

    def player(self, rate):
        """Something to play sound at this rate through, joined to the engine the first time it is asked for."""
        with self.lock:
            if self.engine is None:
                raise RuntimeError("the microphone is closed")
            if rate not in self.players:
                self.join_player(rate)
                if not self.engine.isRunning():
                    self.engine.startAndReturnError_(None)
            made = self.players[rate][0]
            made.play()
            return self.players[rate]

    def join_player(self, rate):
        from AVFoundation import AVAudioFormat, AVAudioPlayerNode

        made = AVAudioPlayerNode.alloc().init()
        shape = AVAudioFormat.alloc().initStandardFormatWithSampleRate_channels_(float(rate), 1)
        self.engine.attachNode_(made)
        self.engine.connect_to_format_(made, self.engine.mainMixerNode(), shape)
        self.players[rate] = (made, shape)

    def arrived(self, buffer, when):
        frames = buffer.frameLength()
        samples = np.array(buffer.floatChannelData()[0][:frames], dtype=np.float32)
        down = self.resample(samples)
        self.pending = np.concatenate([self.pending, down])
        while len(self.pending) >= BLOCK:
            self.deliver(self.pending[:BLOCK].copy())
            self.pending = self.pending[BLOCK:]

    def stop(self):
        if current is self:
            announce(None)
        with self.lock:
            if self.engine is not None:
                for made, _ in self.players.values():
                    made.stop()
                self.engine.stop()
                self.engine.inputNode().removeTapOnBus_(0)
                self.engine = None
                self.players = {}


class EngineOutput:
    """Happy's voice through the echo-cancelled engine, shaped like the sound library's stream: callback(out, frames,
    time, status) fills each block, as it would from the sound library's own thread, a few blocks ahead of the speaker."""

    # 4 BLOCKS OF 30 ms: ROOM ENOUGH THAT A BUSY MOMENT ELSEWHERE IN HAPPY IS NOT HEARD AS A CRACKLE, AND A PAUSE STILL
    # COMES WITHIN A TENTH OF A SECOND.
    AHEAD = 4

    def __init__(self, mic, rate, blocksize, callback):
        self.mic, self.rate, self.blocksize, self.callback = mic, rate, blocksize, callback
        self.waiting = 0
        self.counting = threading.Lock()
        self.going = False
        self.thread = None

    def start(self):
        self.node, self.shape = self.mic.player(self.rate)
        self.going = True
        self.thread = threading.Thread(target=self.feed, name="voice-engine", daemon=True)
        self.thread.start()

    def played(self):
        with self.counting:
            self.waiting -= 1

    def feed(self):
        from AVFoundation import AVAudioPCMBuffer

        while self.going:
            if not self.mic.running():
                # THE SPEAKER SEES THE CALLBACK GO QUIET AND OPENS ANOTHER STREAM IF THIS ONE CANNOT COME BACK.
                self.mic.revive()
                time.sleep(0.05)
                continue
            with self.counting:
                room = self.waiting < self.AHEAD
            if not room:
                time.sleep(0.004)
                continue
            out = np.zeros((self.blocksize, 1), np.float32)
            self.callback(out, self.blocksize, None, None)
            block = AVAudioPCMBuffer.alloc().initWithPCMFormat_frameCapacity_(self.shape, self.blocksize)
            block.setFrameLength_(self.blocksize)
            np.frombuffer(block.floatChannelData()[0].as_buffer(self.blocksize), dtype=np.float32)[:] = out[:, 0]
            with self.counting:
                self.waiting += 1
            self.node.scheduleBuffer_completionHandler_(block, self.played)

    def stop(self):
        self.going = False
        if self.thread is not None and self.thread is not threading.current_thread():
            self.thread.join(timeout=1)

    def close(self):
        pass
