"""ALKA pause on brake, steering pause with the turn signal, lead car moved alert, standstill timer"""
import random

from openpilot.cereal import log, messaging
from openpilot.common.params import Params
from openpilot.common.realtime import DT_CTRL
from openpilot.common.test import OpenpilotTestCase
from openpilot.dragonpilot.alka import BRAKE_RESUME_DELAY, AlkaState
from openpilot.dragonpilot.blinker_pause import RESUME_DELAY, BlinkerPause
from openpilot.dragonpilot.lead_departure import LeadDeparture
from openpilot.dragonpilot.onroad_ui import total_memory_gb, usage_lines
from openpilot.dragonpilot.settings import OPTIONS
from openpilot.dragonpilot.tests.test_alka import step
from openpilot.dragonpilot.tests.test_alka_integration import TSK_ENABLED, TSK_MAIN
from openpilot.dragonpilot.tests.test_alka_integration import TestAlkaIntegration as AlkaLoop
from openpilot.selfdrive.selfdrived.events import EventName

KPH = 1 / 3.6


class TestDefaults(OpenpilotTestCase):
  def test_off_by_default(self):
    params = Params()
    for key, value in (("dp_lat_alka_brake_pause", False), ("dp_ui_lead_depart_alert", False),
                       ("dp_ui_standstill_timer", False), ("dp_dev_delay_loggerd", 0)):
      assert params.get(key, return_default=True) == value, key

  def test_new_install(self):
    params = Params()
    for key, value in (("dp_vag_avoid_eps_lockout", True), ("dp_lat_road_edge_detection", True), ("dp_lon_acm", True), ("dp_lon_apm", True),
                       ("dp_ui_display_mode", 4), ("dp_ui_hide_hud_speed_kph", 90), ("dp_dev_disable_connect", True),
                       ("dp_lon_curve_lat_accel", 1.1), ("dp_ui_green_light_alert", True), ("dp_lat_alka", True),
                       ("dp_lat_blinker_pause_kph", 40), ("dp_lat_lca_speed", 20), ("dp_lat_lca_auto_sec", .5), ("dp_ui_vehicle_info", 2),
                       ("dp_ui_system_usage", True), ("dp_ui_rainbow", True), ("dp_dev_auto_shutdown_in", 15)):
      assert params.get_default_value(key) == value, key
      values = OPTIONS[key].values
      assert values is None or value in values, key
    # this takes over braking, the driver has to turn it on
    assert params.get_default_value("AlphaLongitudinalEnabled") is None

  def test_update_keeps_settings(self):
    from openpilot.system.manager import manager
    mocker = self._fixture("mocker")
    for name in ("save_bootlog", "register"):
      mocker.patch.object(manager, name, return_value="test")
    params = Params()
    params.put("dp_ui_display_mode", 0, block=True)
    params.put_bool("dp_dev_disable_connect", False, block=True)
    params.put_bool("dp_lat_alka", False, block=True)
    manager.manager_init()
    assert params.get("dp_ui_display_mode") == 0 and params.get("dp_dev_disable_connect") is False
    assert params.get("dp_lat_alka") is False
    assert params.get("dp_ui_hide_hud_speed_kph") == 90 and params.get("dp_lon_acm") is True  # not stored before
    assert params.get("AlphaLongitudinalEnabled") is None


class TestSystemUsage(OpenpilotTestCase):
  def test_lines(self):
    assert usage_lines(50, [10, 20, 60, 90], 4.) == ["RAM 50% (2.0/4.0 GB)", "CPU 45% (max 90%)"]
    assert usage_lines(50, [], 0.) == ["RAM 50%"]  # nothing known yet
    assert total_memory_gb() > 0


class TestAlkaBrakePause(OpenpilotTestCase):
  def test_pause_and_resume(self):
    alka = AlkaState(True, pause_on_brake=True)
    step(alka, 1.)
    assert alka.active
    step(alka, braking=True)
    assert alka.enabled and not alka.active  # at once
    step(alka, 5., braking=True)
    assert alka.enabled and not alka.active
    step(alka, BRAKE_RESUME_DELAY - .05)
    assert not alka.active
    step(alka, .1)
    assert alka.active

  def test_option_off(self):
    alka = AlkaState(True)
    step(alka, 1.)
    step(alka, 2., braking=True)
    assert alka.active


class TestBlinkerPause(OpenpilotTestCase):
  def run_for(self, bp, seconds, left=False, right=False, kph=20., changing=False):
    for _ in range(round(seconds / DT_CTRL)):
      paused = bp.update(left, right, kph * KPH, changing)
    return paused

  def test_off(self):
    assert not self.run_for(BlinkerPause(0), 2., left=True, kph=5.)

  def test_pause(self):
    for side in ({"left": True}, {"right": True}):
      bp = BlinkerPause(30)
      assert not self.run_for(bp, 1.)
      assert not self.run_for(bp, 1., kph=31., **side)
      assert self.run_for(bp, .01, kph=29., **side)
      assert self.run_for(bp, 5., kph=60., **side)  # speeding up in the turn doesn't bring it back
      assert self.run_for(bp, RESUME_DELAY - .05)
      assert not self.run_for(bp, .1)

  def test_hazard_lights(self):
    assert not self.run_for(BlinkerPause(30), 5., left=True, right=True)

  def test_flickering_signal(self):
    bp = BlinkerPause(30)
    for _ in range(10):
      assert self.run_for(bp, .35, left=True)
      assert self.run_for(bp, .35)

  def test_lane_change_is_finished(self):
    bp = BlinkerPause(50)
    assert not self.run_for(bp, 3., left=True, kph=45., changing=True)
    assert self.run_for(bp, .01, left=True, kph=45.)


class TestLeadDeparture(OpenpilotTestCase):
  def setUp(self):
    super().setUp()
    self.rng = random.Random(0)

  def run_for(self, ld, seconds, gap=5., v=0., waiting=True, lead=True, noise=0.):
    alerts = 0
    for i in range(round(seconds / DT_CTRL)):
      if i % 5 == 0:
        g, vn = gap + v * i * DT_CTRL + self.rng.gauss(0, noise), v + self.rng.gauss(0, noise / 2)
      alerts += ld.update(waiting, lead, g, vn)
    return alerts

  def test_alert_once(self):
    ld = LeadDeparture()
    assert self.run_for(ld, 5.) == 0
    assert self.run_for(ld, 5., v=2.) == 1
    assert self.run_for(ld, 5., gap=15., v=2.) == 0
    self.run_for(ld, 1., waiting=False)
    assert self.run_for(ld, 5.) == 0
    assert self.run_for(ld, 5., v=2.) == 1

  def test_no_alert(self):
    for kwargs in ({"waiting": False}, {"lead": False}):
      ld = LeadDeparture()
      assert self.run_for(ld, 5., **kwargs) + self.run_for(ld, 5., v=2., **kwargs) == 0
    # too far away, only just stopped, creeping up a little, and a car that is seen further away without moving
    ld = LeadDeparture()
    assert self.run_for(ld, 5., gap=30.) + self.run_for(ld, 5., gap=30., v=2.) == 0
    ld = LeadDeparture()
    assert self.run_for(ld, .5) + self.run_for(ld, 5., v=2.) == 0
    ld = LeadDeparture()
    assert self.run_for(ld, 5.) + self.run_for(ld, 1.5, v=1.) + self.run_for(ld, 20., gap=6.5) == 0
    ld = LeadDeparture()
    assert self.run_for(ld, 5.) + self.run_for(ld, 20., gap=20.) == 0

  def test_noisy_vision(self):
    for noise in (.1, .3, .5):
      false_alerts = missed = 0
      for _ in range(20):
        ld = LeadDeparture()
        false_alerts += self.run_for(ld, 90., noise=noise)
        ld = LeadDeparture()
        self.run_for(ld, 10., noise=min(noise, .3))
        missed += self.run_for(ld, 6., v=2., noise=min(noise, .3)) != 1
      assert false_alerts == 0 and missed == 0, (noise, false_alerts, missed)

  def test_lead_comes_and_goes(self):
    ld = LeadDeparture()
    self.run_for(ld, 5.)
    self.run_for(ld, 1., lead=False)
    assert self.run_for(ld, 5., v=2.) == 1


class TestLoop(AlkaLoop):
  """In the loop with the real car interface, selfdrived, controlsd and panda safety"""
  def _start(self, brake_pause=False, blinker_pause=0, lead_alert=False, **kwargs):
    params = Params()
    params.put_bool("dp_lat_alka_brake_pause", brake_pause, block=True)
    params.put("dp_lat_blinker_pause_kph", blinker_pause, block=True)
    params.put_bool("dp_ui_lead_depart_alert", lead_alert, block=True)
    self.blinker, self.lane_change = 0, None
    super()._start(**kwargs)

  def _can(self, v_kph, tsk, brake, driver_torque):
    msgs = super()._can(v_kph, tsk, brake, driver_torque)
    if self.blinker:
      values = {"Comfort_Signal_Left": self.blinker < 0, "Comfort_Signal_Right": self.blinker > 0, "COUNTER": self.frame % 16}
      msgs = [m for m in msgs if m[0] != 0x366] + [self.packer.make_can_msg("Blinkmodi_02", 0, values)]
    return msgs

  def _send(self, service, **fields):
    if service == 'modelV2' and self.lane_change is not None:
      msg = messaging.new_message(service, valid=True)
      msg.modelV2.action = fields['action']
      msg.modelV2.meta.laneChangeState = self.lane_change
      return self.pm.send(service, msg)
    return super()._send(service, **fields)

  def test_brake_pause(self):
    self._start(brake_pause=True)
    self._step(300)
    assert self.lat_active and self.torque[-1] > 20
    self._step(2, brake=True)
    assert not self.lat_active and self.selfdrived.alka.enabled
    self._step(50, brake=True)
    assert self.torque[-1] == 0
    self._step(30)
    assert not self.lat_active
    self._step(150)
    assert self.lat_active and self.torque[-1] > 20 and self.tx_blocked == 0

  def test_brake_pause_after_cruise(self):
    """The brake ends cruise and steering together"""
    self._start(brake_pause=True)
    self._step(300)
    self.events = [EventName.pcmEnable]
    self._step(1, tsk=TSK_ENABLED)
    self.events = []
    self._step(150, tsk=TSK_ENABLED)
    assert self.enabled and self.lat_active
    self.events = [EventName.pcmDisable]
    self._step(1, brake=True)
    self.events = []
    self._step(20, brake=True)
    assert not self.enabled and not self.lat_active
    self._step(150)
    assert self.lat_active and self.tx_blocked == 0

  def test_blinker_pause(self):
    for engaged in (False, True):
      with self.subTest(engaged=engaged):
        self._start(blinker_pause=30)
        tsk = TSK_ENABLED if engaged else TSK_MAIN
        self._step(300, v_kph=25.)
        if engaged:
          self.events = [EventName.pcmEnable]
          self._step(1, v_kph=25., tsk=tsk)
          self.events = []
        self._step(50, v_kph=25., tsk=tsk)
        assert self.lat_active and self.enabled == engaged
        self.blinker = 1
        self._step(20, v_kph=25., tsk=tsk)
        assert not self.lat_active and self.enabled == engaged
        self._step(100, v_kph=50., tsk=tsk)
        assert not self.lat_active and self.torque[-1] == 0
        self.blinker = 0
        self._step(50, v_kph=50., tsk=tsk)
        assert not self.lat_active
        self._step(200, v_kph=50., tsk=tsk)
        assert self.lat_active and self.torque[-1] > 20 and self.tx_blocked == 0

  def test_blinker_above_speed_and_lane_change(self):
    self._start(blinker_pause=30)
    self._step(300)
    self.blinker = -1
    self._step(100)
    assert self.lat_active
    self.lane_change = log.LaneChangeState.laneChangeStarting
    self._step(20)
    self._step(100, v_kph=25.)
    assert self.lat_active
    self.lane_change = log.LaneChangeState.off
    self._step(20, v_kph=25.)
    assert not self.lat_active

  def test_lead_alert(self):
    self._start(lead_alert=True)
    pm = messaging.PubMaster(['radarState'])
    sent = []
    send = self.selfdrived.pm.send
    def spy(service, msg):
      if service == 'selfdriveState':
        sent.append((msg.selfdriveState.alertType, str(msg.selfdriveState.alertSound)))
      send(service, msg)
    self.selfdrived.pm.send = spy
    for i in range(900):
      if i % 5 == 0:
        msg = messaging.new_message('radarState', valid=True)
        v = 0. if i < 600 else 2.
        msg.radarState.leadOne = {"present": True, "dRel": 5. + max(0, i - 600) * DT_CTRL * 2., "vLead": v}
        pm.send('radarState', msg)
      self._step(v_kph=0.)
    shown = [i for i, (t, _) in enumerate(sent) if t == "leadDeparted/permanent"]
    assert shown and 600 < shown[0] < 800
    assert {s for t, s in sent if t == "leadDeparted/permanent"} == {"prompt"}
    assert shown == list(range(shown[0], shown[-1] + 1))  # one alert


del AlkaLoop  # its own tests run in their own file
