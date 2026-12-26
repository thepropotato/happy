"""The microphone, turned into requests: by name, by holding a key, or as a follow-up."""

import collections
import logging
import queue
import re
import sys
import threading
import time

import numpy as np
import sherpa_onnx
import sounddevice as sd

from happy.speech import models
from happy.speech.transcriber import Transcriber
from happy.speech.addressing import GREETINGS, addressed, mentions, opens, sounds_like

RATE = 16000
BLOCK = 1600
PREROLL = 2.5
PEEKS = (1.4, 1.8, 2.2, 2.6, 3.0, 3.5)
TRAILING_SILENCE = 0.5
# A PAUSE AFTER "UM", "AND" OR "THE", OR BEFORE THE SENTENCE IS PUNCTUATED AS ENDED, IS A PAUSE FOR THOUGHT: IT WAITS LONGER.
THINKING_SILENCE = 1.2
UNSURE_SILENCE = 0.8
# TALKING AGAIN THIS SOON AFTER A REQUEST, BEFORE HE HAS SAID OR DONE ANYTHING, CARRIES THAT REQUEST ON.
CARRY_ON_FOR = 2.5
LONGEST = 60.0
TAP = 0.35
STALLED = 2.0
# A MICROPHONE THAT STAYS SILENT IS TRIED AGAIN LESS AND LESS OFTEN, UP TO THIS MANY SECONDS APART.
STALLED_LONGEST = 30.0
# ECHO CANCELLATION THAT HAS WORKED ON A MICROPHONE IS ONLY GIVEN UP ON IT AFTER THIS MANY REOPENINGS WITHOUT A SOUND.
BARREN = 3
# THIS MUCH OF THEIR VOICE OVER HAPPY PAUSES HIM; A CLICK OR A COUGH IS SHORTER.
ONSET = 0.3
# HOW OFTEN WHAT IS SAID OVER HIM IS TRANSCRIBED, SINCE ONLY WORDS PAUSE HIM AND TYPING PASSES FOR A VOICE.
LOOK_EVERY = 0.3

log = logging.getLogger("happy.listener")


def pick_mic(wanted=""):
    """The named mic, else whichever one the system is set to, headphones included."""
    devices = [(i, d) for i, d in enumerate(sd.query_devices()) if d["max_input_channels"] > 0]
    if wanted:
        for i, d in devices:
            if wanted.lower() in d["name"].lower():
                return i, d["name"]
        log.info("%s is not connected; listening on the system's microphone", wanted)
    default = sd.default.device[0]
    for i, d in devices:
        if i == default:
            return i, d["name"]
    return (devices[0][0], devices[0][1]["name"]) if devices else (None, "none")


# SAID OVER HAPPY, THESE ONLY MEAN "BE QUIET"; THEY ARE NOT A NEW REQUEST.
STOPS = {"stop", "quiet", "enough", "cancel", "never mind", "nevermind", "shut up", "be quiet", "stop talking", "ok stop",
         "okay stop", "no", "nope", "no no", "forget it", "that's enough", "that's all", "thanks", "thank you",
         "ok thanks", "okay thanks", "okay thank you", "ok thank you"}
WAITS = {"wait", "hold on", "hang on", "one sec", "one second", "just a sec", "just a second", "wait a second",
         "wait a minute", "wait wait", "give me a second", "pause"}
# SAID OVER HAPPY, THESE ARE SOMEBODY LISTENING ALONG, SO HE CARRIES ON.
NODS = {"yeah", "yes", "yep", "yup", "okay", "ok", "right", "sure", "alright", "cool", "nice", "mm", "hmm", "mhm",
        "uh", "huh", "aha", "ah", "oh", "wow", "true", "exactly", "interesting"}
CARRY_ON = {"all right", "got it", "i see", "go on", "go ahead", "continue", "carry on", "keep going", "uh huh", "mm hmm",
            "makes sense", "i know", "fair enough", "and then", "you're right", "that's right", "that's true", "true that",
            "i agree", "same", "me too", "sounds good", "good one", "oh nice", "oh okay"}
# A NOD AND A FEW WORDS THAT ASK FOR NOTHING ("YEAH, THEY'RE TALKING") IS A REMARK, OFTEN TO SOMEONE ELSE IN THE ROOM.
REMARK_WORDS = 4
# THROUGH THE SPEAKERS, WORDS WITHOUT HIS NAME ARE THEIRS FROM THIS MANY DIFFERENT WORDS ON: HIS OWN VOICE LEAKING PAST THE
# ECHO CANCELLATION COMES BACK ONLY AS SHORT FRAGMENTS.
OVER_WORDS = 3
# HOW CLOSE HEARD WORDS MUST COME TO SOME RUN OF HIS LAST SENTENCES TO BE HIS VOICE COMING BACK.
ECHO_LIKENESS = 0.75


def after_name(text, name):
    """What follows the name when it opens what was said over Happy, or None when the name is not among the first words."""
    if not mentions(text, name):
        return None
    command = addressed(text, name)
    if command is not None:
        return command
    words = re.findall(r"[\w']+", text)
    first = next(w for w in words[:3] if sounds_like(w, name))
    return text.split(first, 1)[1].lstrip(" ,.!?;:-").strip()


def meaning(text, name, leaky=False):
    """What words said over Happy ask of him: ("carry on" | "wait" | "stop", "") or ("request", what to do).
    leaky is for a mic that still hears a little of him: a new request then starts with his name or has OVER_WORDS
    different words in it."""
    command = after_name(text or "", name)
    if command == "":
        return "wait", ""
    named = command is not None
    command = (text or "") if command is None else command
    words = re.sub(r"[^a-z' ]", " ", command.lower()).split()
    said = " ".join(words)
    # "OKAY, GO ON" AND "YEAH, WAIT" MEAN WHAT FOLLOWS THE NOD.
    after = " ".join(words[next((i for i, word in enumerate(words) if word not in NODS), len(words)):])
    if not after or after in CARRY_ON:
        return "carry on", ""
    if said in STOPS or after in STOPS:
        return "stop", ""
    if after in WAITS:
        return "wait", ""
    if leaky and not named and len(set(after.split()) - NODS) < OVER_WORDS:
        return "carry on", ""
    nodded = len(after.split()) < len(words)
    if (nodded and not named and len(after.split()) <= REMARK_WORDS and "?" not in command
            and not opens(after.split()[0])):
        return "carry on", ""
    return "request", command.strip()


# WORDS THAT LEAVE A SENTENCE HANGING WHEN SAID LAST.
HANGING = {"uh", "um", "umm", "uhm", "er", "erm", "ah", "hmm", "and", "or", "but", "so", "because", "cause", "if", "then",
           "the", "a", "an", "to", "of", "for", "with", "in", "on", "at", "by", "from", "into", "about", "like", "than",
           "my", "your", "his", "her", "their", "our", "this", "that", "these", "those", "some", "any", "is", "are",
           "was", "were", "be", "can", "could", "would", "should", "will", "i", "i'm", "it's",
           "which", "who", "what", "where", "when", "how", "also", "maybe", "just", "very", "really"}


def echoes(text, spoken):
    """Whether words heard while Happy talks are his own last sentences coming back. Misheard, they no longer match
    word for word, so it is the likeness of the heard words to the closest run of his that counts."""
    from difflib import SequenceMatcher

    heard = re.findall(r"[a-z']+", (text or "").lower())
    said = re.findall(r"[a-z']+", " ".join(spoken).lower())
    if not heard or not said:
        return False
    # IN ORDER, NOT JUST SHARED WORDS: "WHAT DO YOU MEAN" SHARES "WHAT" AND "YOU" WITH NEARLY ANYTHING HE SAYS.
    joined, best = " ".join(heard), 0.0
    for size in {max(1, len(heard) - 1), len(heard), len(heard) + 1}:
        for start in range(max(1, len(said) - size + 1)):
            best = max(best, SequenceMatcher(None, joined, " ".join(said[start:start + size])).ratio())
    return best >= ECHO_LIKENESS


def hanging(text):
    """How long a pause after these words should be waited out: longer when the words so far break off mid-thought."""
    text = (text or "").strip()
    words = re.findall(r"[a-z']+", text.lower())
    if not words:
        return TRAILING_SILENCE
    if words[-1] in HANGING or text.endswith((",", "-", "…")):
        return THINKING_SILENCE
    if not text.endswith((".", "?", "!")):
        return UNSURE_SILENCE
    return TRAILING_SILENCE


def on_headphones():
    """Whether the Mac is playing into headphones, which the microphone cannot hear."""
    if sys.platform != "darwin":
        return False
    from happy.system import macos

    try:
        return macos.headphones()
    except Exception:
        return False


def screen_asleep():
    """Whether the Mac is asleep or its lid is down, when its microphone hands over nothing and nothing is wrong."""
    if sys.platform != "darwin":
        return False
    from happy.system import macos

    try:
        return macos.screen_asleep()
    except Exception:
        return False


def mic_allowed():
    """Whether macOS lets Happy hear; until it does, a silent microphone says nothing about the microphone."""
    if sys.platform != "darwin":
        return True
    try:
        from AVFoundation import AVCaptureDevice, AVMediaTypeAudio

        return AVCaptureDevice.authorizationStatusForMediaType_(AVMediaTypeAudio) == 3
    except Exception:
        return True


# HOW LONG HE WAITS FOR THE REQUEST AFTER HEARING ONLY HIS NAME.
NAME_WAIT = 8.0


def greeting_only(command, name):
    """Whether what was said is only a greeting and the name, like "hey Happy", with no request in it."""
    words = re.findall(r"[\w']+", command.lower())
    return bool(words) and all(w in GREETINGS or sounds_like(w, name) for w in words)


class Endpoint:
    """Decides when someone has finished speaking, counting audio rather than wall-clock time."""

    def __init__(self, wait=6.0, patience=None):
        config = sherpa_onnx.VadModelConfig()
        config.silero_vad.model = str(models.ensure(["vad"])["vad"])
        config.silero_vad.threshold = 0.35
        config.silero_vad.min_silence_duration = 0.3
        config.silero_vad.min_speech_duration = 0.1
        config.sample_rate = RATE
        self.vad = sherpa_onnx.VoiceActivityDetector(config, buffer_size_in_seconds=LONGEST + 10)
        self.wait = wait
        # patience() SAYS HOW LONG A PAUSE TO ALLOW, FROM THE WORDS SO FAR; ASKED ONCE PER PAUSE, SINCE IT TRANSCRIBES.
        self.patience = patience
        self.allowed = TRAILING_SILENCE
        self.asked_at = None
        self.started = None
        self.last_speech = None
        self.heard = 0.0

    def quiet(self):
        """Seconds of silence heard since the last speech."""
        return 0.0 if self.last_speech is None else self.heard - self.last_speech

    def feed(self, samples):
        """Returns 'more', 'done' or 'nothing'."""
        self.vad.accept_waveform(samples)
        self.heard += len(samples) / RATE
        if self.vad.is_speech_detected():
            self.started = self.heard if self.started is None else self.started
            self.last_speech = self.heard
        while not self.vad.empty():
            self.vad.pop()
        if self.started is None:
            return "nothing" if self.heard > self.wait else "more"
        if self.heard - self.started > LONGEST:
            return "done"
        quiet = self.heard - self.last_speech
        if quiet <= TRAILING_SILENCE:
            return "more"
        if self.patience is not None and self.asked_at != self.last_speech:
            self.asked_at = self.last_speech
            try:
                self.allowed = self.patience()
            except Exception:
                log.exception("could not judge whether they had finished")
                self.allowed = TRAILING_SILENCE
        return "done" if quiet > (self.allowed if self.patience is not None else TRAILING_SILENCE) else "more"


class Listener:
    """Listens all the time, but only speech that starts by addressing Happy by name goes anywhere. With the name switched
    off, the key alone opens the microphone: nothing said in the room pauses him, follows up a reply or adds to a request."""

    def __init__(self, name, wake=True, device="", on_heard=None, on_state=None, on_level=None, echo_cancel=True,
                 on_barge=None, on_cut_in=None, echo=None, refresh_devices=None, on_resumed=None):
        self.name = name
        self.on_resumed = on_resumed or (lambda: None)
        self.resumed = False
        self.refresh_devices = refresh_devices or self.reopen
        self.opened_on = ""
        self.mic_name = "the microphone"
        self.plain_on = None
        # THE MICROPHONES ECHO CANCELLATION HAS WORKED ON, AND HOW MANY REOPENINGS IN A ROW HAVE BROUGHT NO SOUND.
        self.cancelled_on = set()
        self.barren = 0
        self.reopened_at = float("-inf")
        self.on_barge = on_barge or (lambda: None)
        self.on_cut_in = on_cut_in or (lambda text, by_name: None)
        self.echo = echo or (lambda text: False)
        self.barging = False
        self.barged = False
        self.holding = False
        self.was_speaking = False
        self.headphones = False
        self.echo_cancel = echo_cancel
        self.stream = None
        self.mic = None
        self.wake_enabled = wake
        self.device = device
        self.on_heard = on_heard or (lambda text, how: None)
        # WHAT THE LATEST REQUEST WAITED ON BEFORE ITS WORDS WERE READY; None FOR ONE NOT JUST HEARD.
        self.waited, self.timing = 0.0, None
        self.on_state = on_state or (lambda state: None)
        self.on_level = on_level or (lambda level: None)
        self.blocks = queue.Queue()
        self.ring = collections.deque(maxlen=int(PREROLL * RATE / BLOCK))
        self.mode = "idle"
        self.capture = []
        self.endpoint = None
        self.segment = None
        self.peeks = list(PEEKS)
        self.woken = False
        self.key_down_at = None
        self.deaf = threading.Event()
        self.stopping = threading.Event()
        self.lock = threading.Lock()
        self.zeros = 0.0
        self.warned = False
        self.greeting = ""
        self.follow_until = 0.0
        self.mic_lock = threading.RLock()

    def start(self):
        self.stt = Transcriber()
        self.fresh_segment()
        self.open_mic()
        self.worker = threading.Thread(target=self.run, name="ears", daemon=True)
        self.worker.start()
        if sys.platform == "darwin":
            threading.Thread(target=self.follow_input, name="microphone follower", daemon=True).start()

    def follow_input(self):
        """Moves to the system's microphone when it changes (headphones in or out), unless one is named in settings."""
        from happy.system import macos

        while not self.stopping.wait(1.0):
            if self.device:
                continue
            try:
                now = macos.input_device()
            except Exception:
                continue
            if now and self.opened_on and now != self.opened_on:
                log.info("the microphone moved from %s to %s; reopening it", self.opened_on, now)
                self.opened_on = now
                try:
                    # A DEVICE THAT CAME BACK HAS A NEW ID, SO THE PLAIN STREAM NEEDS A FRESH DEVICE LIST EVEN WHEN THE OLD MIC WAS NOT ONE.
                    self.refresh_devices()
                except Exception:
                    log.exception("the microphone would not reopen on %s", now)

    def open_mic(self):
        """Echo-cancelled on macOS, so a video playing is not taken for the person talking; a plain stream elsewhere."""
        self.stream = None
        self.mic = None
        if sys.platform == "darwin":
            from happy.system import macos

            try:
                self.opened_on = macos.input_device()
            except Exception:
                self.opened_on = ""
        if sys.platform == "darwin" and self.echo_cancel and not self.device and self.plain_on != self.opened_on:
            from happy.speech.microphone import EchoCancelled

            try:
                self.mic = EchoCancelled(self.blocks.put)
                self.mic.start()
                self.mic_name = f"{self.opened_on or 'the default microphone'}, with echo cancellation"
                log.info("listening on %s", self.mic_name)
                return
            except Exception:
                log.exception("echo cancellation is not available; listening without it")
                self.mic = None
        index, self.mic_name = pick_mic(self.device or (self.opened_on if self.plain_on == self.opened_on else ""))
        self.stream = sd.InputStream(samplerate=RATE, channels=1, dtype="float32", blocksize=BLOCK,
                                     device=index, callback=self.arrived)
        self.stream.start()
        log.info("listening on %s", self.mic_name)

    def close_mic(self):
        try:
            if self.mic is not None:
                self.mic.stop()
            if self.stream is not None:
                self.stream.stop()
                self.stream.close()
        except Exception:
            pass

    def reopen(self):
        """Opens the microphone again, after the sound devices were reloaded underneath it."""
        with self.mic_lock:
            self.close_mic()
            self.open_mic()

    def stop(self):
        self.stopping.set()
        self.close_mic()

    def arrived(self, data, frames, timing, status):
        self.blocks.put(data[:, 0].copy())

    def mute_wake(self, muted):
        """Stops the name being heard in Happy's own voice while it talks."""
        if muted:
            self.deaf.set()
        else:
            self.deaf.clear()

    def key_down(self):
        with self.lock:
            self.key_down_at = time.monotonic()
            self.capture = list(self.ring)[-2:]
            self.mode = "key"
        self.on_state("listening")

    def key_up(self):
        with self.lock:
            if self.mode != "key":
                return
            held = time.monotonic() - (self.key_down_at or time.monotonic())
            if held < TAP:
                self.endpoint = Endpoint(wait=8.0, patience=self.patience)
                self.mode = "follow"
                return
            self.mode = "finishing"

    def patience(self):
        """How long a pause to wait out, from what has been said so far."""
        allowed = hanging(self.stt(np.concatenate(self.capture))) if self.capture else TRAILING_SILENCE
        if allowed > TRAILING_SILENCE:
            log.debug("waiting out a pause of up to %.1fs", allowed)
        return allowed

    def listen_now(self, wait=6.0, announce=True, greeting=""):
        """Opens the mic for an answer without needing the name again; quietly when Happy opened it himself.
        A greeting said with the name is answered only if no request follows it."""
        if not self.wake_enabled:
            return
        with self.lock:
            if self.mode not in ("idle", "ignoring"):
                return
            self.capture = []
            self.greeting = greeting
            self.follow_until = time.monotonic() + wait
            self.endpoint = Endpoint(wait=wait, patience=self.patience)
            self.mode = "follow"
        self.on_state("listening" if announce is True else "following")

    def cancel(self):
        with self.lock:
            self.mode = "idle"
            self.capture = []

    def carry_on(self):
        """Listens on after a request, without a sound or a change of face, in case they are not done: speech that
        starts soon is told at once through on_resumed, and its words come as a request heard as "carried"."""
        if not self.wake_enabled:
            return
        with self.lock:
            if self.mode not in ("idle", "ignoring"):
                return
            self.capture, self.resumed = [], False
            self.endpoint = Endpoint(wait=CARRY_ON_FOR, patience=self.patience)
            self.mode = "carrying"

    def stop_carrying(self):
        """He has answered or acted, so what is said next is a request of its own; speech already begun is heard out."""
        with self.lock:
            if self.mode == "carrying" and not self.resumed:
                self.mode, self.capture = "idle", []

    def run(self):
        last = time.monotonic()
        while not self.stopping.is_set():
            try:
                block = self.blocks.get(timeout=0.2)
            except queue.Empty:
                # MACOS STOPS THE AUDIO ENGINE WHEN A DEVICE IS RECONFIGURED, AND NOTHING ELSE WOULD EVER START IT AGAIN.
                if time.monotonic() - last > STALLED:
                    self.revive(time.monotonic() - last)
                continue
            last = time.monotonic()
            self.barren = 0
            if self.mic is not None:
                self.cancelled_on.add(self.opened_on)
            self.check_silence(block)
            with self.lock:
                mode = self.mode
            if mode in ("key", "follow"):
                self.on_level(float(np.sqrt(np.mean(block ** 2))))
            if mode in ("idle", "ignoring"):
                self.overhear(block, mode)
                continue
            audio, how, resumed = None, mode, False
            with self.lock:
                self.capture.append(block)
                if self.mode == "carrying":
                    verdict = self.endpoint.feed(block)
                    started, spoke = self.endpoint.started, self.endpoint.last_speech
                    resumed = not self.resumed and started is not None and spoke - started >= ONSET
                    self.resumed = self.resumed or resumed
                    if verdict != "more":
                        audio = np.concatenate(self.capture) if verdict == "done" else None
                        self.mode, self.capture, self.waited = "idle", [], self.endpoint.quiet()
                        how = "carried"
                elif self.mode == "finishing":
                    audio, how = np.concatenate(self.capture), "key"
                    self.mode, self.capture, self.waited = "idle", [], 0.0
                elif self.mode == "follow":
                    verdict = self.endpoint.feed(block)
                    if verdict == "more":
                        continue
                    audio = np.concatenate(self.capture) if verdict == "done" else None
                    self.mode, self.capture, self.waited = "idle", [], self.endpoint.quiet()
                else:
                    continue
            if resumed:
                self.on_resumed()
            if how == "carrying":
                continue
            self.fresh_segment()
            if how == "carried" and audio is None:
                # NOTHING MORE WAS SAID: THE REQUEST STANDS AS IT WAS.
                continue
            if audio is None:
                if not self.greet():
                    self.on_state("idle")
                continue
            try:
                self.finish(audio, how)
            except Exception:
                # ONE REQUEST THAT GOES WRONG MUST NOT END THE LISTENING FOR EVERY ONE AFTER IT.
                log.exception("what was heard could not be passed on")
                self.on_state("idle")

    def greet(self):
        """A "hey Happy" that nothing followed is answered as a greeting after all."""
        greeting, self.greeting = self.greeting, ""
        if greeting:
            self.timing = None
            self.on_heard(greeting, "wake")
        return bool(greeting)

    def fresh_segment(self):
        self.segment = Endpoint(wait=float("inf"), patience=self.patience)
        self.peeks = list(PEEKS)
        self.woken = False
        self.barged = False
        self.next_look = 0.0

    def worth_pausing(self):
        """Whether what has been said over him so far is words that could change what he does."""
        text = self.stt(np.concatenate(self.capture))
        if not re.search(r"[a-zA-Z]", text) or self.mic is not None and not self.headphones and self.echo(text):
            return False
        leaky = self.mic is not None and not self.headphones and not self.holding
        return not leaky or meaning(text, self.name, True)[0] != "carry on"

    def overhear(self, block, mode):
        """Follows speech in the room: the name wakes Happy the moment it is said, and while Happy is
        talking, the person's voice pauses him until what they said decides what happens. Talking over
        him needs a microphone that cannot hear him: headphones, or echo cancellation."""
        self.ring.append(block)
        speaking = self.deaf.is_set()
        if speaking != self.was_speaking:
            self.was_speaking = speaking
            self.headphones = speaking and on_headphones()
            if speaking and self.wake_enabled and not self.headphones and self.mic is None:
                log.info("talking over Happy will not pause him: no headphones found and no echo cancellation")
        over = self.holding or self.wake_enabled and speaking and (self.headphones or self.mic is not None)
        if over != self.barging and not self.woken and not self.barged:
            self.barging = over
            if self.segment.started is not None:
                self.fresh_segment()
                self.capture = []
                with self.lock:
                    if self.mode == "ignoring":
                        self.mode = "idle"
                        mode = "idle"
        if not self.barging and (speaking or not self.wake_enabled):
            if self.segment.started is not None:
                self.fresh_segment()
                self.capture = []
            return
        verdict = self.segment.feed(block)
        if mode == "ignoring":
            if verdict == "done":
                with self.lock:
                    self.mode = "idle"
                self.fresh_segment()
            return
        if self.segment.started is None:
            return
        if not self.capture:
            self.capture = list(self.ring)[-10:]
        else:
            self.capture.append(block)
        if (self.barging and not self.barged and self.segment.last_speech - self.segment.started >= ONSET
                and self.segment.heard >= self.next_look):
            self.next_look = self.segment.heard + LOOK_EVERY
            self.barged = self.worth_pausing()
            if self.barged:
                log.info("paused for speech (%s)", "headphones" if self.headphones else "held" if self.holding else "echo cancellation")
                self.on_barge()
        if verdict == "done":
            audio = np.concatenate(self.capture)
            how = "barge" if self.barged else "aside" if self.barging else "woken" if self.woken else "overheard"
            self.capture, self.waited = [], self.segment.quiet()
            self.fresh_segment()
            self.barging = over
            self.finish(audio, how)
        elif not self.barging and not self.woken and self.peeks and len(self.capture) * BLOCK / RATE >= self.peeks[0]:
            self.peeks.pop(0)
            opening = self.stt(np.concatenate(self.capture))
            if addressed(opening, self.name) is not None:
                self.woken = True
                self.on_state("listening")
            elif (len(opening.split()) >= 3 and not mentions(opening, self.name)) or not self.peeks and not mentions(opening, self.name):
                with self.lock:
                    self.mode = "ignoring"
                self.capture = []

    def revive(self, silent):
        """Reopens a microphone that went silent, at longer and longer intervals. Asleep, or not allowed to hear yet, the
        silence is no fault of the microphone, so it is reopened just as it was."""
        blameless = screen_asleep() or not mic_allowed()
        wait = STALLED_LONGEST if blameless else min(STALLED * 2 ** max(0, self.barren - 1), STALLED_LONGEST)
        if time.monotonic() - self.reopened_at < wait:
            return
        running = self.mic.engine.isRunning() if self.mic is not None and self.mic.engine is not None else None
        if blameless:
            log.info("%s is silent while the Mac sleeps or Happy may not hear yet", self.mic_name)
        else:
            log.log(logging.INFO if self.barren else logging.WARNING,
                    "%s handed over nothing for %.0fs (engine running: %s); reopening it", self.mic_name, silent, running)
            worked = self.opened_on in self.cancelled_on
            if self.mic is not None and (not worked or self.barren >= BARREN):
                # SOME DEVICES, AIRPODS AMONG THEM, NEVER RUN THROUGH VOICE PROCESSING BUT DO HAND OVER A PLAIN STREAM.
                self.plain_on = self.opened_on
            elif self.mic is None and worked:
                # THE PLAIN STREAM IS SILENT TOO, SO ECHO CANCELLATION WAS NOT THE TROUBLE.
                self.plain_on = None
            self.barren += 1
        try:
            self.refresh_devices()
        except Exception:
            log.exception("the microphone would not reopen")
        self.reopened_at = time.monotonic()

    def finish(self, audio, how):
        if how not in ("overheard", "aside"):
            self.on_state("transcribing")
        began = time.monotonic()
        text = self.stt(audio)
        # WHEN THEY STOPPED TALKING, AND WHAT CAME BETWEEN THAT AND THE WORDS: THE SILENCE WAITED OUT, THEN THE TRANSCRIBING.
        self.timing = {"ended": began - self.waited, "waited": self.waited, "transcribed": time.monotonic() - began}
        if how == "aside" and not text:
            return
        if how == "carried":
            log.info("heard (carried on): %r", text)
            self.on_heard(text, how)
            return
        if how in ("barge", "aside"):
            # ON HEADPHONES NOTHING OF HIS COMES BACK, SO WORDS OF HIS THEY REPEAT ARE THEIRS.
            if self.mic is not None and not self.headphones and self.echo(text):
                log.info("heard his own words back: %r", text)
                text = ""
            log.info("heard (barge): %r", text)
            self.on_cut_in(text, not self.headphones and not self.holding)
            return
        if how in ("overheard", "woken"):
            command = addressed(text, self.name)
            if command is None and how == "woken":
                # THE CHIME ALREADY SAID HE WAS LISTENING, SO "SAM SING A RHYME" IS A REQUEST THOUGH "SING" OPENS NOTHING ON THE LIST.
                found = after_name(text, self.name)
                command = text if found is None else found
            if command is None:
                return
            log.info("heard: %r", text)
            # THE NAME ALONE, OR ONLY A GREETING AND THE NAME, IS OFTEN FOLLOWED BY A PAUSE AND THEN THE REQUEST.
            if not command or greeting_only(command, self.name):
                self.listen_now(wait=NAME_WAIT, announce=how == "overheard", greeting=command)
                return
            self.on_heard(command, "wake")
            return
        log.info("heard (%s): %r", how, text)
        if not text and how == "follow" and time.monotonic() < self.follow_until - 1.0:
            # A BREATH OR A CLICK ENDED THE WAIT; THE REQUEST MAY STILL BE COMING.
            with self.lock:
                if self.mode == "idle":
                    self.capture = []
                    self.endpoint = Endpoint(wait=self.follow_until - time.monotonic(), patience=self.patience)
                    self.mode = "follow"
            self.on_state("following")
            return
        if not text:
            if not self.greet():
                self.on_state("missed")
            return
        self.greeting = ""
        command = addressed(text, self.name)
        self.on_heard(command if command else text, how)

    def check_silence(self, block):
        """Notices a microphone that hands over nothing but zeros."""
        if np.any(block):
            self.zeros = 0.0
            return
        self.zeros += len(block) / RATE
        if self.zeros > 3 and not self.warned:
            self.warned = True
            self.on_state("silent-mic")
