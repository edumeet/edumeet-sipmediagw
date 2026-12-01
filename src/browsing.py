#!/usr/bin/env python

import sys
import os
import traceback
import base64
import json
import time
import threading
import subprocess
from selenium import webdriver
from selenium.common.exceptions import NoSuchWindowException, WebDriverException
import rtcstatsTrace

MAX_RELOADS = 20
# The second video of the room system (VID_SIZE_SLIDE) is sent at VID_FPS_SLIDE.
DEFAULT_SLIDE_FPS = 5
# A refused meeting (not open yet, or over) stays on screen this long, then the call ends.
REFUSED_HOLD_SECONDS = 30
JOIN_STATE = ("if (!window.meeting) return 'reloaded';"
              "if (window.meeting.joined) return 'joined';"
              "if (window.meeting.refusal) return 'refused:' + window.meeting.refusal;"
              "return window.meeting.awaitingInput || null;")


def slideFrameRate():
    try:
        rate = int(os.getenv("VID_FPS_SLIDE") or DEFAULT_SLIDE_FPS)
    except ValueError:
        return DEFAULT_SLIDE_FPS
    return rate if 1 <= rate <= 30 else DEFAULT_SLIDE_FPS


def slideBitrate(fps):
    return 1000000 if fps <= DEFAULT_SLIDE_FPS else 2000000


class Browsing:
    def __init__(self, width, height, config,
                 modName=None, room=None, name=None,
                 service=None, chromeOptions=None,
                 inputs=None, readPairingCode=None):
        self.url = ''
        self.room = room if room else {}
        self.name = name if name else ''
        self.width = width
        self.height = height
        self.config = config
        self.modName =  modName
        self.initScript = ''
        self.screenShared = False
        self.streamedSlide = False
        self.joined = False
        self.slidesShown = lambda: False
        self.userInputs = inputs
        self.readPairingCode = readPairingCode
        self.service = service
        self.chromeOptions = chromeOptions
        if os.environ.get('AUDIO_ONLY') == "true":
            self.chromeOptions.add_argument('--headless=new')
            self.chromeOptions.add_argument('--use-fake-ui-for-media-stream')
        self.driver = None
        self.rtcstatsOn = False
        # Each value goes to the connector as a JavaScript string. A JSON string
        # is one, and it keeps quotes in names ("Salle d'honneur"). str() keeps
        # the strings the connectors expect: 'None', 'True', 'False'.
        connectorArgs = [self.room['config']['webrtc_domain'],
                         self.room['roomName'],
                         self.room['displayName'],
                         self.room['config']['lang'],
                         json.dumps(self.room['config']['ivr_prompts'], ensure_ascii=False),
                         self.room['roomToken'],
                         os.environ.get('AUDIO_ONLY'),
                         True if os.getenv("DUAL_SCREEN_LAYOUT") == "true"
                             and os.getenv("DUAL_SCREEN_BY_DEFAULT") == "true" else False,
                         self.room.get('language') or '']
        self.initScript = "window.meeting = new window.Browsing({})".format(
            ", ".join(json.dumps(str(value)) for value in connectorArgs))

    def loadJS(self, jsScript):
        cssPath = os.path.join(os.path.dirname(__file__),
                               "../browsing/assets/IVR/style.css")
        self.driver.execute_script(f"window.cssPath = 'file://{cssPath}';")
        with open(jsScript, "r", encoding="utf-8") as f:
            jsScript = f.read()
        self.driver.execute_script(jsScript)

    def loadImages(self, path, lang):
        with open(os.path.join(path, "icon.png"), "rb") as f:
            self.iconB64 = "data:image/png;base64," + base64.b64encode(f.read()).decode("utf-8")

        # The keypad picture exists in a few languages: English when the configured one has none.
        dtmf = os.path.join(path, f"dtmf_{lang}.png")
        if not lang or not os.path.isfile(dtmf):
            dtmf = os.path.join(path, "dtmf_en.png")
        with open(dtmf, "rb") as f:
            self.dtmfB64 = "data:image/png;base64," + base64.b64encode(f.read()).decode("utf-8")

        icons_path = os.path.join(path, "IVR/images/menu-icons")
        icons = {}

        for filename in os.listdir(icons_path):
            if not filename.lower().endswith(".png"):
                continue

            key = os.path.splitext(filename)[0]
            file_path = os.path.join(icons_path, filename)

            with open(file_path, "rb") as f:
                icons[key] = (
                    "data:image/png;base64,"
                    + base64.b64encode(f.read()).decode("utf-8")
                )

        self.menuIcons = icons


    def loadPage(self):
        pass

    def join(self):
        self.loadJS(os.path.join(os.path.dirname(os.path.normpath(__file__)),
                                 '../browsing/assets/uihelper.js'))
        self.loadJS(os.path.join(os.path.dirname(os.path.normpath(__file__)),
                                 '../browsing/assets/slidestreamer.js'))
        self.loadJS(os.path.join(os.path.dirname(os.path.normpath(__file__)),
                                 '../browsing/assets/{}.js'.format(self.modName)))
        self.driver.execute_script(self.initScript)
        self.driver.execute_script("window.meeting.join();")

    def monitorSingleParticipant(self, thresholdSeconds=300, checkInterval=60):
        singleStartTime = None
        def checkLoop():
            nonlocal singleStartTime
            while self.driver.execute_script("return('getParticipantNum' in window.meeting)"):
                try:
                    participantNum = self.driver.execute_script("return window.meeting.getParticipantNum()")
                except Exception as e:
                    print(f"Error getting participant number: {e}", flush=True)
                    participantNum = None

                if participantNum  and participantNum <= 1:
                    if singleStartTime is None:
                        singleStartTime = time.time()
                    elif time.time() - singleStartTime >= thresholdSeconds:
                        print(f"Single participant detected for {thresholdSeconds} seconds.", flush=True)
                        subprocess.run(['echo "/quit" | netcat -q 1 127.0.0.1 5555'], shell=True)
                        break
                else:
                    singleStartTime = None

                time.sleep(checkInterval)

        thread = threading.Thread(target=checkLoop, daemon=True)
        thread.start()
        return thread

    def monitorLeftMeeting(self, checkInterval=60):
        # This runs once the meeting has been joined. A page without
        # window.meeting from then on is a page that navigated away, for
        # example a platform that reloads its page when the meeting ends: it
        # can no longer be driven, so the call ends. A script error is not
        # taken as a departure.
        def checkLoop():
            while True:
                try:
                    left = self.driver.execute_script(
                        "if (!window.meeting) return 'gone';"
                        "return ('hasLeft' in window.meeting) ? window.meeting.hasLeft() : null")
                except Exception:
                    return
                if left is None:
                    return
                if left:
                    if left == 'gone':
                        print("The meeting page has gone, hanging up.", flush=True)
                    else:
                        print("Gateway is no longer in the conference, hanging up.", flush=True)
                    subprocess.run(['echo "/hangup" | netcat -q 1 127.0.0.1 5555'], shell=True)
                    return
                time.sleep(checkInterval)
        thread = threading.Thread(target=checkLoop, daemon=True)
        thread.start()
        return thread
    def browse(self):
        pass

    # The content channel of the room system (BFCP): granted, or refused, taken back and released.
    def floorChanged(self, granted):
        pass

    def dualScreenLayout(self):
        pass

    def manageLayout(self):
        if os.getenv("DUAL_SCREEN_LAYOUT") == "true":
            #if self.dualScreenOn ==True and self.slideSelector == None:
            slideRes = os.getenv("VID_SIZE_SLIDE", "1280x720")
            js = """
            if (window.meeting.dualScreenOn && !window.meeting.slideStreamer) {
                console.log('[INFO] Setting up dual screen layout...');
                try {
                    meeting.slideStreamer = new SlideStreamer({
                        selector: meeting.slideSelector,
                        fps: arguments[1]
                    });
                    meeting.slideStreamer.start(arguments[0]);
                } catch (error) {
                    console.error('[✗] Dual screen layout setup failed:', error);
                }
            }
            if (!window.meeting.dualScreenOn && window.meeting.slideStreamer) {
                console.log('[INFO] Tearing down dual screen layout...');
                try {
                    meeting.slideStreamer.stop();
                    meeting.slideStreamer = null;
                } catch (error) {
                    console.error('[✗] Dual screen layout teardown failed:', error);
                }
            }
            """
            self.driver.execute_script(js, slideRes, slideFrameRate())
            self.dualScreenLayout()
        else: # single screen layout by default (nothing to do)
            return

    def checkStreamedSlide(self):
        if not self.driver:
            return
        try:
            streamedSlide = self.driver.execute_script("if(meeting.slideStreamer){" \
                                                                "return meeting.slideStreamer.currentVideo !== null;" \
                                                            "}" \
                                                            "else{" \
                                                                "return false;" \
                                                            "}")
        except NoSuchWindowException:
            print("Chromium window closed", flush=True)
            self.driver = None
            return
        except WebDriverException as e:
            print(f"Error checking streamed slide status: {e}", flush=True)
            return

        if streamedSlide == True and self.streamedSlide == False and self.screenShared == False:
            slideRes = os.getenv("VID_SIZE_SLIDE", "1280x720")
            fps = slideFrameRate()
            slideSrcCommand  = 'echo "/slidesrc avformat,http://0.0.0.0:8080,{},{},{}" | netcat -q 1 127.0.0.1 5555'.format(
                slideRes, fps, slideBitrate(fps))
            subprocess.run([slideSrcCommand], shell=True)
            subprocess.run(['echo "/floorreq" | netcat -q 1 127.0.0.1 5555'], shell=True)
            self.streamedSlide = True
        elif (streamedSlide == False or self.screenShared == True) and self.streamedSlide == True:
            subprocess.run(['echo "/floorrel" | netcat -q 1 127.0.0.1 5555'], shell=True)
            subprocess.run(['echo "/slidesrc fakevideo,nil,2x2,1,1000" | netcat -q 1 127.0.0.1 5555'], shell=True)
            self.streamedSlide = False

    def interact(self):
        try:
            inKey = self.userInputs.get(True, 0.02)
            if inKey == 's':
                self.screenShared = True
            if inKey == 'q':
                self.screenShared = False
        except Exception as e:
            return
        try:
            self.driver.execute_script("""
                const key = arguments[0];
                try {
                    if (window.menu) {
                        window.menu.interact(key);
                    } else if (window.meeting && typeof window.meeting.interact === 'function') {
                        // Before the menu appears
                        window.meeting.interact(key);
                    }
                } catch (e) {
                    console.warn('[WARN] interact error, key:', key, e);
                }
            """, inKey)
        except Exception as e:
            print(f"interact error: {e}", flush=True)

    def unset(self):
        pass

    # A page that reloads before the join is driven again: eduMEET reloads when a meetings-only
    # room refuses the join without its meeting token. While the page waits for something that
    # only the control page can give, the room screen shows the pairing code, and the call ends
    # when nothing comes before IVR_TIMEOUT (5 minutes when unset).
    def waitJoined(self):
        timeout = int(os.getenv('IVR_TIMEOUT') or 300)
        reloads = 0
        awaitingSince = None
        lastShown = None
        while True:
            try:
                state = self.driver.execute_script(JOIN_STATE)
            except WebDriverException:
                state = None
            if state == 'joined':
                return True
            if isinstance(state, str) and state.startswith('refused:'):
                print(f"The meeting page refused the meeting ({state[8:]}), hanging up in {REFUSED_HOLD_SECONDS} s.", flush=True)
                time.sleep(REFUSED_HOLD_SECONDS)
                self.hangUp()
                return False
            if state == 'reloaded':
                if reloads >= MAX_RELOADS:
                    print("The meeting page keeps reloading, hanging up.", flush=True)
                    self.hangUp()
                    return False
                try:
                    self.join()
                    reloads += 1
                except WebDriverException:
                    time.sleep(0.5)
                continue
            if state:
                now = time.time()
                if awaitingSince is None:
                    awaitingSince = now
                    print(f"The meeting page waits for: {state}", flush=True)
                if now - awaitingSince > timeout:
                    print(f"Nothing given for {state} before the timeout, hanging up.", flush=True)
                    self.hangUp()
                    return False
                if lastShown is None or now - lastShown >= 1:
                    lastShown = now
                    self.showPairingCode()
            else:
                awaitingSince = None
            self.interact()

    def showPairingCode(self):
        if not self.readPairingCode:
            return
        try:
            if not self.driver.execute_script("return typeof window.updateQrCode === 'function'"):
                self.loadJS(os.path.join(os.path.dirname(os.path.normpath(__file__)),
                                         '../browsing/assets/IVR/menu.js'))
            self.readPairingCode(self.driver)
        except WebDriverException:
            pass

    def hangUp(self):
        subprocess.run(['echo "/hangup" | netcat -q 1 127.0.0.1 5555'], shell=True, check=False)

    def run(self):
        try:
            # Before Chrome starts: the trace must wrap WebRTC before the meeting scripts run.
            self.rtcstatsOn = rtcstatsTrace.prepare(self.chromeOptions,
                                                    os.getenv('GW_NAME', ''),
                                                    self.room.get('roomName', ''),
                                                    self.modName)
            self.driver = webdriver.Remote(
                command_executor="http://127.0.0.1:9515",
                options=self.chromeOptions
            )
            self.loadPage()
            self.join()
            if not self.waitJoined():
                return
            self.joined = True
            if self.slidesShown():
                self.userInputs.put('s')
            self.monitorLeftMeeting()
            if os.getenv("ENDING_TIMEOUT"):
                self.monitorSingleParticipant(int(os.getenv("ENDING_TIMEOUT")), checkInterval=60)

            self.loadImages(os.path.join(os.path.dirname(os.path.normpath(__file__)),'../browsing/assets/'),
                            self.config['lang'])

            menuScript = "menu=new Menu({}, {}); \
                          menu.img['icon'] = '{}'; \
                          menu.img['dtmf'] = '{}'; \
                          menu.img['icons'] = {}; \
                          menu.show();".format(
                            json.dumps(self.room['config']['menus'][self.modName]),
                            json.dumps(self.room['config']['lang']),
                            self.iconB64, self.dtmfB64, json.dumps(self.menuIcons))
            self.loadJS(os.path.join(os.path.dirname(os.path.normpath(__file__)),'../browsing/assets/IVR/menu.js'))
            self.driver.execute_script(menuScript)
            self.readPairingCode(self.driver)

            while self.room:
                self.checkStreamedSlide()
                self.manageLayout()
                self.interact()
                self.readPairingCode(self.driver)
        except Exception as e:
            print("Error while browsing: {}".format(e), flush=True)

    def stop(self):
        try:
            self.room={}
            self.name=''
            if self.driver:
                try:
                    if self.driver.execute_script("return window.meeting"):
                        self.unset()
                except:
                    pass
                if self.rtcstatsOn:
                    rtcstatsTrace.close(self.driver)
                    self.rtcstatsOn = False
                self.driver.close()
                self.driver.quit()
                self.driver = []
                print("Browsing stopped", flush=True)
        except Exception as e:
            traceback.print_exc(file=sys.stdout)
