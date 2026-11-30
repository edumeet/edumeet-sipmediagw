"""
eduMEET takes the camera at the resolution of its settings, 640 pixels wide by default. With a
bigger camera (VID_SIZE_WEBRTC) the gateway writes the resolution into the settings that the
eduMEET page reads from the browser, before the page loads.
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
PAGE_SCRIPT = "Page.addScriptToEvaluateOnNewDocument"


class Browsing:
    def __init__(self):
        self.room = {"config": {"webrtc_domain": "meet.example.org"}, "roomName": "room1"}
        self.driver = MagicMock()


def load():
    base = types.ModuleType("browsing")
    base.Browsing = Browsing
    spec = importlib.util.spec_from_file_location("edumeet_module", os.path.join(ROOT, "browsing/edumeet.py"))
    module = importlib.util.module_from_spec(spec)
    with patch.dict(sys.modules, {"browsing": base}):
        spec.loader.exec_module(module)
    return module


edumeet = load()


def loaded(monkeypatch, size):
    if size is None:
        monkeypatch.delenv("VID_SIZE_WEBRTC", raising=False)
    else:
        monkeypatch.setenv("VID_SIZE_WEBRTC", size)
    session = edumeet.EduMeet()
    session.loadPage()
    return session


def stored(session):
    """The value that the page script puts into the browser's storage, as redux-persist reads it."""
    source = session.driver.execute_cdp_cmd.call_args.args[1]["source"]
    value = re.search(r"localStorage\.setItem\(key, (\".*\")\);", source).group(1)
    return {name: json.loads(state) for name, state in json.loads(json.loads(value)).items()}


@pytest.mark.parametrize("size", [None, "", "wide", "640x360", "320x180"])
def test_the_default_camera_leaves_the_settings_alone(monkeypatch, size):
    session = loaded(monkeypatch, size)
    session.driver.execute_cdp_cmd.assert_not_called()
    session.driver.get.assert_called_once_with("https://meet.example.org/room1")


@pytest.mark.parametrize("size, resolution", [
    ("960x540", "high"), ("1280x720", "high"), ("1920x1080", "veryhigh"),
    ("3840x2160", "ultra"), ("7680x4320", "ultra"),
])
def test_a_bigger_camera_sets_its_resolution(monkeypatch, size, resolution):
    session = loaded(monkeypatch, size)
    assert stored(session) == {"settings": {"resolution": resolution}}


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
