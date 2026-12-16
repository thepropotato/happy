"""Voice notes from the phone, read into samples to transcribe."""

import io

import numpy as np
import soundfile as sf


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
