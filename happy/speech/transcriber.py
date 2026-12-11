"""Speech to text with NVIDIA Parakeet, run on the CPU through sherpa-onnx."""

import os
import threading

import numpy as np
import sherpa_onnx

from happy.speech import models

RATE = 16000
# A LONG VOICE NOTE IS HEARD IN STRETCHES OF ABOUT THIS LENGTH, EACH CUT AT ITS QUIETEST MOMENT NEAR THE END,
# SO NO WORD IS SPLIT IN TWO AND NO STRETCH IS TOO LONG FOR THE MODEL.
STRETCH_SECONDS = 25
LOOK_BACK_SECONDS = 5


def stretches(samples, rate=RATE):
    """The samples in pieces of at most STRETCH_SECONDS, each ending where it is quietest."""
    longest, back, frame = STRETCH_SECONDS * rate, LOOK_BACK_SECONDS * rate, rate // 10
    start = 0
    while len(samples) - start > longest:
        window = samples[start + longest - back:start + longest]
        frames = np.abs(window[:len(window) // frame * frame]).reshape(-1, frame).mean(axis=1)
        cut = start + longest - back + int(np.argmin(frames)) * frame + frame // 2
        yield samples[start:cut]
        start = cut
    yield samples[start:]


class Transcriber:
    def __init__(self):
        folder = models.ensure(["stt"])["stt"]
        self.recognizer = sherpa_onnx.OfflineRecognizer.from_transducer(
            encoder=str(folder / "encoder.int8.onnx"),
            decoder=str(folder / "decoder.int8.onnx"),
            joiner=str(folder / "joiner.int8.onnx"),
            tokens=str(folder / "tokens.txt"),
            num_threads=min(4, os.cpu_count() or 2),
            model_type="nemo_transducer",
        )
        # THE MICROPHONE AND THE WHATSAPP GROUP SHARE THE ONE MODEL; IT HEARS ONE OF THEM AT A TIME.
        self.lock = threading.Lock()

    def __call__(self, samples: np.ndarray) -> str:
        if len(samples) < RATE // 4:
            return ""
        words = []
        for piece in stretches(samples.astype(np.float32)):
            if len(piece) < RATE // 4:
                continue
            with self.lock:
                stream = self.recognizer.create_stream()
                stream.accept_waveform(RATE, piece)
                self.recognizer.decode_stream(stream)
                words.append(stream.result.text.strip())
        return " ".join(w for w in words if w)
