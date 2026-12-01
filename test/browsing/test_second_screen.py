"""
The second video of the room system: one share or extra video of the meeting in a window of its own. The phone
asks, the room system grants its content channel, and the video is sent only then. The browser, baresip and the
clock are replaced.
"""
import os
import re
import socket
import sys
import threading

import pytest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "../../src"))
import secondScreen  # noqa: E402
from secondScreen import SecondScreen, floorEvent  # noqa: E402

MAIN = "main"


class Driver:
    """The part of selenium's driver that the second screen uses, and the meeting page in it."""

    def __init__(self):
        self.window_handles = [MAIN]
        self.state = None
        self.calls = []
        self.opens = True
        self.closed = []
        self.reasons = []
        self.counter = 0
        self.openKeys = {}
        self.closes = True
        self.late = False
        self.fails = ()

    def execute_script(self, script, *args):
        name = re.search(r"window\.meeting\.(\w+)", script).group(1)
        if name in self.fails:
            raise RuntimeError(name)
        if name == "secondScreenState":
            return dict(self.state) if self.state else None
        if name == "secondScreenOpen":
            self.calls.append(("open", args[0]))
            if not self.opens:
                return False
            self.counter += 1
            handle = "w%d" % self.counter
            self.openKeys[args[0]] = handle
            if not self.late:
                self.window_handles = self.window_handles + [handle]
            return True
        if name == "secondScreenClose":
            self.calls.append(("close", args[0]))
            if not self.closes:
                return False
            handle = self.openKeys.pop(args[0], None)
            self.window_handles = [w for w in self.window_handles if w != handle]
            return True
        if name == "secondScreenEnd":
            self.reasons.append(args[0])
            if self.state:
                self.state["wanted"] = False
            return True
        raise AssertionError(script)

    def execute_cdp_cmd(self, command, params):
        self.calls.append((command, params))
        if command in self.fails:
            raise RuntimeError(command)
        if command == "Browser.getWindowForTarget":
            return {"windowId": "id-of-" + params["targetId"]}
        if command == "Target.closeTarget":
            self.closed.append(params["targetId"])
            self.window_handles = [w for w in self.window_handles if w != params["targetId"]]


class Env:
    def __init__(self):
        self.now = 100.0
        self.driver = Driver()
        self.baresip = []
        self.focus = []
        self.screen = SecondScreen(self.driver, area=(2560, 0), size=(1280, 720), display=":99", fps=30,
                                   bitrate=2000000, baresip=self.baresip.append, focus=self.focusCommand,
                                   clock=lambda: self.now)
        self.screen.mainWindow = "main-window"

    def focusCommand(self, *args):
        self.focus.append(args)
        return ""

    def wish(self, wanted=True, count=1, key="a"):
        self.driver.state = {"wanted": wanted, "count": count, "key": key if count else None}

    def step(self, roomPresents=False, seconds=1.0):
        self.now += seconds
        self.screen.step(roomPresents)


@pytest.fixture
def env():
    return Env()


def shown(env, key="a"):
    """The second screen on, with the window of `key`."""
    env.wish(key=key)
    env.step()
    env.screen.floorChanged(True)
    env.step()
    assert env.screen.window
    env.baresip.clear()
    env.driver.calls.clear()
    env.driver.closed.clear()


def test_nothing_happens_before_the_page_knows_it(env):
    env.step()
    assert env.baresip == [] and env.driver.calls == []


def test_nothing_happens_without_a_wish(env):
    env.wish(wanted=False)
    env.step()
    env.step()
    assert env.baresip == [] and env.driver.calls == []


def test_the_channel_is_asked_for_once_and_nothing_is_sent_before_it_is_granted(env):
    env.wish()
    env.step()
    env.step()
    env.step()
    assert env.baresip == ["/floorreq"]
    assert env.screen.window is None and env.driver.calls == []


def test_the_video_and_the_window_after_the_grant(env):
    env.wish()
    env.step()
    env.screen.floorChanged(True)
    env.step()
    names = [c[0] for c in env.driver.calls]
    assert names == ["open", "Browser.getWindowForTarget"] + ["Browser.setWindowBounds"] * 3
    bounds = [c[1]["bounds"] for c in env.driver.calls if c[0] == "Browser.setWindowBounds"]
    assert bounds == [{"windowState": "normal"}, {"left": 2560, "top": 0, "width": 1280, "height": 720},
                      {"windowState": "fullscreen"}]
    assert env.baresip == ["/floorreq", "/slidesrc x11grab,:99+2560+0,1280x720,30,2000000"]
    env.step()
    assert env.baresip[-1].startswith("/slidesrc x11grab") and len(env.baresip) == 2


def test_the_meeting_window_gets_the_keys_back(env):
    env.wish()
    env.step()
    env.screen.floorChanged(True)
    env.step()
    assert env.focus == [("windowactivate", "--sync", "main-window")]


def test_a_meeting_window_that_is_not_known_is_not_activated(env):
    env.screen.mainWindow = None
    env.wish()
    env.step()
    env.screen.floorChanged(True)
    env.step()
    assert env.focus == [] and env.screen.window


def test_a_refusal_ends_the_wish(env):
    env.wish()
    env.step()
    env.screen.floorChanged(False)
    env.step()
    assert env.driver.reasons == ["refused"]
    assert not any(c.startswith("/slidesrc x11grab") for c in env.baresip)
    assert env.screen.floor == SecondScreen.IDLE


def test_no_answer_in_time_is_a_refusal(env):
    env.wish()
    env.step()
    env.step(seconds=11)
    assert env.driver.reasons == ["refused"] and env.screen.floor == SecondScreen.IDLE
    assert env.baresip == ["/floorreq", "/floorrel"]   # an answer that was lost must not keep the channel


def test_the_room_system_takes_the_channel_back(env):
    shown(env)
    env.screen.floorChanged(False)
    env.step()
    assert env.driver.reasons == ["taken"]
    assert env.baresip == ["/slidesrc fakevideo,nil,2x2,1,1000"]   # nothing to release: it is gone
    assert ("close", "a") in env.driver.calls and env.screen.window is None
    assert env.driver.window_handles == [MAIN]


def test_off_from_the_phone_releases_the_channel(env):
    shown(env)
    env.wish(wanted=False)
    env.step()
    assert env.baresip == ["/floorrel", "/slidesrc fakevideo,nil,2x2,1,1000"]
    assert ("close", "a") in env.driver.calls
    assert env.driver.window_handles == [MAIN]


def test_next_opens_the_new_window_before_the_old_one_is_closed(env):
    shown(env)
    env.wish(key="b", count=2)
    env.step()
    order = [c[0] for c in env.driver.calls]
    assert order[0] == "open" and order[-1] == "close"
    assert env.driver.calls[0] == ("open", "b") and env.driver.calls[-1] == ("close", "a")
    assert env.driver.window_handles == [MAIN, "w2"]
    assert env.baresip == []           # the same area, the video goes on
    assert env.screen.shown == "b"


def test_the_next_share_when_the_one_shown_ends(env):
    shown(env)
    env.driver.state = {"wanted": True, "count": 1, "key": "b"}
    env.step()
    assert env.screen.shown == "b" and env.driver.window_handles == [MAIN, "w2"]


def test_nothing_left_to_show_ends_it(env):
    shown(env)
    env.wish(count=0)
    env.step()
    assert env.driver.reasons == ["ended"] and env.driver.window_handles == [MAIN]
    assert "/floorrel" in env.baresip


def test_the_room_presenting_ends_it(env):
    shown(env)
    env.step(roomPresents=True)
    assert env.driver.reasons == ["roomPresents"]
    assert env.baresip == ["/floorrel", "/slidesrc fakevideo,nil,2x2,1,1000"]


def test_it_does_not_start_while_the_room_presents(env):
    env.wish()
    env.step(roomPresents=True)
    env.step(roomPresents=True)
    assert env.baresip == []
    assert env.driver.reasons == ["roomPresents"]


def test_a_window_that_went_away_is_opened_again(env):
    shown(env)
    env.driver.window_handles = [MAIN]
    env.step()
    assert env.driver.calls[0] == ("open", "a") and env.screen.window == "w2"
    for _ in range(5):
        env.step()
    assert env.driver.window_handles == [MAIN, "w2"] and env.driver.reasons == []


def test_a_window_that_goes_away_again_and_again_ends_it(env):
    shown(env)
    for _ in range(6):
        env.driver.window_handles = [MAIN]
        env.step()
    assert env.driver.reasons == ["failed"] and env.driver.window_handles == [MAIN]
    assert env.baresip == ["/floorrel", "/slidesrc fakevideo,nil,2x2,1,1000"]


def test_failures_of_an_earlier_start_do_not_count(env):
    env.wish()
    env.step()
    env.driver.opens = False
    env.screen.floorChanged(True)
    env.step()
    env.step()
    env.wish(wanted=False)
    env.step()
    env.wish()
    env.step()
    env.screen.floorChanged(True)
    env.step()
    env.step()
    assert env.driver.reasons == []
    env.driver.opens = True
    env.step()
    assert env.screen.window


def test_the_page_that_went_away_ends_it(env):
    shown(env)
    env.driver.state = None
    env.step()
    assert env.baresip == ["/floorrel", "/slidesrc fakevideo,nil,2x2,1,1000"]
    assert env.driver.window_handles == [MAIN] and env.screen.floor == SecondScreen.IDLE


def test_a_window_that_cannot_be_opened_ends_it_after_three_tries(env):
    env.wish()
    env.step()
    env.driver.opens = False
    env.screen.floorChanged(True)
    for _ in range(3):
        env.step()
    assert env.driver.reasons == ["failed"]
    assert env.screen.floor == SecondScreen.IDLE
    assert env.baresip[-2:] == ["/floorrel", "/slidesrc fakevideo,nil,2x2,1,1000"]


def test_a_window_the_page_does_not_close_is_closed_from_outside(env):
    shown(env)
    env.driver.closes = False
    env.wish(wanted=False)
    env.step()
    assert env.driver.closed == ["w1"]


def test_a_released_event_without_a_request_is_ignored(env):
    env.wish(wanted=False)
    env.screen.floorChanged(False)
    env.step()
    assert env.baresip == [] and env.driver.reasons == []


def test_a_grant_after_the_wish_was_dropped_is_given_back(env):
    env.wish()
    env.step()
    env.wish(wanted=False)
    env.step()
    env.baresip.clear()
    env.screen.floorChanged(True)
    env.step()
    assert env.baresip == ["/floorrel"] and env.screen.floor == SecondScreen.IDLE


@pytest.mark.parametrize("broken, windows", [
    ("secondScreenState", [MAIN]), ("secondScreenOpen", [MAIN]), ("secondScreenClose", [MAIN, "w2"])])
def test_a_page_that_fails_never_reaches_the_call(env, broken, windows):
    shown(env)
    env.driver.fails = (broken,)
    env.wish(key="b", count=2)
    for _ in range(5):
        env.step()
    assert env.driver.window_handles == windows


def test_a_window_is_closed_from_outside_when_the_page_does_not_answer(env):
    shown(env)
    env.driver.fails = ("secondScreenState", "secondScreenOpen", "secondScreenClose", "secondScreenEnd")
    env.step()
    assert env.driver.closed == ["w1"] and env.driver.window_handles == [MAIN]


def test_a_page_that_stops_answering_ends_the_second_screen_and_is_told_when_it_answers(env):
    shown(env)
    env.driver.fails = ("secondScreenState", "secondScreenEnd")
    for _ in range(4):
        env.step()
    assert env.baresip == ["/floorrel", "/slidesrc fakevideo,nil,2x2,1,1000"]
    assert env.driver.window_handles == [MAIN] and env.driver.reasons == []
    env.driver.fails = ()
    env.step()
    assert env.driver.reasons == ["failed"]
    env.step()
    assert env.baresip == ["/floorrel", "/slidesrc fakevideo,nil,2x2,1,1000"]


def test_a_failure_without_the_second_screen_changes_nothing(env):
    env.wish(wanted=False)
    env.driver.fails = ("secondScreenState",)
    env.step()
    env.driver.fails = ()
    env.step()
    assert env.baresip == [] and env.driver.reasons == []


def test_a_window_that_cannot_be_placed_is_closed(env):
    env.wish()
    env.step()
    env.driver.fails = ("Browser.setWindowBounds",)
    env.screen.floorChanged(True)
    for _ in range(4):
        env.step()
    assert env.driver.window_handles == [MAIN]
    assert env.driver.reasons == ["failed"]
    assert env.baresip[-2:] == ["/floorrel", "/slidesrc fakevideo,nil,2x2,1,1000"]


def test_a_window_that_comes_too_late_is_closed(env, monkeypatch):
    monkeypatch.setattr(secondScreen.time, "sleep", lambda s: setattr(env, "now", env.now + s))
    env.wish()
    env.step()
    env.driver.late = True
    env.screen.floorChanged(True)
    env.step()
    assert env.driver.window_handles == [MAIN]
    env.wish(wanted=False)
    env.driver.window_handles = [MAIN, "w1"]
    env.step()
    assert env.driver.closed == ["w1"] and env.driver.window_handles == [MAIN]


def test_xdotool_that_hangs_is_given_up(monkeypatch):
    def hang(*args, **kwargs):
        assert kwargs["timeout"] == secondScreen.COMMAND_TIMEOUT
        raise secondScreen.subprocess.TimeoutExpired("x", kwargs["timeout"])
    monkeypatch.setattr(secondScreen.subprocess, "run", hang)
    assert secondScreen.xdotool("getactivewindow") == ""


class ControlPort:
    """baresip's control port. `answers`: what each connection answers, None closes it without reading."""

    def __init__(self, monkeypatch, answers):
        self.answers = list(answers)
        self.commands = []
        self.server = socket.create_server(("127.0.0.1", 0))
        monkeypatch.setattr(secondScreen, "CONTROL", self.server.getsockname())
        monkeypatch.setattr(secondScreen, "COMMAND_TIMEOUT", 0.3)
        self.thread = threading.Thread(target=self.serve, daemon=True)
        self.thread.start()

    def serve(self):
        while self.answers:
            answer = self.answers.pop(0)
            connection, _ = self.server.accept()
            with connection:
                if answer is None:
                    continue
                command = b""
                while not command.endswith(b"\n"):
                    command += connection.recv(4096)
                self.commands.append(command.decode().strip())
                connection.sendall(answer)
                if answer == b"":
                    connection.recv(1)
                    threading.Event().wait(0.6)

    def done(self):
        self.thread.join(5)
        return self.commands


def test_a_command_goes_to_the_control_port_once(monkeypatch):
    port = ControlPort(monkeypatch, [b"//f/floorreq\nbfcp: requesting floor 2\n"])
    secondScreen.runBaresip("/floorreq")
    assert port.done() == ["/floorreq"]


def test_a_command_that_was_dropped_is_sent_again(monkeypatch):
    port = ControlPort(monkeypatch, [None, b"/floorrel\n"])
    secondScreen.runBaresip("/floorrel")
    assert port.done() == ["/floorrel"]


def test_a_control_port_that_does_not_answer_is_given_up(monkeypatch, capsys):
    port = ControlPort(monkeypatch, [b"", b"", b""])
    secondScreen.runBaresip("/floorrel")
    assert port.done() == ["/floorrel"] * 3
    assert "no answer" in capsys.readouterr().out


def test_no_control_port_is_not_an_error(monkeypatch, capsys):
    with socket.create_server(("127.0.0.1", 0)) as server:
        address = server.getsockname()
    monkeypatch.setattr(secondScreen, "CONTROL", address)
    secondScreen.runBaresip("/floorrel")
    assert "Second screen: /floorrel" in capsys.readouterr().out


def test_the_steps_keep_their_distance(env):
    env.wish()
    env.step(seconds=0.6)
    env.screen.step(False)
    env.screen.step(False)
    assert env.baresip == ["/floorreq"]


@pytest.mark.parametrize("param, expected", [
    ("bfcp,floor_granted,sip:room@example.org", True),
    ("bfcp,floor_released,sip:room@example.org", False),
    ("bfcp,other,x", None), ("video,floor_granted,x", None), ("", None), (None, None),
])
def test_the_event_of_the_room_system(param, expected):
    assert floorEvent(param) is expected
