#!/usr/bin/env python
"""
The second video of the room system: one shared screen or extra video of the
meeting, in a window of its own on a third area of the virtual screen.

It starts only when the phone asks for it, and the room system decides: it is
asked for its content channel (BFCP), and the video is sent only after it
granted the channel. When the room system takes the channel back, or presents
itself, the second video ends and does not come back by itself. The meeting
picture never changes: every share stays in it.

step() runs in the browsing loop and never raises: a failure ends the second video, not the call.
floorChanged() comes from the event handler.
"""
import collections
import socket
import subprocess
import time

STEP_INTERVAL = 0.5
FLOOR_TIMEOUT = 10
WINDOW_TIMEOUT = 3
CLOSE_TIMEOUT = 1
PLACE_ATTEMPTS = 3
CONTROL = ("127.0.0.1", 5555)
COMMAND_TIMEOUT = 2
COMMAND_ATTEMPTS = 3


def floorEvent(param):
    """What a baresip "MODULE" event says about the content channel: True granted, False refused, taken
    back or released, None for another event."""
    module, event = ((param or '').split(',') + ['', ''])[:2]
    if module != 'bfcp':
        return None
    return {'floor_granted': True, 'floor_released': False}.get(event)


def firstLine(error):
    return (str(error).splitlines() or [type(error).__name__])[0]


def control(command):
    """What the control port of baresip answers to a command."""
    answer = b""
    with socket.create_connection(CONTROL, timeout=COMMAND_TIMEOUT) as connection:
        connection.sendall((command + "\n").encode())
        connection.shutdown(socket.SHUT_WR)
        try:
            while True:
                part = connection.recv(4096)
                if not part:
                    break
                answer += part
        except socket.timeout:
            pass
    return answer.decode(errors="replace")


# The control port has one connection: another command at the same moment, such as the one of the media
# statistics, closes it, and a command that was not read yet is lost. A command that was read is echoed.
def runBaresip(command):
    name = command.split()[0].lstrip("/")
    error = "no answer"
    for _ in range(COMMAND_ATTEMPTS):
        try:
            if name in control(command):
                return
        except OSError as e:
            error = firstLine(e)
    print("Second screen: {}: {}".format(command, error), flush=True)


def xdotool(*args):
    try:
        return subprocess.run(("xdotool",) + args, capture_output=True, text=True, timeout=COMMAND_TIMEOUT).stdout.strip()
    except (OSError, subprocess.TimeoutExpired) as e:
        print("Second screen: xdotool: {}".format(firstLine(e)), flush=True)
        return ""


class SecondScreen:
    IDLE, ASKED, HELD = 'idle', 'asked', 'held'

    def __init__(self, driver, area=(2560, 0), size=(1280, 720), display=":99",
                 fps=30, bitrate=2000000, baresip=runBaresip, focus=xdotool, clock=time.monotonic):
        self.driver = driver
        self.area = area
        self.size = size
        self.display = display
        self.fps = fps
        self.bitrate = bitrate
        self.baresip = baresip
        self.focus = focus
        self.clock = clock
        self.floor = self.IDLE
        self.askedAt = 0
        self.window = None
        self.shown = None
        self.keys = {}
        self.streaming = False
        self.failures = 0
        self.broken = False
        self.pending = None
        self.before = None
        self.lastStep = -STEP_INTERVAL
        self.mainWindow = None
        self.events = collections.deque()

    # The BFCP event: from another thread, taken in by the next step().
    def floorChanged(self, granted):
        self.events.append(granted)

    def step(self, roomPresents):
        now = self.clock()
        if now - self.lastStep < STEP_INTERVAL:
            return
        self.lastStep = now
        try:
            self.update(now, roomPresents)
            self.broken = False
        except Exception as e:
            if not self.broken:
                print("Second screen: {}".format(firstLine(e)), flush=True)
            self.broken = True
            if self.floor != self.IDLE or self.window or self.streaming:
                self.pending = 'failed'
                self.stop()

    def update(self, now, roomPresents):
        while self.events:
            self.takeEvent(self.events.popleft())
        self.closeLate()
        if self.pending:
            self.tellPage(self.pending)
            self.pending = None
        state = self.pageState()
        if state is None:
            if self.floor != self.IDLE or self.window:
                self.stop()
            return
        if roomPresents or not state['wanted'] or not state['count']:
            if self.floor != self.IDLE or self.window:
                self.stop()
            if state['wanted']:
                self.tellPage('roomPresents' if roomPresents else 'ended')
            return
        if self.floor == self.IDLE:
            self.askFloor(now)
        elif self.floor == self.ASKED:
            if now - self.askedAt > FLOOR_TIMEOUT:
                # The answer may be lost: the channel is given back in any case.
                self.baresip("/floorrel")
                self.refused()
        else:
            # Before the window, as the room system shows what it gets from the grant on.
            self.startVideo()
            if state['key'] != self.shown or self.window not in self.windows():
                self.show(state['key'])

    def takeEvent(self, granted):
        if granted:
            if self.floor == self.ASKED:
                self.floor = self.HELD
            elif self.floor == self.IDLE:
                # The answer came after the wish was dropped: the room system must not wait for a video.
                self.baresip("/floorrel")
            return
        if self.floor == self.ASKED:
            self.refused()
        elif self.floor == self.HELD:
            # The room system took the channel: there is nothing to release.
            self.floor = self.IDLE
            self.stop()
            self.tellPage('taken')

    def askFloor(self, now):
        self.floor = self.ASKED
        self.askedAt = now
        print("Second screen: asking the room system for its content channel", flush=True)
        self.baresip("/floorreq")

    def refused(self):
        self.floor = self.IDLE
        self.stop()
        print("Second screen: refused by the room system", flush=True)
        self.tellPage('refused')

    def show(self, key):
        handle = self.open(key)
        if handle is not None:
            # The same video again: its window went away, which must not go on for ever.
            again = key == self.shown
            self.keys[handle] = key
            previous, self.window, self.shown = self.window, handle, key
            # The new window is above the old one: the area is never empty.
            if previous in self.windows():
                self.close(previous)
            else:
                self.keys.pop(previous, None)
            if not again:
                self.failures = 0
                return
        self.failures += 1
        if self.failures >= PLACE_ATTEMPTS:
            print("Second screen: the window could not be opened", flush=True)
            self.stop()
            self.tellPage('failed')

    def startVideo(self):
        if self.streaming:
            return
        self.streaming = True
        x, y = self.area
        self.baresip("/slidesrc x11grab,{}+{}+{},{}x{},{},{}".format(
            self.display, x, y, self.size[0], self.size[1], self.fps, self.bitrate))

    def stop(self):
        # The channel first: the room system must not show the placeholder.
        if self.floor in (self.ASKED, self.HELD):
            self.baresip("/floorrel")
        self.floor = self.IDLE
        if self.streaming:
            self.streaming = False
            self.baresip("/slidesrc fakevideo,nil,2x2,1,1000")
        if self.window:
            self.close(self.window)
        self.window = None
        self.shown = None
        self.failures = 0

    # The window of the share of `key` is opened by the page itself, then placed on the second area.
    def open(self, key):
        known = set(self.windows())
        if self.mainWindow is None:
            self.mainWindow = self.focus("getactivewindow") or None
        if not self.page("secondScreenOpen", key):
            return None
        deadline = self.clock() + WINDOW_TIMEOUT
        while self.clock() < deadline:
            new = [w for w in self.windows() if w not in known]
            if new:
                try:
                    self.place(new[0])
                except Exception as e:
                    print("Second screen: window not placed: {}".format(firstLine(e)), flush=True)
                    self.keys[new[0]] = key
                    self.close(new[0])
                    self.before = known
                    return None
                return new[0]
            time.sleep(0.1)
        self.before = known
        return None

    # A window that appeared after it was given up, or that stayed, is over the meeting picture: it goes.
    def closeLate(self):
        if self.before is None:
            return
        late = [w for w in self.windows() if w not in self.before and w != self.window]
        for handle in late:
            self.driver.execute_cdp_cmd('Target.closeTarget', {'targetId': handle})
        if self.window or late:
            self.before = None

    def place(self, handle):
        window = self.driver.execute_cdp_cmd('Browser.getWindowForTarget', {'targetId': handle})['windowId']
        x, y = self.area
        for bounds in ({'windowState': 'normal'},
                       {'left': x, 'top': y, 'width': self.size[0], 'height': self.size[1]},
                       {'windowState': 'fullscreen'}):
            self.driver.execute_cdp_cmd('Browser.setWindowBounds', {'windowId': window, 'bounds': bounds})
        # The buttons of the phone arrive as keys in the focused window: the meeting has to have them.
        if self.mainWindow:
            self.focus("windowactivate", "--sync", self.mainWindow)

    # The page closes the window with the same button, so that it knows the window is gone. A window that stays
    # (its video ended, the page did not answer) is closed from outside.
    def close(self, handle):
        key = self.keys.pop(handle, None)
        try:
            if key and self.page("secondScreenClose", key):
                deadline = self.clock() + CLOSE_TIMEOUT
                while handle in self.windows() and self.clock() < deadline:
                    time.sleep(0.1)
        except Exception as e:
            print("Second screen: window not closed by the page: {}".format(firstLine(e)), flush=True)
        try:
            if handle in self.windows():
                self.driver.execute_cdp_cmd('Target.closeTarget', {'targetId': handle})
        except Exception as e:
            print("Second screen: window not closed: {}".format(firstLine(e)), flush=True)

    def windows(self):
        return self.driver.window_handles

    def page(self, name, *args):
        return self.driver.execute_script(
            "return (window.meeting && window.meeting.{0}) ? window.meeting.{0}.apply(window.meeting, arguments) : null;"
            .format(name), *args)

    def pageState(self):
        return self.page("secondScreenState")

    # The room system refused, took the channel, or the room presents: the page forgets the wish.
    def tellPage(self, reason):
        self.page("secondScreenEnd", reason)
