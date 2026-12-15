"""Whether a model on this computer will keep up: an estimate from its size, then how long its answers really took."""

import pytest

from happy import history
from happy.agent import fit

WINDOW = 32768
QWEN = {"general.architecture": "q", "q.block_count": 48, "q.attention.head_count": 32, "q.attention.head_count_kv": 4,
        "q.attention.key_length": 128, "q.attention.value_length": 128, "q.expert_count": 128, "q.expert_used_count": 8,
        "q.context_length": 262144}


def mac(gb, speed=100):
    return {"memory": gb * 1024 ** 3, "fast": gb * 1024 ** 3 * 0.67, "fast_speed": speed * 1e9}


def pc(gb, card):
    return {"memory": gb * 1024 ** 3, "fast": card * 1024 ** 3, "fast_speed": fit.CARD_SPEED}


def level(name, machine):
    return fit.judge(*fit.weigh(*fit.from_name(name), WINDOW), machine)[0]


def test_the_context_counts_towards_what_a_model_needs():
    need, active = fit.weigh(18.6e9, QWEN, WINDOW)
    assert 22e9 < need < 23e9
    assert active < 18.6e9 / 5


def test_on_a_mac(monkeypatch):
    monkeypatch.setattr(fit.sys, "platform", "darwin")
    assert level("qwen3-4b", mac(16)) == fit.GOOD
    assert level("qwen3-8b", mac(16)) == fit.SLOW
    assert level("qwen3-30b-a3b", mac(24, 200)) == fit.BAD
    assert level("qwen3-30b-a3b", mac(64, 400)) == fit.GOOD


def test_on_a_pc_it_is_the_graphics_card_that_counts(monkeypatch):
    monkeypatch.setattr(fit.sys, "platform", "win32")
    assert level("qwen3-8b", pc(16, 0)) == fit.BAD
    assert level("qwen3-8b", pc(16, 8)) == fit.GOOD


def test_how_long_answers_took_counts_once_there_are_enough():
    assert fit.measured([700, 130]) is None
    assert fit.measured([700, 130, 70])[0] == fit.BAD and "2 minutes" in fit.measured([700, 130, 70])[1]
    assert fit.measured([4, 6, 300])[0] == fit.GOOD


@pytest.mark.parametrize("name, billions", [("qwen3-4b", 4), ("llama-3.2-1b-instruct", 1), ("gemma-3-27b-it", 27)])
def test_a_size_is_read_from_a_name(name, billions):
    assert fit.from_name(name)[0] == pytest.approx(billions * 0.6e9)


def test_a_name_without_a_size_says_nothing(monkeypatch):
    monkeypatch.setattr(history, "took", lambda model: [])
    assert fit.from_name("my-own-model") is None
    assert fit.look("http://localhost:1234/v1", "my-own-model") is None
