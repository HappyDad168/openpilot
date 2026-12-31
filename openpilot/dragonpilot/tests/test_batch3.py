import http.client
import json
import os
import socket
import tempfile
import threading
import time
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import numpy as np

from opendbc.can import CANPacker
from opendbc.car.structs import CarParams, car
from openpilot.cereal import log, messaging
from openpilot.common.params import Params
from openpilot.common.test import OpenpilotTestCase
from openpilot.dragonpilot.acm import ACM, MAX_OVERSPEED, coast_accel
from openpilot.dragonpilot.apm import APM
from openpilot.dragonpilot.dashy.server import Server, StatePublisher, allowed_host, safe_path, HTTPError
from openpilot.dragonpilot.dashy.state import SERVICES, dashy_state
from openpilot.dragonpilot.ext_radar import CYCLE_START, HOLD_FRAMES, RadarInterface
from openpilot.dragonpilot.onroad_info import BLINKER_COLOR, BSM_COLOR, indicator_color, lead_info_text
from openpilot.dragonpilot.settings import OPTIONS, Context
from openpilot.selfdrive.controls.lib.longitudinal_planner import LongitudinalPlanner
from openpilot.selfdrive.controls.radard import RadarD

Personality = log.LongitudinalPersonality


def acm_sm(v_ego, lead=None, pitch=0., orientation=True):
  leadOne = SimpleNamespace(present=lead is not None, dRel=lead or 0.)
  return {'carState': SimpleNamespace(vEgo=v_ego), 'radarState': SimpleNamespace(leadOne=leadOne),
          'carControl': SimpleNamespace(orientationNED=[0., pitch, 0.] if orientation else [])}


class TestACM(OpenpilotTestCase):
  def test_coasts_only_above_set_speed(self):
    acm = ACM()
    assert acm.update(acm_sm(31.), -0.5, 30., True) == coast_accel(0.) == -0.3
    assert acm.update(acm_sm(28.), 0.4, 30., True) == 0.4
    assert acm.update(acm_sm(30. + MAX_OVERSPEED + .1), -0.5, 30., True) == -0.5

  def test_never_brakes_more_or_speeds_up(self):
    for pitch in np.linspace(-.3, .3, 13):
      for a_cruise in np.linspace(-1.2, 0., 7):
        ret = ACM().update(acm_sm(31., pitch=pitch), a_cruise, 30., True)
        assert a_cruise <= ret <= 0.

  def test_off(self):
    assert ACM().update(acm_sm(31.), -0.5, 30., False) == -0.5
    assert ACM().update(acm_sm(31., orientation=False), -0.5, 30., True) == -0.5
    assert ACM().update(acm_sm(1.), -0.5, 0., True) == -0.5

  def test_lead(self):
    acm = ACM()
    assert acm.update(acm_sm(31., lead=60.), -0.5, 30., True) == -0.5
    assert acm.update(acm_sm(31.), -0.5, 30., True) == -0.5  # just gone
    for _ in range(10):
      ret = acm.update(acm_sm(31.), -0.5, 30., True)
    assert ret == -0.3
    assert acm.update(acm_sm(31., lead=120.), -0.5, 30., True) == -0.3


class TestAPM(OpenpilotTestCase):
  def test_hysteresis(self):
    apm = APM()
    user = Personality.relaxed
    for kph, expected in ((100, user), (65, user), (59, Personality.aggressive), (65, Personality.aggressive), (71, user), (61, user),
                          (0, Personality.aggressive)):
      assert apm.update(kph / 3.6, user) == expected


def lead_msg(x, v, prob):
  t = np.arange(6) * 2.
  return {'prob': prob, 't': t.tolist(), 'x': (x + v * t).tolist(),
          'y': [0.] * 6, 'v': [v] * 6, 'a': [0.] * 6, 'xStd': [2.] * 6, 'yStd': [1.] * 6, 'vStd': [2.] * 6}


class PlannerSM(dict):
  logMonoTime = {'modelV2': 0}

  def all_checks(self):
    return True


class TestPlanner(OpenpilotTestCase):
  def _run(self, v_ego, v_cruise_kph, model_accel=0., lead=None, force_decel=False, steps=60, **kwargs):
    CP = CarParams(openpilotLongitudinalControl=True)
    planner = LongitudinalPlanner(CP, init_v=v_ego, **kwargs)
    sm = PlannerSM()
    for s in ('carState', 'selfdriveState', 'controlsState', 'modelV2', 'radarState', 'vehicleParameters', 'carControl'):
      sm[s] = getattr(messaging.new_message(s), s)
    sm['carState'].vEgo = v_ego
    sm['carState'].vCruise = v_cruise_kph
    sm['selfdriveState'].personality = 'relaxed'
    sm['controlsState'].longControlState = 'pid'
    sm['controlsState'].forceDecel = force_decel
    sm['carControl'].orientationNED = [0., 0., 0.]
    t = np.arange(33) * .3
    model = sm['modelV2']
    model.position.x, model.position.y, model.position.z = (v_ego * t).tolist(), [0.] * 33, [0.] * 33
    model.position.t = t.tolist()
    model.velocity.x, model.acceleration.x = [v_ego] * 33, [0.] * 33
    model.orientationRate.z = [0.] * 33
    model.leadsV3 = [lead_msg(lead or 200., v_ego - 5 if lead else v_ego, 1. if lead else 0.)] * 2
    model.action.desiredAcceleration = model_accel
    if lead is not None:
      sm['radarState'].leadOne = {'present': True, 'dRel': lead, 'vLead': v_ego - 5, 'vLeadK': v_ego - 5, 'vRel': -5., 'aLeadTau': 1.5, 'modelProb': 1.}
    for _ in range(steps):
      planner.update(sm)
    return planner

  def test_acm(self):
    self.assertAlmostEqual(self._run(30., 100).output_a_target, -0.5, places=3)
    self.assertAlmostEqual(self._run(30., 100, acm=True).output_a_target, -0.3, places=3)

  def test_acm_leaves_other_braking(self):
    for kwargs in ({'model_accel': -2.}, {'lead': 25.}, {'force_decel': True}, {'lead': 100., 'model_accel': -.8}):
      stock, acm = (self._run(30., 100, acm=on, **kwargs) for on in (False, True))
      self.assertAlmostEqual(stock.output_a_target, acm.output_a_target, places=3)
      assert stock.output_a_target < -.7

  def test_apm(self):
    # aggressive follows closer, so it brakes less behind the same car
    slow = [self._run(10., 100, lead=20., apm=on, model_accel=2.).output_a_target for on in (False, True)]
    fast = [self._run(25., 100, lead=40., apm=on, model_accel=2.).output_a_target for on in (False, True)]
    assert slow[1] > slow[0] and fast[1] == fast[0]

  def test_off_without_longitudinal_control(self):
    planner = LongitudinalPlanner(CarParams(openpilotLongitudinalControl=False), acm=True, apm=True)
    assert planner.acm is None and planner.apm is None


class TestExternalRadar(OpenpilotTestCase):
  def setUp(self):
    super().setUp()
    self.packer = CANPacker('u_radar')
    self.RI = RadarInterface(CarParams())
    self.t = 0

  def _frame(self, objects, bus=1):
    msgs = [self.packer.make_can_msg('Status', bus, {'NoOfObjects': len(objects)})]
    msgs += [self.packer.make_can_msg('ObjectData', bus, {'Class': 1, 'DistLat': 0.} | o) for o in objects]
    assert msgs[0][0] == CYCLE_START
    return msgs

  def _update(self, msgs=()):
    self.t += int(1e7)
    return self.RI.update([(self.t, list(msgs))])

  def _publish(self, objects, **kwargs):
    ret = self._update(self._frame(objects, **kwargs))
    while ret is None:
      ret = self._update()
    return {pt.trackId: pt for pt in ret.points}

  def test_objects(self):
    pts = self._publish([{'ID': 3, 'DistLong': 40., 'DistLat': 1., 'VRelLong': -2.5},
                         {'ID': 4, 'DistLong': 40., 'DistLat': 9., 'VRelLong': 0.},  # too far to the side
                         {'ID': 5, 'DistLong': 40., 'Class': 0}, {'ID': 6, 'DistLong': 40., 'DynProp': 2}])
    assert list(pts) == [3]
    self.assertAlmostEqual(pts[3].dRel, 38.48, delta=.11)
    self.assertAlmostEqual(pts[3].yRel, -1., delta=.11)
    self.assertAlmostEqual(pts[3].vRel, -2.5)

  def test_rate_and_silence(self):
    self._update(self._frame([{'ID': 1, 'DistLong': 30.}]))
    rets = [self._update() for _ in range(100)]
    published = [r for r in rets if r is not None]
    assert len(published) == 20
    assert published[0].points and not published[-1].points
    assert sum(bool(r.points) for r in published) <= HOLD_FRAMES // 5 + 1

  def test_other_bus(self):
    assert not self._publish([{'ID': 1, 'DistLong': 30.}], bus=0)

  def test_radard(self):
    ret = None
    while ret is None:
      ret = self._update(self._frame([{'ID': 7, 'DistLong': 31.52, 'VRelLong': -3.}]))
    msg = messaging.new_message('radarTracks', valid=True)
    msg.radarTracks = ret
    RD = RadarD()
    model = messaging.new_message('modelV2').modelV2
    model.leadsV3 = [lead_msg(31.5, 17., .9), lead_msg(31.5, 17., .1)]
    CS = messaging.new_message('carState').carState
    CS.vEgo = 20.

    class SM(dict):
      seen = {'modelV2': True}
      recv_frame = {'carState': 1}
      logMonoTime = {'modelV2': 0}

      def all_checks(self):
        return True
    for _ in range(3):
      RD.update(SM(modelV2=model, carState=CS), msg.radarTracks)  # ty: ignore[invalid-argument-type]
    assert RD.radar_state is not None
    lead = RD.radar_state.leadOne
    assert lead.radar and lead.radarTrackId == 7
    self.assertAlmostEqual(lead.dRel, 30., delta=.11)


class TestOnroadUI(OpenpilotTestCase):
  def test_lead_text(self):
    assert lead_info_text(20., -2., 10., True) == ["29 km/h | 20.0 m", "2.0 s"]
    assert lead_info_text(80., 0., 10., True) == ["36 km/h | 80.0 m"]
    assert lead_info_text(5., -1., 0., False) == ["0 mph | 16 ft"]

  def test_indicators(self):
    def colors(blinker, bsm):
      return [indicator_color(blinker, bsm, t) for t in (.1, .3, .6, .8)]
    assert colors(False, False) == [None] * 4
    assert colors(False, True) == [BSM_COLOR] * 4
    assert colors(True, False) == [BLINKER_COLOR, BLINKER_COLOR, None, None]
    assert colors(True, True) == [BSM_COLOR, None, BSM_COLOR, None]


class TestSoundd(OpenpilotTestCase):
  def test_alert_modes(self):
    from openpilot.selfdrive.ui.soundd import AudibleAlert, Soundd
    alerts = (AudibleAlert.engage, AudibleAlert.disengage, AudibleAlert.refuse, AudibleAlert.prompt, AudibleAlert.warningImmediateUser)
    for mode, expected in ((0, (1, 1, 1, 1, 1)), (1, (0, 0, 1, 1, 1)), (2, (0, 0, 0, 0, 0))):
      Params().put("dp_dev_audible_alert_mode", mode, block=True)
      s = Soundd.__new__(Soundd)
      self._fixture('mocker').patch.object(Soundd, 'load_sounds')
      Soundd.__init__(s)
      for alert, audible in zip(alerts, expected, strict=True):
        s.loaded_sounds = {alert: np.ones(4800, dtype=np.float32)}
        s.update_alert(alert)
        assert bool(np.any(s.get_sound_data(4800))) == bool(audible), (mode, alert)
        s.current_alert, s.current_sound_frame = AudibleAlert.none, 0


class TestDefaults(OpenpilotTestCase):
  def test_new_install(self):
    params = Params()
    for key, value in (("dp_vag_avoid_eps_lockout", True), ("dp_lat_road_edge_detection", True), ("dp_lon_acm", True), ("dp_lon_apm", True),
                       ("dp_ui_display_mode", 4), ("dp_ui_hide_hud_speed_kph", 30), ("dp_dev_disable_connect", True)):
      assert params.get_default_value(key) == value, key
      values = OPTIONS[key].values
      assert values is None or value in values, key
    # these change how the car steers and brakes, the driver has to turn them on
    assert params.get_default_value("dp_lat_alka") is False
    assert params.get_default_value("AlphaLongitudinalEnabled") is None

  def test_update_keeps_settings(self):
    from openpilot.system.manager import manager
    mocker = self._fixture("mocker")
    for name in ("save_bootlog", "register"):
      mocker.patch.object(manager, name, return_value="test")
    params = Params()
    params.put("dp_ui_display_mode", 0, block=True)
    params.put_bool("dp_dev_disable_connect", False, block=True)
    manager.manager_init()
    assert params.get("dp_ui_display_mode") == 0 and params.get("dp_dev_disable_connect") is False
    assert params.get("dp_ui_hide_hud_speed_kph") == 30 and params.get("dp_lon_acm") is True  # not stored before
    assert params.get("AlphaLongitudinalEnabled") is None


class TestProcesses(OpenpilotTestCase):
  def test_connect_and_dashy(self):
    from openpilot.system.manager.process_config import managed_processes
    params, CP = Params(), car.CarParams.new_message()

    def runs(name):
      return managed_processes[name].should_run(False, params, CP)
    assert runs("manage_athenad") and runs("uploader") and not runs("dashy")
    params.put_bool("dp_dev_disable_connect", True, block=True)
    params.put_bool("dp_dev_dashy", True, block=True)
    assert not runs("manage_athenad") and not runs("uploader") and runs("dashy")

  def test_delayed_recording(self):
    from openpilot.system.manager import manager
    calls = []
    self._fixture("mocker").patch.object(manager, "ensure_running",
                                          lambda procs, started, not_run, **kwargs: calls.append((time.monotonic(), started, not_run)))
    params = Params()
    params.put("dp_dev_delay_loggerd", 1, block=True)
    pm = messaging.PubMaster(['deviceState'])
    thread = threading.Thread(target=manager.manager_thread, daemon=True)
    thread.start()
    start = time.monotonic()
    while time.monotonic() - start < 2.5:
      msg = messaging.new_message('deviceState', valid=True)
      msg.deviceState.started = time.monotonic() - start > .5
      pm.send('deviceState', msg)
      time.sleep(.05)
    params.put_bool("DoShutdown", True, block=True)
    pm.send('deviceState', messaging.new_message('deviceState'))
    thread.join(5)
    onroad = [(t, not_run) for t, started, not_run in calls if started]
    delayed = [t for t, not_run in onroad if {"loggerd", "encoderd"} <= set(not_run)]
    assert not any("loggerd" in not_run for _, started, not_run in calls if not started)
    self.assertAlmostEqual(delayed[-1] - onroad[0][0], 1., delta=.2)
    assert "loggerd" not in onroad[-1][1] and len(delayed) < len(onroad)


class TestDashy(OpenpilotTestCase):
  def setUp(self):
    super().setUp()
    self.params = Params()
    self.params.put_bool("IsOffroad", True, block=True)
    CP = car.CarParams.new_message(brand="volkswagen", alphaLongitudinalAvailable=True)
    CP.safetyConfigs = [{"safetyModel": "volkswagen"}]
    self.params.put("CarParamsPersistent", CP.to_bytes(), block=True)

    tmp = tempfile.TemporaryDirectory()
    self.addCleanup(tmp.cleanup)
    self.root = Path(tmp.name) / "realdata"
    (self.root / "route--0").mkdir(parents=True)
    (self.root / "route--0" / "qcamera.ts").write_bytes(bytes(range(256)) * 10)
    (Path(tmp.name) / "secret").write_text("secret")
    os.symlink(Path(tmp.name) / "secret", self.root / "link")

    self.publisher = StatePublisher()
    self.server = Server(("127.0.0.1", 0), self.publisher, self.root)
    self.port = self.server.server_address[1]
    threading.Thread(target=self.server.serve_forever, daemon=True).start()
    self.addCleanup(self.server.server_close)
    self.addCleanup(self.server.shutdown)

  def _request(self, method, path, body=None, headers=None):
    conn = http.client.HTTPConnection("127.0.0.1", self.port, timeout=5)
    headers = headers or {}
    if body is not None:
      body = json.dumps(body)
      headers = {"Content-Type": "application/json"} | headers
    conn.request(method, path, body, headers)
    r = conn.getresponse()
    data = r.read()
    conn.close()
    return r, json.loads(data) if r.headers["Content-Type"] == "application/json" else data

  def _set(self, key, value, **kwargs):
    return self._request("POST", f"/api/settings/params/{key}", {"value": value}, **kwargs)[0].status

  def test_pages(self):
    for path in ("/", "/js/app.js", "/css/styles.css", "/lib/hls.min.js", "/icons/dashy.png"):
      r, data = self._request("GET", path)
      assert r.status == 200 and len(data) > 100, path
    assert self._request("GET", "/api/init")[1] == {"dp_dev_dashy": False, "isOffroad": True}

  def test_settings(self):
    sections = self._request("GET", "/api/settings")[1]["settings"]
    items = {i["key"]: i for s in sections for i in s["settings"]}
    assert "dp_lat_alka" in items and "dp_lat_lca_auto_sec" not in items and "dp_lon_acm" not in items
    assert items["dp_lat_offset_cm"]["options"][items["dp_lat_offset_cm"]["current_value"]] == "Center"
    self.params.put_bool("AlphaLongitudinalEnabled", True, block=True)
    sections = self._request("GET", "/api/settings")[1]["settings"]
    assert "dp_lon_acm" in {i["key"] for s in sections for i in s["settings"]}

  def test_set(self):
    assert self._set("dp_lat_alka", True) == 200
    assert self._set("dp_lat_offset_cm", "0") == 200
    assert self._set("dp_ui_lead", 3) == 200
    time.sleep(.2)
    assert self.params.get_bool("dp_lat_alka")
    assert self.params.get("dp_lat_offset_cm") == -15
    assert self.params.get("dp_ui_lead") == 3

  def test_every_value_can_be_set(self):
    ctx = Context()
    for option in OPTIONS.values():
      for value in option.values or ():
        assert option.text(value, ctx)
        self.params.put(option.key, value, block=True)
        self.assertAlmostEqual(self.params.get(option.key), value)

  def test_rejects(self):
    for key, value in (("SshEnabled", True), ("GithubSshKeys", "x"), ("AlphaLongitudinalEnabled", True), ("dp_dev_tethering", True),
                       ("dp_lat_lca_auto_sec", 1)):
      assert self._set(key, value) == 403, key
    for key, value in (("dp_ui_lead", 4), ("dp_ui_lead", -1), ("dp_ui_lead", None), ("dp_lat_alka", "yes"), ("DoReboot", False)):
      assert self._set(key, value) == 400, key
    assert self._set("dp_ui_lead", 1, headers={"Content-Type": "text/plain"}) == 415
    assert self._set("dp_ui_lead", 1, headers={"Origin": "http://evil.example"}) == 403
    assert self._set("dp_ui_lead", 1, headers={"Host": "evil.example"}) == 403
    assert self._request("GET", "/api/settings/params/GithubSshKeys")[0].status == 403

  def test_onroad(self):
    self.params.put_bool("IsOffroad", False, block=True)
    assert self._set("dp_lat_alka", True) == 409
    assert self._set("DoReboot", True) == 409
    assert self._set("dp_ui_rainbow", True) == 200

  def test_files(self):
    r, listing = self._request("GET", "/api/files?path=/")
    assert [f["name"] for f in listing["files"]] == ["route--0"] and listing["path"] == ""
    data = bytes(range(256)) * 10
    assert self._request("GET", "/media/route--0/qcamera.ts")[1] == data
    r, part = self._request("GET", "/download/route--0/qcamera.ts", headers={"Range": "bytes=10-19"})
    assert r.status == 206 and part == data[10:20] and r.headers["Content-Range"] == "bytes 10-19/2560"
    assert self._request("GET", "/media/route--0/qcamera.ts", headers={"Range": "bytes=-5"})[1] == data[-5:]
    assert self._request("GET", "/media/route--0/qcamera.ts", headers={"Range": "bytes=9999-"})[0].status == 416
    assert self._request("HEAD", "/media/route--0/qcamera.ts")[0].headers["Content-Length"] == "2560"
    assert b"route--0%2Fqcamera.ts" in self._request("GET", "/api/play?file=route--0/qcamera.ts")[1]
    assert b"/media/route--0/qcamera.ts" in self._request("GET", "/api/manifest.m3u8?file=route--0/qcamera.ts")[1]

  def test_no_escape(self):
    for path in ("/media/../secret", "/media/%2e%2e/secret", "/media/link", "/media//etc/passwd", "/../server.py", "/%2e%2e/server.py",
                 "/api/files?path=../", "/api/play?file=../secret", "/media/route--0", "/media/%00"):
      assert self._request("GET", path)[0].status == 404, path
    with self.assertRaises(HTTPError):
      safe_path(self.root, "../realdata2")

  def test_hosts(self):
    for host in ("192.168.43.1:5088", "[fe80::1]:5088", "localhost", "comma.local:5088"):
      assert allowed_host(host), host
    for host in ("", "evil.example", "1.2.3.4.evil.example", "[", "192.168.1.5.nip.io:5088"):
      assert not allowed_host(host), host

  def _websocket(self):
    s = socket.create_connection(("127.0.0.1", self.port), timeout=5)
    s.sendall(f"GET /api/ws HTTP/1.1\r\nHost: 127.0.0.1:{self.port}\r\nUpgrade: websocket\r\nConnection: Upgrade\r\n".encode() +
              b"Sec-WebSocket-Key: dGhlIHNhbXBsZSBub25jZQ==\r\nSec-WebSocket-Version: 13\r\n\r\n")
    head = b""
    while not head.endswith(b"\r\n\r\n"):
      head += s.recv(1)
    return s, head

  def test_websocket(self):
    s, head = self._websocket()
    assert b"101" in head and b"s3pPLMBiTxaQ9kYGzzhZRbK+xOo=" in head
    time.sleep(.1)
    assert self.publisher.streams == 1
    f = s.makefile("rb")
    for payload in (b"x" * 5, b"y" * 1000, b"z" * 70000):
      self.publisher.publish(payload)
      n = f.read(2)[1]
      n = int.from_bytes(f.read({126: 2, 127: 8}[n]), "big") if n > 125 else n
      assert f.read(n) == payload
    s.sendall(bytes([0x88, 0x80, 0, 0, 0, 0]))  # close
    assert f.read(2)[0] == 0x88
    s.close()
    time.sleep(.2)
    assert self.publisher.streams == 0

  def test_state(self):
    pm = messaging.PubMaster(SERVICES)
    sm = messaging.SubMaster(SERVICES)
    assert dashy_state(sm, True) is None
    msgs = {s: messaging.new_message(s, valid=True) for s in SERVICES}
    msgs['carState'].carState.vEgo = 20.
    msgs['carState'].carState.vCruise = 80.
    msgs['deviceState'].deviceState.maxTempC = 60.
    msgs['radarState'].radarState.leadOne = {'present': True, 'dRel': 30., 'vRel': -5., 'radarTrackId': 1}
    msgs['radarTracks'].radarTracks.points = [{'trackId': 1, 'dRel': 30., 'vRel': -5.}, {'trackId': 2, 'dRel': 50., 'vRel': 3.}]
    msgs['selfdriveStateExt'].selfdriveStateExt.alkaActive = True
    data = {s: msg.to_bytes() for s, msg in msgs.items()}
    for _ in range(3):
      for s, msg in data.items():
        pm.send(s, msg)
      sm.update(100)
    state = json.loads(json.dumps(dashy_state(sm, True)))
    assert state['carState']['speedDisplay'] == "72" and state['carState']['setSpeed'] == 80
    assert state['radarState']['leadOne']['distValue'] == "30.0" and state['radarState']['leadOne']['speedValue'] == "54.0"
    assert [p['d'] for p in state['liveTracks']['points']] == [50.]
    assert state['controlsStateExt']['alkaActive'] and state['deviceState']['thermalStatus'] == 'green'


class TestTethering(OpenpilotTestCase):
  def test_restore(self):
    """The hotspot is asked for once, when networkd is there, and not again after the user turned it off"""
    os.environ.setdefault("SCALE", "1")  # no display
    from openpilot.system.ui.widgets import network
    net: Any = network.AdvancedNetworkSettings.__new__(network.AdvancedNetworkSettings)
    requests: list[bool] = []
    net._wifi_manager = SimpleNamespace(is_tethering_active=lambda: False, set_tethering_active=requests.append, ipv4_address="",
                                        process_callbacks=lambda: None, set_ipv4_forward=lambda enabled: None)
    action = SimpleNamespace(set_enabled=lambda on: None, set_state=lambda on: None, get_state=lambda: True, selected_button=0)
    net._tethering_action = net._tethering_password_action = net._wifi_metered_action = action
    net._params = Params()
    net._dp_restore_tethering = True
    net._on_network_updated([])
    net._on_network_updated([])
    assert requests == [True]
    net._toggle_tethering()
    time.sleep(.2)
    assert Params().get_bool("dp_dev_tethering")
