from pathlib import Path
from types import SimpleNamespace

from opendbc.car.vehicle_model import VehicleModel
from opendbc.car.volkswagen.interface import CarInterface
from opendbc.car.volkswagen.values import CAR, VolkswagenFlags
from openpilot.cereal import log
from openpilot.common.basedir import BASEDIR
from openpilot.common.constants import CV
from openpilot.common.params import Params
from openpilot.common.realtime import DT_MDL
from openpilot.common.test import OpenpilotTestCase
from openpilot.dragonpilot.helpers import display_should_be_on, has_bsm, lat_offset_curvature
from openpilot.dragonpilot.road_edge_detector import RoadEdgeDetector
from openpilot.selfdrive.controls.lib.desire_helper import DesireHelper
from openpilot.selfdrive.ui.translations.potools import extract_strings, parse_po
from openpilot.system.hardware import power_monitoring
from openpilot.system.ui.lib.multilang import TRANSLATIONS_DIR

State = log.LaneChangeState
MIN_SPEED = 20 * CV.MPH_TO_MS


def car_state(**kwargs):
  return SimpleNamespace(**({"vEgo": 25., "leftBlinker": False, "rightBlinker": False, "leftBlindspot": False, "rightBlindspot": False,
                             "steeringPressed": False, "steeringTorque": 0.} | kwargs))


def run(DH, seconds, prob=0.5, edges=(False, False), **kwargs):
  started = 0
  for _ in range(round(seconds / DT_MDL)):
    prev = DH.lane_change_state
    DH.update(car_state(**kwargs), True, prob, *edges)
    started += prev == State.preLaneChange and DH.lane_change_state == State.laneChangeStarting
  return started


class TestLaneChange(OpenpilotTestCase):
  def test_default_needs_nudge(self):
    DH = DesireHelper()
    assert run(DH, 20, leftBlinker=True) == 0
    assert run(DH, 0.1, leftBlinker=True, steeringPressed=True, steeringTorque=1.) == 1

  def test_auto_after_delay(self):
    DH = DesireHelper(MIN_SPEED, 1.)
    assert run(DH, 0.9, leftBlinker=True) == 0
    assert run(DH, 0.3, leftBlinker=True) == 1
    assert DH.desire == log.Desire.laneChangeLeft

  def test_auto_once_per_blinker(self):
    DH = DesireHelper(MIN_SPEED, 1.)
    assert run(DH, 2, leftBlinker=True) == 1
    assert run(DH, 30, prob=0., leftBlinker=True) == 0
    run(DH, 0.5, prob=0.)
    assert run(DH, 2, leftBlinker=True) == 1

  def test_blocked_restarts_delay(self):
    for blocked in ({"leftBlindspot": True}, {"edges": (True, False)}):
      DH = DesireHelper(MIN_SPEED, 1.)
      assert run(DH, 10, leftBlinker=True, **blocked) == 0
      assert run(DH, 0.9, leftBlinker=True) == 0
      assert run(DH, 0.3, leftBlinker=True) == 1

  def test_blocked_with_nudge(self):
    DH = DesireHelper()
    run(DH, 0.1, rightBlinker=True)
    assert run(DH, 5, edges=(False, True), rightBlinker=True, steeringPressed=True, steeringTorque=-1.) == 0

  def test_direction_change_and_counter_steer_restart_delay(self):
    DH = DesireHelper(MIN_SPEED, 1.)
    run(DH, 0.9, leftBlinker=True)
    assert run(DH, 0.9, rightBlinker=True) == 0
    DH = DesireHelper(MIN_SPEED, 1.)
    assert run(DH, 5, leftBlinker=True, steeringPressed=True, steeringTorque=-1.) == 0

  def test_speed_and_off(self):
    assert run(DesireHelper(MIN_SPEED, 1.), 5, vEgo=MIN_SPEED - 0.1, leftBlinker=True) == 0
    assert run(DesireHelper(0., 1.), 5, leftBlinker=True, steeringPressed=True, steeringTorque=1.) == 0


class TestHelpers(OpenpilotTestCase):
  def test_lat_offset_direction(self):
    # controls negate curvature to get the steering angle, where a positive angle is left
    CP = CarInterface.get_non_essential_params(CAR.SKODA_KODIAQ_MK1)
    VM = VehicleModel(CP)
    assert VM.get_steer_from_curvature(-lat_offset_curvature(10), 25., 0.) > 0
    assert VM.get_steer_from_curvature(-lat_offset_curvature(-10), 25., 0.) < 0
    assert lat_offset_curvature(0) == 0
    assert lat_offset_curvature(500) == lat_offset_curvature(15)

  def test_has_bsm(self):
    CP = CarInterface.get_non_essential_params(CAR.SKODA_KODIAQ_MK1)
    CP.flags &= ~int(VolkswagenFlags.HAS_BSM)
    assert not has_bsm(CP)
    CP.flags |= int(VolkswagenFlags.HAS_BSM)
    assert has_bsm(CP)
    assert not has_bsm(SimpleNamespace(brand="nope", flags=0xffff))

  def test_road_edge(self):
    RED = RoadEdgeDetector(True)
    RED.update([0.1, 0.9], [0.05, .9, .9, 0.8])
    assert RED.left_edge_detected and not RED.right_edge_detected
    RED = RoadEdgeDetector(False)
    RED.update([0.1, 0.1], [0., .9, .9, 0.])
    assert not RED.left_edge_detected and not RED.right_edge_detected

  def test_display_mode(self):
    expected = {0: (True, True, True), 1: (False, True, True), 2: (False, False, True), 3: (True, False, False), 4: (True, True, False)}
    for mode, results in expected.items():
      for (main, enabled), on in zip(((False, False), (True, False), (True, True)), results, strict=True):
        assert display_should_be_on(mode, main, enabled, False) == on
        assert display_should_be_on(mode, main, enabled, True)


class TestAutoShutdown(OpenpilotTestCase):
  def test_auto_shutdown(self):
    self._fixture("mocker").patch("time.monotonic", lambda: 1000.)
    params = Params()
    pm = power_monitoring.PowerMonitoring()

    def check(offroad_s, ignition=False, in_car=True, started_seen=True):
      return pm.should_shutdown(ignition, in_car, 1000. - offroad_s, started_seen)

    assert not check(900)
    params.put("dp_dev_auto_shutdown_in", 0, block=True)
    assert check(1)
    assert not check(1, ignition=True)
    assert not check(1, in_car=False)
    assert not check(1, started_seen=False)
    params.put("dp_dev_auto_shutdown_in", 10, block=True)
    assert not check(599)
    assert check(601)
    params.put_bool("DisablePowerDown", True, block=True)
    assert not check(601)


class TestTranslations(OpenpilotTestCase):
  def test_settings_have_zh_cht(self):
    _, entries = parse_po(Path(str(TRANSLATIONS_DIR)) / "app_zh-CHT.po")
    translated = {e.msgid for e in entries if e.msgstr}
    source = Path(BASEDIR) / "openpilot/selfdrive/ui/layouts/settings/dragonpilot.py"
    used = {e.msgid for e in extract_strings([str(source.relative_to(BASEDIR))], BASEDIR)}
    assert used and not used - translated
