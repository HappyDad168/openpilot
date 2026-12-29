"""The real car interface, selfdrived, controlsd and panda safety in a loop, on simulated CAN from an MQB car"""
import warnings

import numpy as np

from opendbc.can import CANPacker
from opendbc.car import Bus, gen_empty_fingerprint, structs
from opendbc.car.volkswagen.interface import CarInterface
from opendbc.car.volkswagen.values import CAR, DBC
from opendbc.safety import ALTERNATIVE_EXPERIENCE
from opendbc.safety.tests.libsafety import libsafety_py
from openpilot.cereal import log, messaging
from openpilot.common.params import Params
from openpilot.common.test import OpenpilotTestCase
from openpilot.dragonpilot.helpers import set_user_options
from openpilot.selfdrive.controls.controlsd import Controls
from openpilot.selfdrive.selfdrived.events import EventName
from openpilot.selfdrive.selfdrived.selfdrived import SelfdriveD

TSK_OFF, TSK_MAIN, TSK_ENABLED = 0, 2, 3
HCA_01 = 0x126
PT_MSGS = ("ESP_19", "ESP_05", "ESP_21", "TSK_06", "Motor_14", "Motor_20", "Gateway_72", "Gateway_73", "Kombi_01", "Kombi_03", "Blinkmodi_02",
           "Airbag_02", "LH_EPS_03", "LWI_01", "GRA_ACC_01")
CAM_MSGS = ("ACC_02", "ACC_06", "ACC_10")


class TestAlkaIntegration(OpenpilotTestCase):
  def setUp(self):
    super().setUp()
    warnings.simplefilter("ignore")
    self.events: list = []

  def _start(self, alka=True, alpha_long=False):
    params = Params()
    params.put_bool("dp_lat_alka", alka, block=True)
    fingerprint = gen_empty_fingerprint()
    fingerprint[0], fingerprint[1] = {0xAD: 8}, {0xB2: 8}
    CP = CarInterface.get_params(CAR.SKODA_KODIAQ_MK1, fingerprint, [], alpha_long, False, False)
    assert CP.networkLocation == structs.CarParams.NetworkLocation.gateway
    assert CP.openpilotLongitudinalControl == alpha_long
    set_user_options(CP, params)
    params.put("CarParams", CP.to_bytes(), block=True)

    self.CP = CP
    self.CI = CarInterface(CP)
    self.controls = Controls()
    self.selfdrived = SelfdriveD(messaging.log_from_bytes(CP.to_bytes(), structs.car.CarParams))
    self.selfdrived.initialized = True

    def update_events(CS):
      self.selfdrived.events.clear()
      for e in self.events:
        self.selfdrived.events.add(e)
    self.selfdrived.update_events = update_events

    self.safety = libsafety_py.libsafety
    self.safety.set_alternative_experience(CP.alternativeExperience)
    config = CP.safetyConfigs[0]
    self.safety.set_safety_hooks(config.safetyModel.raw, config.safetyParam)
    self.safety.init_tests()
    self.safety.set_alternative_experience(CP.alternativeExperience)

    self.packer = CANPacker(DBC[CP.carFingerprint][Bus.pt])
    self.pm = messaging.PubMaster(['carState', 'modelV2', 'vehicleParameters', 'driverMonitoringState', 'pandaStateExt', 'carOutput',
                                   'longitudinalPlan', 'pandaStates'])
    self.frame = 0
    self.set_button = False
    self.CC = structs.CarControl().as_reader()
    self.torque, self.tx_blocked, self.alka = [], 0, []

  def _send(self, service, **fields):
    msg = messaging.new_message(service, valid=True)
    for k, v in fields.items():
      setattr(getattr(msg, service), k, v)
    self.pm.send(service, msg)

  def _can(self, v_kph, tsk, brake, driver_torque):
    values = {
      "ESP_19": {f"ESP_{w}_Radgeschw_02": v_kph for w in ("HL", "HR", "VL", "VR")}, "TSK_06": {"TSK_Status": tsk}, "Motor_14": {"MO_Fahrer_bremst": brake},
      "Gateway_73": {"GE_Fahrstufe": 8}, "GRA_ACC_01": {"GRA_Hauptschalter": 1, "GRA_Tip_Setzen": self.set_button},
      "Airbag_02": {"AB_Gurtschloss_FA": 3}, "Kombi_01": {"KBI_angez_Geschw": v_kph},
      "LH_EPS_03": {"EPS_HCA_Status": 3, "EPS_Lenkmoment": abs(driver_torque), "EPS_VZ_Lenkmoment": driver_torque < 0},
    }
    msgs = [self.packer.make_can_msg(m, 0, values.get(m, {}) | {"COUNTER": self.frame % 16}) for m in PT_MSGS]
    return msgs + [self.packer.make_can_msg(m, 2, {"COUNTER": self.frame % 16, "ACC_Gesetzte_Zeitluecke": 2} if m == "ACC_02" else {"COUNTER": self.frame % 16})
                   for m in CAM_MSGS]

  def _step(self, n=1, v_kph=60., tsk=TSK_MAIN, brake=False, driver_torque=0, dm_red=False, curvature=.004):
    for _ in range(n):
      self.frame += 1
      t = int(self.frame * 1e7)
      self.safety.set_timer(self.frame * 10000 % (1 << 32))
      can = self._can(v_kph, tsk, brake, driver_torque)
      for addr, dat, bus in can:
        self.safety.safety_rx_hook(libsafety_py.make_CANPacket(addr, bus, dat))
      if self.frame % 10 == 0:
        self.safety.safety_heartbeat(self.selfdrived.enabled)
        self.safety.safety_heartbeat_alka(self.selfdrived.alka.enabled)
      if self.frame % 100 == 0:
        self.safety.safety_tick()
        self.safety.safety_heartbeat_check()

      CS = self.CI.update([(t, can)])
      CS.canValid = True
      msg = messaging.new_message('carState', valid=True)
      msg.carState = CS
      self.pm.send('carState', msg)
      if self.frame % 5 == 0:
        self._send('modelV2', action={'desiredCurvature': curvature})
        self._send('vehicleParameters', stiffnessFactor=1., steerRatio=self.CP.steerRatio)
        self._send('driverMonitoringState', alertLevel='three' if dm_red else 'none')
        self._send('longitudinalPlan')
      if self.frame % 10 == 0:
        self._send('pandaStateExt', lateralAllowed=bool(self._panda_lateral_allowed()))

      self.selfdrived.step()
      self.controls.sm.update(100)
      self.controls.update()
      CC, lac_log = self.controls.state_control()
      self.controls.publish(CC, lac_log)

      actuators, sendcan = self.CI.apply(CC.as_reader(), t)
      self._send('carOutput', actuatorsOutput=actuators)
      torque = None
      for addr, dat, bus in sendcan:
        ok = self.safety.safety_tx_hook(libsafety_py.make_CANPacket(addr, bus, dat))
        self.tx_blocked += int(not ok)  # any message, not only steering
        if addr == HCA_01:
          torque = (dat[2] | (dat[3] & 0x1) << 8) if len(dat) >= 4 else 0
      if torque is not None:
        self.torque.append(torque)
      self.lat_active, self.enabled = CC.latActive, CC.enabled

  def _panda_lateral_allowed(self):
    # same terms as the health packet
    return (self.CP.alternativeExperience & ALTERNATIVE_EXPERIENCE.ALKA) and self.selfdrived.alka.enabled and self.safety.get_acc_main_on()

  def test_steers_with_main_on(self):
    self._start()
    self._step(100, tsk=TSK_OFF)
    assert not self.lat_active and not any(self.torque)
    self._step(300)
    assert self.lat_active and not self.enabled
    assert max(self.torque) > 20 and self.tx_blocked == 0
    assert self.selfdrived.alka.active and not self.safety.get_controls_allowed()

    # keeps steering while braking
    self._step(100, brake=True)
    assert self.lat_active and self.torque[-1] > 20 and self.tx_blocked == 0

    # the main switch turns it off at once, the panda is never asked for more than it allows
    self._step(1, tsk=TSK_OFF)
    assert not self.lat_active
    self._step(50, tsk=TSK_OFF)
    assert self.torque[-1] == 0

  def test_off_by_default(self):
    self._start(alka=False)
    self._step(300)
    assert not self.lat_active and not any(self.torque)

  def test_with_alpha_long(self):
    self._start(alpha_long=True)
    self._step(300)
    assert self.lat_active and not self.enabled and self.tx_blocked == 0
    # the panda allows engaging when the SET button is released
    self.set_button = True
    self._step(10)
    self.set_button = False
    self._step(5)
    assert self.safety.get_controls_allowed()
    self.events = [EventName.buttonEnable]
    self._step(1)
    self.events = []
    self._step(200)
    assert self.enabled
    assert self.lat_active and max(self.torque) > 20 and self.tx_blocked == 0

  def test_standstill(self):
    self._start()
    self._step(300, v_kph=0.)
    assert not self.lat_active and not any(self.torque)

  def test_events(self):
    self._start()
    self._step(200)
    self.events = [EventName.espDisabled]  # soft disable
    self._step(100)
    assert self.lat_active
    self._step(250)
    assert not self.lat_active
    self.events = []
    self._step(200)
    assert self.lat_active
    self.events = [EventName.steerUnavailable]  # immediate disable
    self._step(2)
    assert not self.lat_active

  def test_unresponsive_driver(self):
    self._start()
    self._step(200)
    self._step(200, dm_red=True)
    assert self.lat_active
    self._step(20, brake=True)
    assert not self.lat_active
    self._step(200)  # stays off until the main switch is toggled
    assert not self.lat_active
    self._step(20, tsk=TSK_OFF)
    self._step(200)
    assert self.lat_active

  def test_panda_disagrees(self):
    self._start()
    self._step(200)
    self._panda_lateral_allowed = lambda: False
    self._step(100)
    assert not self.lat_active
    assert log.OnroadEvent.EventName.controlsMismatch in self.selfdrived.events.names or not self.selfdrived.alka.enabled

  def test_handover_with_cruise(self):
    """Engaging and disengaging openpilot doesn't interrupt the steering"""
    self._start()
    self._step(300)
    n = len(self.torque)
    self.events = [EventName.pcmEnable]
    self._step(1, tsk=TSK_ENABLED)
    self.events = []
    self._step(150, tsk=TSK_ENABLED)
    assert self.enabled and self.lat_active and self.safety.get_controls_allowed()
    self.events = [EventName.pcmDisable]
    self._step(1, tsk=TSK_MAIN, brake=True)
    self.events = []
    self._step(150, brake=True)
    assert not self.enabled and self.lat_active
    assert self.tx_blocked == 0 and min(self.torque[n:]) > 20

  def test_limits(self):
    """Random steering demands and driver torque never go beyond what the panda allows"""
    self._start()
    rng = np.random.default_rng(0)
    self._step(100)
    for _ in range(60):
      self._step(int(rng.integers(5, 40)), v_kph=float(rng.uniform(20, 130)), brake=bool(rng.random() < .3), driver_torque=float(rng.uniform(-2, 2)),
                 curvature=float(rng.uniform(-.01, .01)))
    assert self.tx_blocked == 0 and max(self.torque) > 50
