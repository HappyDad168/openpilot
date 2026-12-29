
from opendbc.car.structs import CarParams
from opendbc.car.volkswagen.interface import CarInterface
from opendbc.car.volkswagen.values import CAR, VolkswagenFlags
from opendbc.safety import ALTERNATIVE_EXPERIENCE
from openpilot.cereal import log
from openpilot.common.params import Params
from openpilot.common.realtime import DT_CTRL
from openpilot.common.test import OpenpilotTestCase
from openpilot.dragonpilot.alka import AlkaState
from openpilot.dragonpilot.helpers import alka_supported, set_user_options
from openpilot.selfdrive.selfdrived.events import ET, Events

EventName = log.OnroadEvent.EventName
GOOD = {"main_on": True, "gear_ok": True, "parking_brake": False, "dm_red": False, "driver_input": False, "panda_lateral_allowed": True, "v_ego": 20.}


def step(alka, seconds=DT_CTRL, events=(), **kwargs):
  mismatch = False
  for _ in range(max(1, round(seconds / DT_CTRL))):
    e = Events()
    for name in events:
      e.add(name)
    mismatch |= alka.update(e, **(GOOD | kwargs))
  return mismatch


def engaged():
  alka = AlkaState(True)
  step(alka, 1.)
  assert alka.active
  return alka


class TestAlkaState(OpenpilotTestCase):
  def test_start(self):
    alka = AlkaState(True)
    step(alka)
    assert alka.enabled and not alka.active  # the panda has to know first
    step(alka, 0.4)
    assert not alka.active
    step(alka, 0.2)
    assert alka.active and ET.WARNING in alka.alert_types

  def test_never_starts(self):
    alka = AlkaState(False)
    step(alka, 2.)
    assert not alka.enabled
    for kwargs in ({"main_on": False}, {"gear_ok": False}, {"parking_brake": True}, {"events": [EventName.tooDistracted]},
                   {"events": [EventName.doorOpen]}, {"events": [EventName.calibrationIncomplete]}, {"events": [EventName.selfdriveInitializing]}):
      alka = AlkaState(True)
      step(alka, 2., **kwargs)
      assert not alka.enabled, kwargs

  def test_ends_right_away(self):
    for kwargs in ({"main_on": False}, {"gear_ok": False}, {"parking_brake": True}, {"events": [EventName.steerUnavailable]}):
      alka = engaged()
      step(alka, **kwargs)
      assert not alka.enabled and not alka.active, kwargs

  def test_brake_keeps_steering(self):
    alka = engaged()
    step(alka, 2., events=[EventName.pedalPressed], driver_input=True)
    assert alka.active

  def test_soft_disable(self):
    alka = engaged()
    step(alka, 2.9, events=[EventName.doorOpen])
    assert alka.active and ET.SOFT_DISABLE in alka.alert_types
    step(alka, 0.2, events=[EventName.doorOpen])
    assert not alka.enabled
    # recovers in time
    alka = engaged()
    step(alka, 2., events=[EventName.doorOpen])
    step(alka)
    assert alka.active and ET.SOFT_DISABLE not in alka.alert_types
    step(alka, 2.9, events=[EventName.doorOpen])
    assert alka.active

  def test_driver_monitoring(self):
    alka = engaged()
    # an unresponsive driver isn't dropped, not even by the lockout that follows
    step(alka, 10., dm_red=True, events=[EventName.driverDistracted3, EventName.tooDistracted])
    assert alka.active
    step(alka, dm_red=True, driver_input=True)
    assert not alka.enabled
    step(alka, 5.)
    assert not alka.enabled
    # only the main switch re-arms
    step(alka, main_on=False)
    step(alka, 1.)
    assert alka.active

  def test_panda_mismatch(self):
    alka = engaged()
    assert not step(alka, 5., panda_lateral_allowed=False, v_ego=0.)
    assert alka.active
    assert not step(alka, 0.4, panda_lateral_allowed=False)
    assert step(alka, 0.2, panda_lateral_allowed=False)
    assert not alka.enabled
    step(alka, 5.)
    assert not alka.enabled


class TestUserOptions(OpenpilotTestCase):
  def test_options(self):
    params = Params()
    for on in (False, True):
      params.put_bool("dp_lat_alka", on, block=True)
      params.put_bool("dp_vag_avoid_eps_lockout", on, block=True)
      CI = CarInterface(CarInterface.get_non_essential_params(CAR.SKODA_KODIAQ_MK1))
      set_user_options(CI.CP, params)
      assert alka_supported(CI.CP) == on
      assert CI.CP.alternativeExperience == (ALTERNATIVE_EXPERIENCE.ALKA if on else 0)
      # the car controller sees the option as well
      assert bool(CI.CC.CP.flags & VolkswagenFlags.AVOID_EPS_LOCKOUT) == on

  def test_other_cars(self):
    params = Params()
    params.put_bool("dp_lat_alka", True, block=True)
    params.put_bool("dp_vag_avoid_eps_lockout", True, block=True)
    CP = CarParams.new_message() if hasattr(CarParams, "new_message") else CarParams()
    set_user_options(CP, params)
    assert CP.flags == 0 and not alka_supported(CP)
