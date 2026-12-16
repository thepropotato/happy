"""The mouse goes to a spot in the latest picture of the screen, in any app: never on a permission prompt, and never when the
screen or the person has moved on since that picture."""

import time

import pytest

from happy import tools
from happy.system import popups
from happy.tools import Image, screen


class Done(list):
    front, taken = "Maps", None


def plain(grey):
    """A picture of one even brightness."""
    from PySide6.QtCore import QBuffer
    from PySide6.QtGui import QColor, QImage

    picture, out = QImage(60, 40, QImage.Format.Format_RGB32), QBuffer()
    picture.fill(QColor(grey, grey, grey))
    out.open(QBuffer.OpenModeFlag.WriteOnly)
    picture.save(out, "PNG")
    return bytes(out.data())


@pytest.fixture
def desk(monkeypatch):
    """A second display, 3440 by 1440, right of the main one, with one window filling it; what the mouse did there is kept."""
    done, at = Done(), [(0, 0)]
    done.windows = [(7, (1000, 0, 3440, 1440), "Map")]
    done.shows = lambda: 120
    monkeypatch.setattr(screen.native, "trusted", lambda: True)
    monkeypatch.setattr(screen.native, "display", lambda: (1000, 0, 3440, 1440), raising=False)
    monkeypatch.setattr(screen.native, "screenshot", lambda box=None: plain(done.shows()))
    monkeypatch.setattr(screen.native, "stack", lambda: list(done.windows), raising=False)
    monkeypatch.setattr(screen.native, "frontmost", lambda: done.front)
    monkeypatch.setattr(screen.native, "pointer", lambda: done.taken or at[0], raising=False)
    monkeypatch.setattr(screen.native, "glide", lambda spot: at.__setitem__(0, spot), raising=False)
    monkeypatch.setattr(screen.native, "mouse", lambda action, spot, to=None, seconds=0: done.append((action, spot, to, seconds)), raising=False)
    monkeypatch.setattr(screen, "describe", lambda: "Front app: Maps")
    monkeypatch.setattr(screen.time, "sleep", lambda seconds: None)
    monkeypatch.setattr(popups, "guarding", lambda spot: None)
    monkeypatch.setattr(screen, "view", None)
    before = tools.stage.set(None)
    yield done
    tools.stage.reset(before)


def near(spot, x, y):
    return abs(spot[0] - x) < 3 and abs(spot[1] - y) < 3


def test_a_spot_in_the_picture_is_that_spot_on_its_display(desk):
    said = screen.look_at_screen()
    assert isinstance(said, Image) and "1440 wide and 602 high" in said.note
    assert isinstance(screen.mouse("click", "the pin", 720, 301), Image)
    assert desk[0][0] == "click" and near(desk[0][1], 1000 + 1720, 720)


def test_a_closer_look_is_aimed_in_and_stays_inside_the_display(desk):
    screen.look_at_screen()
    screen.look_at_screen(x=1439, y=601)
    left, top, wide, tall = screen.view.box
    assert round(left + wide) == 4440 and round(top + tall) == 1440
    screen.mouse("click", "the corner", 1439, 601)
    assert near(desk[0][1], 4440, 1440)
    # THE NEW PICTURE IS OF THE SAME PART, SO THE SPOTS IN IT STAY WHERE THEY WERE.
    assert screen.view.box == (left, top, wide, tall)


def test_dragging_needs_somewhere_to_let_go(desk):
    screen.look_at_screen()
    assert screen.mouse("drag", "the slider", 10, 10).startswith("Error") and desk == []
    screen.mouse("drag", "the slider", 10, 10, 720, 301)
    assert near(desk[0][2], 2720, 720)


def test_a_press_is_held_as_long_as_asked_and_never_for_good(desk):
    screen.look_at_screen()
    screen.mouse("hold", "the icon", 720, 301)
    screen.mouse("hold", "the icon", 720, 301, seconds=500)
    screen.mouse("drag", "the card", 720, 301, 10, 10, seconds=1.5)
    screen.mouse("click", "the pin", 720, 301)
    assert [each[3] for each in desk] == [1, screen.HELD, 1.5, 0]


def test_without_a_recent_picture_or_outside_it_nothing_is_pressed(desk):
    assert "look_at_screen" in screen.mouse("click", "it", 5, 5)
    screen.look_at_screen()
    assert "outside" in screen.mouse("click", "it", 2000, 5)
    screen.view.at = time.monotonic() - screen.FRESH - 1
    assert "look_at_screen" in screen.mouse("click", "it", 5, 5) and desk == []


@pytest.mark.parametrize("end", [(5, 5, None, None), (900, 300, 5, 5)])
def test_a_permission_prompt_is_never_clicked(desk, monkeypatch, end):
    prompt = {"app": "UserNotificationCenter", "text": "“Happy” would like to access your photos", "buttons": ["Allow"], "guarded": True}
    monkeypatch.setattr(popups, "guarding", lambda spot: prompt if spot[0] < 1100 else None)
    screen.look_at_screen()
    said = screen.mouse("drag" if end[2] else "click", "Allow", *end)
    assert said.startswith("Error") and "answer_permission" in said and desk == []


def test_a_prompt_covers_only_its_own_window(monkeypatch):
    monkeypatch.setattr(popups, "windows", lambda: {
        4: {"id": 4, "owner": "UserNotificationCenter", "pid": 1, "level": 8, "title": "", "box": (100, 100, 300, 200)},
        5: {"id": 5, "owner": "Maps", "pid": 2, "level": 0, "title": "", "box": (0, 0, 900, 900)}})
    monkeypatch.setattr(popups, "read", lambda window, small=True: {"app": window["owner"], "text": "", "buttons": []})
    assert popups.guarding((150, 150))["id"] == 4 and popups.guarding((50, 50)) is None


def test_a_picture_is_never_big_enough_to_be_shrunk_again():
    for shape in ((3440, 1440), (1440, 932), (1920, 1080), (1080, 1920), (500, 400)):
        wide, tall = screen.fitted(*shape)
        assert max(wide, tall) <= screen.LONGEST and wide * tall <= screen.MOST and abs(wide / tall - shape[0] / shape[1]) < 0.01


def test_only_a_brain_that_sees_has_the_mouse():
    assert "mouse" in {t.name for t in tools.available(local=False)}
    assert "mouse" not in {t.name for t in tools.available(local=True)}


def test_a_screen_that_cannot_be_pictured_says_why(desk, monkeypatch):
    def refused(box=None):
        raise screen.Failed("Happy needs Screen Recording")

    monkeypatch.setattr(screen.native, "screenshot", refused)
    assert "Screen Recording" in screen.look_at_screen()


def held_back(desk, why):
    said = screen.mouse("click", "Send", 720, 301)
    assert isinstance(said, Image) and "Nothing was pressed" in said.note and why in said.note and desk == []
    return True


def test_a_window_that_came_over_the_spot_is_not_clicked(desk):
    screen.look_at_screen()
    desk.windows.insert(0, (8, (2000, 300, 1500, 900), "Mail"))
    assert held_back(desk, "another window")
    # THE PICTURE THAT CAME BACK SHOWS THE NEW WINDOW, SO A SPOT CHOSEN FROM IT IS GOOD.
    assert "done" in screen.mouse("click", "Reply", 720, 301).note and len(desk) == 1


def test_a_window_elsewhere_on_the_screen_changes_nothing(desk):
    screen.look_at_screen()
    desk.windows.insert(0, (8, (1000, 0, 200, 100), "Notes"))
    assert "done" in screen.mouse("click", "the pin", 720, 301).note


def test_a_window_moved_or_gone_is_not_clicked(desk):
    screen.look_at_screen()
    desk.windows[0] = (7, (1300, 0, 3140, 1440), "Map")
    assert held_back(desk, "window moved")
    desk.windows.clear()
    assert held_back(desk, "another window")


def test_a_page_that_changed_under_the_spot_is_not_clicked(desk):
    screen.look_at_screen()
    desk.shows = lambda: 220
    assert held_back(desk, "looks different")


def test_what_never_stands_still_can_be_clicked_while_its_page_is_the_same(desk):
    screen.look_at_screen()
    frames = iter([220, 20] * 10)
    desk.shows = lambda: next(frames)
    assert "done" in screen.mouse("click", "the video", 720, 301).note
    screen.look_at_screen()
    desk.clear()
    desk.windows[0] = (7, (1000, 0, 3440, 1440), "Another page")
    assert held_back(desk, "looks different")


def test_a_mouse_in_their_hand_is_left_to_them(desk):
    screen.look_at_screen()
    desk.taken = (1200, 900)
    assert held_back(desk, "moving the mouse themselves")


def test_where_a_drag_ends_is_looked_at_too(desk):
    screen.look_at_screen()
    desk.windows.insert(0, (8, (1000, 0, 200, 200), "Bin"))
    said = screen.mouse("drag", "the file", 720, 301, 20, 20)
    assert "Nothing was pressed" in said.note and desk == []


def test_keys_go_nowhere_once_they_switched_to_another_app(desk, monkeypatch):
    typed = []
    monkeypatch.setattr(screen, "in_the_way", lambda keys: "")
    monkeypatch.setattr(screen.native, "press", typed.append)
    monkeypatch.setattr(screen.native, "paste", typed.append)
    screen.look_at_screen()
    desk.front = "Mail"
    assert "Mail is in front now, where Maps was" in screen.type_text("Pune") and typed == []
    # TOLD ONCE, HAPPY KNOWS WHAT IS IN FRONT AND MAY GO ON.
    assert screen.type_text("Pune") == "Typed it."
    desk.front = "Notes"
    assert screen.press_keys("cmd+s").startswith("Error") and typed == ["Pune"]
    desk.front = "Mail"
    assert screen.use_app("click", target="Send").startswith("Error")


def test_an_app_happy_opened_himself_is_not_taken_for_theirs(desk, monkeypatch):
    import asyncio

    monkeypatch.setattr(screen.native, "paste", lambda text: None)
    monkeypatch.setitem(tools.REGISTRY, "opens", tools.Tool("opens", lambda: None, "", {"required": []}, looks=True))
    screen.look_at_screen()
    asyncio.run(tools.call("opens", {}))
    desk.front = "Notes"
    assert screen.type_text("milk") == "Typed it."
