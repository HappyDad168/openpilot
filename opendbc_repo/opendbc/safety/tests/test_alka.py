#!/usr/bin/env python3
import re
import unittest
from pathlib import Path

from opendbc.car.structs import CarParams
from opendbc.car.volkswagen.values import VolkswagenSafetyFlags
from opendbc.safety import ALTERNATIVE_EXPERIENCE
from opendbc.safety.tests import test_volkswagen_mqb as mqb

ALKA = ALTERNATIVE_EXPERIENCE.ALKA


class AlkaBase(mqb.TestVolkswagenMqbSafetyBase):
  """Runs all the regular MQB tests with the ALKA flag and heartbeat set, on top of the ones here"""
  SAFETY_MODEL = CarParams.SafetyModel.volkswagen

  def setUp(self):
    super().setUp()
    self.safety.set_alternative_experience(ALKA)
    self.safety.safety_heartbeat_alka(True)

  def _alka(self, alt_exp=ALKA, heartbeat=True, main=True, speed=50, rx=True, cruise=False):
    self.safety.set_alternative_experience(alt_exp)
    self.safety.set_safety_hooks(self.SAFETY_MODEL, self.SAFETY_PARAM)
    self.safety.init_tests()
    self.safety.set_alternative_experience(alt_exp)
    self.safety.safety_heartbeat_alka(heartbeat)
    for _ in range(6):
      self._rx(self._torque_driver_msg(0))
    self._rx(self._speed_msg(speed))
    self._rx(self._tsk_status_msg(cruise, main_switch=main))
    if rx:
      self.safety.set_rx_checks_received(-1, 0)
    self.safety.set_controls_allowed(False)

  def _steer_allowed(self):
    self.safety.set_desired_torque_last(0)
    self.safety.set_rt_torque_last(0)
    allowed = self._tx(self._torque_cmd_msg(self.MAX_RATE_UP))
    # zero torque is always fine, and both copies always agree
    self.assertTrue(self._tx(self._torque_cmd_msg(0, steer_req=0)))
    return allowed

  def test_alka_conditions(self):
    self._alka()
    self.assertTrue(self._steer_allowed())
    self.assertFalse(self.safety.get_controls_allowed())
    for kwargs in ({"alt_exp": 0}, {"alt_exp": ALKA >> 1}, {"heartbeat": False}, {"main": False}, {"speed": 0}, {"rx": False}):
      with self.subTest(**kwargs):
        self._alka(**kwargs)
        self.assertFalse(self._steer_allowed())
        # regular engagement isn't affected
        self.safety.set_controls_allowed(True)
        self.assertTrue(self._steer_allowed())

  def test_alka_with_other_flags(self):
    for flag in (1 << i for i in range(16)):
      self._alka(alt_exp=ALKA | flag)
      self.assertTrue(self._steer_allowed())
      self._alka(alt_exp=(0xFFFF & ~ALKA) & ~flag)
      self.assertFalse(self._steer_allowed())

  def test_alka_ends_right_away(self):
    ends = {
      "main switch": lambda: self._rx(self._tsk_status_msg(False, main_switch=False)),
      "standstill": lambda: self._rx(self._speed_msg(0)),
      "heartbeat": lambda: self.safety.safety_heartbeat_alka(False),
      "acc fault": lambda: self._rx(self.packer.make_can_msg_safety("TSK_06", 0, {"TSK_Status": 6})),
    }
    for name, end in ends.items():
      with self.subTest(name):
        self._alka()
        self.assertTrue(self._steer_allowed())
        end()
        self.assertFalse(self._steer_allowed())

  def test_alka_brake_and_gas(self):
    for msg in (self._user_brake_msg(1), self._user_gas_msg(100), self._gra_acc_01_msg(cancel=1, bus=0)):
      self._alka()
      self._rx(msg)
      self.assertTrue(self._steer_allowed())
      self.assertFalse(self.safety.get_controls_allowed())

  def test_alka_rx_checks(self):
    n = self.safety.get_rx_checks_len()
    for i in range(n):
      with self.subTest(lagging=i):
        self._alka()
        self.safety.set_timer(3_000_000)
        self.safety.set_rx_checks_received(i, 2_000_000)
        self.safety.safety_tick()
        self.assertFalse(self._steer_allowed())
        # recovers with the messages
        self.safety.set_rx_checks_received(-1, 0)
        self.safety.safety_tick()
        self.assertTrue(self._steer_allowed())

  def test_alka_bad_checksum(self):
    self._alka()
    msg = self._tsk_status_msg(False)
    msg[0].data[0] ^= 0xFF
    self.assertFalse(self._rx(msg))
    self.assertFalse(self._steer_allowed())

  def test_alka_torque_limits(self):
    self._alka()
    self.assertTrue(self._steer_allowed())
    for sign in (-1, 1):
      for torque, allowed in ((self.MAX_RATE_UP, True), (self.MAX_RATE_UP + 1, False)):
        self.safety.set_desired_torque_last(0)
        self.safety.set_rt_torque_last(0)
        self.assertEqual(allowed, self._tx(self._torque_cmd_msg(sign * torque)))
      self.safety.set_desired_torque_last(sign * 300)
      self.safety.set_rt_torque_last(sign * 300)
      self.assertTrue(self._tx(self._torque_cmd_msg(sign * 300)))
      self.assertFalse(self._tx(self._torque_cmd_msg(sign * 301)))

  def test_alka_no_longitudinal(self):
    self._alka()
    self.assertFalse(self.safety.get_longitudinal_allowed())
    self.assertFalse(self._tx(self._gra_acc_01_msg(resume=1)))
    self.assertFalse(self._tx(self._acc_06_msg(1.0)))
    self.assertFalse(self._tx(self._acc_07_msg(-1.0)))

  def test_alka_state_reset(self):
    self._alka()
    self.safety.set_safety_hooks(CarParams.SafetyModel.noOutput, 0)
    self.assertFalse(self._tx(self._torque_cmd_msg(1)))


class TestVolkswagenMqbAlkaStockSafety(AlkaBase, mqb.TestVolkswagenMqbStockSafety):
  pass


class TestVolkswagenMqbAlkaLongSafety(AlkaBase, mqb.TestVolkswagenMqbLongSafety):
  SAFETY_PARAM = VolkswagenSafetyFlags.LONG_CONTROL


class TestAlkaModes(unittest.TestCase):
  def test_supported_modes(self):
    modes = Path(__file__).parents[1] / "modes"
    self.assertEqual([f.name for f in modes.glob("*.h") if re.search(r"alka_supported\s*=\s*true", f.read_text())], ["volkswagen_mqb.h"])


del AlkaBase

if __name__ == "__main__":
  unittest.main()
