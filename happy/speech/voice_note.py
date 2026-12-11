"""WhatsApp voice notes: read from Ogg/Opus into samples to transcribe, and Happy's voice written into one."""

import io

import numpy as np
import soundfile as sf

# OPUS IS ONLY MADE AT THESE RATES; ANY OTHER VOICE IS BROUGHT UP TO THE HIGHEST.
OPUS_RATES = (8000, 12000, 16000, 24000, 48000)
# WHATSAPP DRAWS A VOICE NOTE AS THIS MANY BARS, EACH 0 TO 100.
BARS = 64


def resampled(samples, have, want):
    """The same sound at another rate. A whole-number step down averages, so nothing above the new rate folds back in."""
    if have == want or not len(samples):
        return samples.astype(np.float32)
    if have > want and have % want == 0:
        step = have // want
        whole = len(samples) // step * step
        return samples[:whole].reshape(-1, step).mean(axis=1).astype(np.float32)
    count = max(1, int(round(len(samples) * want / have)))
    return np.interp(np.linspace(0, len(samples) - 1, count), np.arange(len(samples)), samples).astype(np.float32)


def read(source, rate=16000):
    """A voice note, from a path or its bytes, as mono samples at the given rate."""
    data, have = sf.read(io.BytesIO(source) if isinstance(source, bytes) else source, dtype="float32", always_2d=True)
    return resampled(data.mean(axis=1), have, rate)


def ogg(samples, rate):
    """Samples as an Ogg/Opus file, the form WhatsApp plays as a voice note."""
    if rate not in OPUS_RATES:
        samples, rate = resampled(samples, rate, 48000), 48000
    out = io.BytesIO()
    sf.write(out, np.clip(samples, -1, 1).astype(np.float32), rate, format="OGG", subtype="OPUS")
    return out.getvalue()


def waveform(samples, bars=BARS):
    """How loud each stretch of the note is, as WhatsApp draws it."""
    if not len(samples):
        return bytes(bars)
    peaks = np.array([np.abs(part).max() if len(part) else 0.0 for part in np.array_split(samples, bars)])
    top = peaks.max() or 1.0
    return bytes(int(round(100 * peak / top)) for peak in peaks)
