"""The smile in the corner: shown or put away, and how big, from the settings."""

from types import SimpleNamespace

from happy.config import SMILE_SIZES, Config
from happy.ui import overlay, settings


def panel(tmp_path, monkeypatch):
    path = tmp_path / "config.toml"
    monkeypatch.setattr(settings, "Config", lambda: Config(path))
    changed = []
    view = settings.Settings(lambda word: None, changed=changed.append)
    view.send = lambda **extra: None
    return view, path, changed


def test_shown_at_its_usual_size_by_default(tmp_path):
    cfg = Config(tmp_path / "config.toml")
    assert cfg.get("face.show") is True and cfg.get("face.size") == "medium"
    assert overlay.smile_size(cfg) == overlay.SMILE_SIZE


def test_each_size_scales_the_window(tmp_path):
    cfg = Config(tmp_path / "config.toml")
    for name, scale in SMILE_SIZES.items():
        cfg.set("face.size", name)
        assert overlay.smile_size(cfg) == (round(96 * scale), round(56 * scale))


def test_an_unknown_size_is_the_usual_one(tmp_path):
    cfg = Config(tmp_path / "config.toml")
    cfg.set("face.size", "enormous")
    assert overlay.smile_size(cfg) == overlay.SMILE_SIZE


def test_settings_save_the_size_and_whether_it_shows(tmp_path, monkeypatch):
    view, path, changed = panel(tmp_path, monkeypatch)
    view.order({"do": "set", "key": "face.size", "value": "large"})
    view.order({"do": "set", "key": "face.show", "value": False})
    cfg = Config(path)
    assert cfg.get("face.size") == "large" and cfg.get("face.show") is False
    assert changed == ["face.size", "face.show"]
    # THE PLACE IT WAS DRAGGED TO SITS IN THE SAME TABLE AND IS KEPT.
    cfg.set("face.x", 10)
    cfg.save()
    view.order({"do": "set", "key": "face.size", "value": "small"})
    assert Config(path).get("face.x") == 10


def test_settings_refuse_what_is_not_a_size_or_a_switch(tmp_path, monkeypatch):
    view, path, changed = panel(tmp_path, monkeypatch)
    view.order({"do": "set", "key": "face.size", "value": "huge"})
    view.order({"do": "set", "key": "face.show", "value": "no"})
    assert changed == [] and Config(path).get("face.size") == "medium" and Config(path).get("face.show") is True


def test_without_a_tray_icon_the_smile_cannot_be_put_away(tmp_path, monkeypatch):
    view, path, _ = panel(tmp_path, monkeypatch)
    cfg = Config(path)
    cfg.set("face.show", False)
    cfg.save()
    view.smile_can_hide = lambda: False
    assert view.snapshot()["smile"]["show"] is True
    face = SimpleNamespace(tray=None, can_hide=lambda: overlay.Face.can_hide(face))
    monkeypatch.setattr(overlay, "Config", lambda: Config(path))
    assert overlay.Face.smile_wanted(face) is True
    face.tray = object()
    assert overlay.Face.smile_wanted(face) is False
