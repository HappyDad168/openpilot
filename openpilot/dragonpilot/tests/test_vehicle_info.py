import math
import re
import subprocess
import sys
import time
from types import SimpleNamespace

from opendbc import DBC_PATH
from opendbc.can import CANPacker
from opendbc.can.dbc import DBC
from opendbc.car import gen_empty_fingerprint
from opendbc.car.volkswagen.interface import CarInterface
from opendbc.car.volkswagen.values import CAR
from openpilot.cereal import messaging
from openpilot.common.params import Params
from openpilot.common.test import OpenpilotTestCase
from openpilot.dragonpilot.onroad_ui import vehicle_info_lines
from openpilot.dragonpilot.vehicle_info import MAX_AGE, SIGNALS, VehicleInfo, decode
from openpilot.system.manager.process_config import managed_processes

VALUES = {"gearboxOilTemp": 86., "engineOilTemp": 95., "coolantTemp": 90., "intakeTemp": 33., "outsideTemp": 23.5,
          "boostPressure": 1.35, "engineOilPressure": 2.4, "gear": 5., "fuelLiters": 42.}


def frames(values=VALUES):
  packer = CANPacker("vw_mqb")
  messages: dict = {}
  for key, value in values.items():
    messages.setdefault(SIGNALS[key].message, {})[SIGNALS[key].name] = value
  return [packer.make_can_msg(m, 1, v) for m, v in messages.items()]


def filled(values=VALUES, src=1):
  info = VehicleInfo()
  for address, dat, _ in frames(values):
    info.update(address, dat, src, 100.)
  return info


class TestDecode(OpenpilotTestCase):
  def test_signals_match_dbc(self):
    dbc = DBC("vw_mqb")
    with open(f"{DBC_PATH}/vw_mqb.dbc") as f:
      text = f.read()
    for signal in SIGNALS.values():
      message = dbc.name_to_msg[signal.message]
      ref = message.sigs[signal.name]
      assert (message.address, ref.start_bit, ref.size, ref.factor, ref.offset) == signal[2:7]
      assert ref.is_little_endian and not ref.is_signed and message.size == 8
      # the largest known value is the one in the range of the DBC
      high = float(re.search(rf"SG_ {signal.name} : .*?\[.*?\|(.*?)\]", text)[1])
      if signal.name != "MO_Istgang":
        assert abs(signal.raw_max * signal.factor + signal.offset - high) < 1.6, signal.name

  def test_values(self):
    for src in (0, 1, 2):
      for key, value in filled(src=src).values(100.5).items():
        assert abs(value - VALUES[key]) < .4, (key, value)

  def test_own_messages_are_ignored(self):
    assert all(math.isnan(v) for v in filled(src=129).values(100.).values())

  def test_missing_and_old(self):
    values = filled({"engineOilTemp": 80.}).values(100.)
    assert math.isnan(values["gearboxOilTemp"]) and values["engineOilTemp"] == 80.
    assert all(math.isnan(v) for v in filled().values(100. + MAX_AGE).values())
    assert all(math.isnan(v) for v in VehicleInfo().values(0.).values())

  def test_not_available_values(self):
    for key, signal in SIGNALS.items():
      assert math.isnan(decode(signal, b"\xff" * 8)), key
      assert math.isnan(decode(signal, b"\x00" * 4)), key


class TestText(OpenpilotTestCase):
  def test_lines(self):
    info = SimpleNamespace(**(VALUES | {"boostPressure": float("nan")}))
    assert vehicle_info_lines(info, 0) == []
    assert [v for _, v in vehicle_info_lines(info, 1)] == ["86°C", "95°C", "90°C", "33°C", "23.5°C"]
    assert [v for _, v in vehicle_info_lines(info, 2)][5:] == ["2.4 bar", "5", "42 L"]


class TestProcess(OpenpilotTestCase):
  def test_runs_only_when_wanted(self):
    proc, params = managed_processes["vehicle_info"], Params()
    for mode, started, expected in ((0, True, False), (1, True, True), (2, True, True), (2, False, False)):
      params.put("dp_ui_vehicle_info", mode, block=True)
      assert proc.should_run(started, params, None) == expected

  def _run(self, candidate):
    CP = CarInterface.get_params(candidate, gen_empty_fingerprint(), [], False, False, False)
    Params().put("CarParams", CP.to_bytes(), block=True)
    pm = messaging.PubMaster(["can"])
    sock = messaging.sub_sock("vehicleInfoExt", conflate=True)
    can = frames() + [(0x200 + i, bytes(8), 0) for i in range(40)]
    p = subprocess.Popen([sys.executable, "-m", "openpilot.dragonpilot.vehicle_info"])
    try:
      msg = None
      for _ in range(800):
        event = messaging.new_message("can", len(can), valid=True)
        for frame, (address, dat, src) in zip(event.can, can, strict=True):
          frame.address, frame.dat, frame.src = address, dat, src
        pm.send("can", event)
        time.sleep(.01)
        msg = messaging.recv_one_or_none(sock) or msg
      assert p.poll() is None and msg is not None
      return msg.vehicleInfoExt
    finally:
      p.kill()
      p.wait()

  def test_end_to_end(self):
    info = self._run(CAR.SKODA_KODIAQ_MK1)
    for key, value in VALUES.items():
      assert abs(getattr(info, key) - value) < .4, key

  def test_other_platform(self):
    info = self._run(CAR.VOLKSWAGEN_GOLF_MK7)
    assert abs(info.gearboxOilTemp - 86.) < .4
    info = self._run(CAR.VOLKSWAGEN_PASSAT_NMS)  # the same numbers mean something else there
    assert all(math.isnan(getattr(info, key)) for key in SIGNALS)
