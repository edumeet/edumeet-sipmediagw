#!/usr/bin/env python
import json
import os
import sys
import time
import traceback
from browsing import Browsing, slideBitrate, slideFrameRate
from secondScreen import SecondScreen, xdotool

# The camera widths of eduMEET above its default, 'medium' (640 pixels).
CAMERA_RESOLUTIONS = ((1280, 'high'), (1920, 'veryhigh'), (3840, 'ultra'))
DEFAULT_CAMERA_WIDTH = 640
FOCUS_INTERVAL = 1

# Settings that are there already, after a reload of the page, stay.
SETTINGS_SCRIPT = """
try {{
    const key = 'persist:edumeetRoot';
    if (!localStorage.getItem(key)) localStorage.setItem(key, {settings});
}} catch (e) {{}}
"""


def cameraResolution(size):
    try:
        width = int((size or '').split('x')[0])
    except ValueError:
        return None
    if width <= DEFAULT_CAMERA_WIDTH:
        return None
    return next((name for limit, name in CAMERA_RESOLUTIONS if width <= limit), 'ultra')


def shareFrameRate(fps):
    try:
        rate = int(fps or '')
    except ValueError:
        return None
    return rate if 1 <= rate <= 60 else None


class EduMeet(Browsing):

    # The eduMEET settings that the gateway writes into the browser before the page loads. A camera
    # bigger than 640 pixels wide is otherwise scaled down to the default, and a shared screen is
    # captured at 5 fps. Chromium scales the captured monitor by the ratio of the asked width to the
    # width of the whole virtual screen, which has several monitors here: at the default of 1920 the
    # room's presentation is captured at 960x540.
    def pageSettings(self):
        settings = {'screenSharingResolution': 'ultra'}
        resolution = cameraResolution(os.getenv('VID_SIZE_WEBRTC'))
        if resolution:
            settings['resolution'] = resolution
        frameRate = shareFrameRate(os.getenv('VID_FPS_SHARE'))
        if frameRate:
            settings['screenSharingFrameRate'] = frameRate
        return settings

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.second = None
        self.onScreen = os.getenv("AUDIO_ONLY") != "true"
        self.secondWanted = os.getenv("DUAL_SCREEN_LAYOUT") == "true" and self.onScreen
        self.meetingWindow = None
        self.focusChecked = -FOCUS_INTERVAL

    def presetSettings(self):
        settings = self.pageSettings()
        if not settings:
            return
        stored = json.dumps({'settings': json.dumps(settings)})
        try:
            self.driver.execute_cdp_cmd('Page.addScriptToEvaluateOnNewDocument',
                                        {'source': SETTINGS_SCRIPT.format(settings=json.dumps(stored))})
        except Exception as e:
            print("Page settings not set: {}".format(e), flush=True)

    def loadPage(self):
        self.presetSettings()
        self.driver.get("https://{}/{}".format(
            self.room['config']['webrtc_domain'],
            self.room['roomName']
        ))

    # The second screen of the room system instead of the dual screen layout of the base class: the video of
    # one share or extra video in a window of its own (see secondScreen.py). Without it the call goes on.
    def manageLayout(self):
        if self.onScreen:
            self.keepFocus()
        if not self.secondWanted:
            return
        if self.second is None:
            try:
                self.startSecondScreen()
            except Exception as e:
                print("Second screen not available: {}".format(e), flush=True)
                self.secondWanted = False
                return
        self.second.mainWindow = self.meetingWindow
        self.second.step(self.screenShared)

    # The buttons of the phone arrive as keys in the focused window. When the room presents, the "is sharing
    # your screen" window of Chromium takes the focus, and after the presentation no window has it.
    def keepFocus(self):
        now = time.monotonic()
        if now - self.focusChecked < FOCUS_INTERVAL:
            return
        self.focusChecked = now
        if self.meetingWindow is None:
            windows = xdotool("search", "--onlyvisible", "--name", " - Chromium$").split()
            if len(windows) != 1:
                return
            self.meetingWindow = windows[0]
        if xdotool("getactivewindow") != self.meetingWindow:
            xdotool("windowactivate", self.meetingWindow)

    def startSecondScreen(self):
        width, height = (int(v) for v in os.getenv("VID_SIZE_SLIDE", "1280x720").split('x'))
        fps = slideFrameRate()
        # An area that reaches over the virtual screen would end baresip: X11 refuses to read it.
        size = (min(width, self.width), min(height, self.height))
        second = SecondScreen(self.driver, area=(2 * self.width, 0), size=size,
                              display=os.getenv("DISPLAY", ":99"), fps=fps, bitrate=slideBitrate(fps))
        self.driver.execute_script("window.meeting.secondScreenEnabled = true;")
        self.second = second

    def floorChanged(self, granted):
        if self.second:
            self.second.floorChanged(granted)

    def unset(self):
        try:
            self.driver.execute_script(
                "if ( window.meeting ) { window.meeting.leave(); }"
            )
        except Exception as e:
            traceback.print_exc(file=sys.stdout)
            print("Meeting logout error: {}".format(e), flush=True)
