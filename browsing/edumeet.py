#!/usr/bin/env python
import json
import os
import sys
import traceback
from browsing import Browsing

# The camera widths of eduMEET above its default, 'medium' (640 pixels).
CAMERA_RESOLUTIONS = ((1280, 'high'), (1920, 'veryhigh'), (3840, 'ultra'))
DEFAULT_CAMERA_WIDTH = 640

# Settings that are there already, after a reload of the page, stay.
CAMERA_SCRIPT = """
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


class EduMeet(Browsing):

    # eduMEET asks the browser for its camera at the resolution of its settings, so without this
    # it scales a bigger camera down to the default.
    def useCameraSize(self):
        resolution = cameraResolution(os.getenv('VID_SIZE_WEBRTC'))
        if not resolution:
            return
        settings = json.dumps({'settings': json.dumps({'resolution': resolution})})
        try:
            self.driver.execute_cdp_cmd('Page.addScriptToEvaluateOnNewDocument',
                                        {'source': CAMERA_SCRIPT.format(settings=json.dumps(settings))})
        except Exception as e:
            print("Camera resolution not set: {}".format(e), flush=True)

    def loadPage(self):
        self.useCameraSize()
        self.driver.get("https://{}/{}".format(
            self.room['config']['webrtc_domain'],
            self.room['roomName']
        ))

    def unset(self):
        try:
            self.driver.execute_script(
                "if ( window.meeting ) { window.meeting.leave(); }"
            )
        except Exception as e:
            traceback.print_exc(file=sys.stdout)
            print("Meeting logout error: {}".format(e), flush=True)
