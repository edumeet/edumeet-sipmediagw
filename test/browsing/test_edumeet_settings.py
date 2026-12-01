"""
eduMEET takes the camera at the resolution of its settings, 640 pixels wide by default, and captures
a shared screen at 5 fps. With a bigger camera (VID_SIZE_WEBRTC) or a frame rate for the shared screen
(VID_FPS_SHARE) the gateway writes them into the settings that the eduMEET page reads from the browser,
before the page loads.
"""
import importlib.util
import json
import os
import re
import sys
import types
from unittest.mock import MagicMock, patch

import pytest

ROOT = os.path.join(os.path.dirname(__file__), "../..")
sys.path.insert(0, os.path.join(ROOT, "src"))   # secondScreen, which the module imports
PAGE_SCRIPT = "Page.addScriptToEvaluateOnNewDocument"


class Browsing:
    def __init__(self):
        self.room = {"config": {"webrtc_domain": "meet.example.org"}, "roomName": "room1"}
        self.driver = MagicMock()


def load():
    base = types.ModuleType("browsing")
    base.Browsing = Browsing
    base.slideBitrate = lambda fps: 1000000
    base.slideFrameRate = lambda: 5
    spec = importlib.util.spec_from_file_location("edumeet_module", os.path.join(ROOT, "browsing/edumeet.py"))
    module = importlib.util.module_from_spec(spec)
    with patch.dict(sys.modules, {"browsing": base}):
        spec.loader.exec_module(module)
    return module


edumeet = load()


def loaded(monkeypatch, size, fps=None):
    for name, value in (("VID_SIZE_WEBRTC", size), ("VID_FPS_SHARE", fps)):
        if value is None:
            monkeypatch.delenv(name, raising=False)
        else:
            monkeypatch.setenv(name, value)
    session = edumeet.EduMeet()
    session.loadPage()
    return session


def stored(session):
    """The value that the page script puts into the browser's storage, as redux-persist reads it."""
    source = session.driver.execute_cdp_cmd.call_args.args[1]["source"]
    value = re.search(r"localStorage\.setItem\(key, (\".*\")\);", source).group(1)
    return {name: json.loads(state) for name, state in json.loads(json.loads(value)).items()}


@pytest.mark.parametrize("size", [None, "", "wide", "640x360", "320x180"])
def test_the_default_camera_is_left_alone(monkeypatch, size):
    session = loaded(monkeypatch, size)
    assert stored(session) == {"settings": {"screenSharingResolution": "ultra"}}
    session.driver.get.assert_called_once_with("https://meet.example.org/room1")


@pytest.mark.parametrize("size, resolution", [
    ("960x540", "high"), ("1280x720", "high"), ("1920x1080", "veryhigh"),
    ("3840x2160", "ultra"), ("7680x4320", "ultra"),
])
def test_a_bigger_camera_sets_its_resolution(monkeypatch, size, resolution):
    session = loaded(monkeypatch, size)
    assert stored(session) == {"settings": {"screenSharingResolution": "ultra", "resolution": resolution}}


@pytest.mark.parametrize("fps", [None, "", "fast", "0", "-5", "61"])
def test_a_share_frame_rate_that_is_not_usable_is_left_alone(monkeypatch, fps):
    session = loaded(monkeypatch, "640x360", fps)
    assert stored(session) == {"settings": {"screenSharingResolution": "ultra"}}


@pytest.mark.parametrize("fps", ["1", "15", "30", "60"])
def test_the_share_frame_rate_goes_into_the_settings(monkeypatch, fps):
    session = loaded(monkeypatch, "640x360", fps)
    assert stored(session) == {"settings": {"screenSharingResolution": "ultra", "screenSharingFrameRate": int(fps)}}


def test_camera_and_share_go_together(monkeypatch):
    session = loaded(monkeypatch, "1280x720", "30")
    assert stored(session) == {"settings": {
        "screenSharingResolution": "ultra", "resolution": "high", "screenSharingFrameRate": 30}}


def test_the_settings_are_there_before_the_page(monkeypatch):
    session = loaded(monkeypatch, "1280x720")
    assert [name for name, _, _ in session.driver.mock_calls] == ["execute_cdp_cmd", "get"]
    assert session.driver.execute_cdp_cmd.call_args.args[0] == PAGE_SCRIPT


def test_the_call_goes_on_when_the_browser_refuses_the_script(monkeypatch):
    monkeypatch.setenv("VID_SIZE_WEBRTC", "1280x720")
    session = edumeet.EduMeet()
    session.driver.execute_cdp_cmd.side_effect = RuntimeError("unknown command")
    session.loadPage()
    session.driver.get.assert_called_once_with("https://meet.example.org/room1")


def test_settings_of_an_earlier_load_stay(monkeypatch):
    session = loaded(monkeypatch, "1280x720")
    assert "if (!localStorage.getItem(key))" in session.driver.execute_cdp_cmd.call_args.args[1]["source"]


# The second screen: a failure of it never ends the call

def session_with_second_screen(monkeypatch, layout="true", audioOnly=None, slide="1280x720"):
    monkeypatch.setenv("DUAL_SCREEN_LAYOUT", layout)
    monkeypatch.setenv("VID_SIZE_SLIDE", slide)
    monkeypatch.setenv("DISPLAY", ":99")
    monkeypatch.delenv("AUDIO_ONLY", raising=False)
    if audioOnly:
        monkeypatch.setenv("AUDIO_ONLY", audioOnly)
    session = edumeet.EduMeet()
    session.width, session.height, session.screenShared = 1280, 720, False
    monkeypatch.setattr(edumeet, "SecondScreen", MagicMock())
    monkeypatch.setattr(edumeet, "xdotool", MagicMock(return_value=""))
    return session


def test_the_second_screen_gets_the_third_area(monkeypatch):
    session = session_with_second_screen(monkeypatch)
    session.manageLayout()
    session.screenShared = True
    session.manageLayout()
    assert edumeet.SecondScreen.call_count == 1
    assert edumeet.SecondScreen.call_args.kwargs == {
        "area": (2560, 0), "size": (1280, 720), "display": ":99", "fps": 5, "bitrate": 1000000}
    assert [c.args for c in session.second.step.call_args_list] == [(False,), (True,)]
    session.driver.execute_script.assert_called_once_with("window.meeting.secondScreenEnabled = true;")


def test_the_second_screen_never_reaches_over_its_area(monkeypatch):
    session = session_with_second_screen(monkeypatch, slide="1920x1080")
    session.manageLayout()
    assert edumeet.SecondScreen.call_args.kwargs["size"] == (1280, 720)


@pytest.mark.parametrize("layout, audioOnly", [("false", None), ("", None), ("true", "true")])
def test_no_second_screen(monkeypatch, layout, audioOnly):
    session = session_with_second_screen(monkeypatch, layout, audioOnly)
    session.manageLayout()
    session.floorChanged(True)
    assert session.second is None and session.driver.execute_script.call_count == 0


@pytest.mark.parametrize("slide, fails", [("large", False), ("1280x720", True)])
def test_a_second_screen_that_cannot_start_is_off_for_the_call(monkeypatch, slide, fails):
    session = session_with_second_screen(monkeypatch, slide=slide)
    if fails:
        session.driver.execute_script.side_effect = RuntimeError("no page")
    session.manageLayout()
    session.manageLayout()
    assert session.second is None and session.driver.execute_script.call_count == (1 if fails else 0)


def test_the_channel_events_go_to_the_second_screen(monkeypatch):
    session = session_with_second_screen(monkeypatch)
    session.floorChanged(True)
    session.manageLayout()
    session.floorChanged(False)
    session.second.floorChanged.assert_called_once_with(False)


# The focus stays on the meeting: the buttons of the phone are keys for the focused window

class Screen:
    """xdotool, with the windows of the virtual screen."""

    def __init__(self, monkeypatch, session, windows=("10",), active="10"):
        self.windows, self.active, self.calls, self.now = list(windows), active, [], 100.0
        monkeypatch.setattr(edumeet, "xdotool", self)
        monkeypatch.setattr(edumeet.time, "monotonic", lambda: self.now)
        self.session = session

    def __call__(self, *args):
        self.calls.append(args)
        if args[0] == "search":
            return "\n".join(self.windows)
        if args[0] == "getactivewindow":
            return self.active
        self.active = args[-1]
        return ""

    def loop(self, seconds=1.0):
        self.now += seconds
        self.session.manageLayout()

    def activated(self):
        return [c[-1] for c in self.calls if c[0] == "windowactivate"]


@pytest.mark.parametrize("layout", ["true", "false"])
def test_the_meeting_gets_the_focus_back(monkeypatch, layout):
    session = session_with_second_screen(monkeypatch, layout=layout)
    screen = Screen(monkeypatch, session)
    screen.loop()
    screen.loop()
    assert screen.activated() == []
    for other in ("77", ""):                 # the window "is sharing your screen", then no window at all
        screen.active = other
        screen.loop()
        assert screen.active == "10"
    assert screen.activated() == ["10", "10"]


def test_the_meeting_window_is_found_once_at_the_start(monkeypatch):
    session = session_with_second_screen(monkeypatch)
    screen = Screen(monkeypatch, session, windows=())
    screen.loop()
    assert session.meetingWindow is None and screen.activated() == []
    screen.windows = ["10"]
    screen.loop()
    screen.windows = ["10", "55"]            # the window of the second screen has a Chromium title too
    screen.active = "55"
    screen.loop()
    assert session.meetingWindow == "10" and screen.active == "10"
    assert session.second.mainWindow == "10"


def test_the_focus_is_checked_once_a_second(monkeypatch):
    session = session_with_second_screen(monkeypatch)
    screen = Screen(monkeypatch, session)
    for _ in range(50):
        screen.loop(seconds=0.02)
    assert len([c for c in screen.calls if c[0] == "getactivewindow"]) <= 2


def test_an_audio_call_has_no_window(monkeypatch):
    session = session_with_second_screen(monkeypatch, audioOnly="true")
    screen = Screen(monkeypatch, session)
    screen.loop()
    assert screen.calls == []
