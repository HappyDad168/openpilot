import math
import re
import subprocess
import sys
import time
from types import SimpleNamespace
from unittest.mock import patch

import raylib_nb as rl

from opendbc import DBC_PATH
from opendbc.can import CANPacker
from opendbc.can.dbc import DBC
from opendbc.car import gen_empty_fingerprint
from opendbc.car.volkswagen.interface import CarInterface
from opendbc.car.volkswagen.values import CAR
from openpilot.cereal import messaging
from openpilot.common.params import Params
from openpilot.common.test import OpenpilotTestCase
from openpilot.dragonpilot import gauges as module
from openpilot.dragonpilot.onroad_ui import vehicle_info_lines
from openpilot.dragonpilot.vehicle_info import MAX_AGE, SIGNALS, VehicleInfo, decode
from openpilot.system.manager.process_config import managed_processes
from openpilot.system.ui.lib.application import MousePos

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
    assert [v for _, v in vehicle_info_lines(info)] == ["86°C", "95°C", "90°C", "33°C", "23.5°C", "2.4 bar", "5", "42 L"]


class FakeState:
  """What the gauges use of ui_state"""
  def __init__(self, mode=2, alert='none', alive=True, voltage=14100, **values):
    self.dp_ui_vehicle_info = mode
    info = SimpleNamespace(**(VALUES | values))
    messages = {'vehicleInfoExt': info, 'peripheralState': SimpleNamespace(voltage=voltage), 'selfdriveState': SimpleNamespace(alertSize=alert)}
    self.sm = type("SM", (dict,), {"alive": {'vehicleInfoExt': alive, 'peripheralState': True}})(messages)

  def received_since_started(self, service):
    return True


class TestGauges(OpenpilotTestCase):
  RECT = rl.Rectangle(30, 30, 2100, 1020)

  def render(self, gauges, hide_small=False, **kwargs):
    drawn = []
    with patch("openpilot.selfdrive.ui.ui_state.ui_state", FakeState(**kwargs)), \
         patch.object(module, "draw_gauge", lambda g, value, needle, x, y, r, small: drawn.append((g.key, x, y, r, small))), \
         patch.object(module.rl, "draw_rectangle_rec", lambda *_: None):
      gauges.render(self.RECT, hide_small)
    return drawn

  def test_definitions(self):
    keys = [g.key for g in module.GAUGES]
    assert set(keys) - {"batteryVoltage"} <= set(SIGNALS) and len(set(keys)) == len(keys)
    for g in module.GAUGES:
      steps = (g.high - g.low) / g.step
      assert abs(steps - round(steps)) < 1e-6 and (g.red is None or g.low < g.red < g.high)

  def test_needle_stays_on_the_scale(self):
    g = module.GAUGES[0]
    assert module.needle_angle(g, -50.) == module.needle_angle(g, g.low) == math.radians(135)
    assert module.needle_angle(g, 999.) == module.needle_angle(g, g.high) == math.radians(405)

  def test_small_and_page(self):
    gauges = module.Gauges()
    small = self.render(gauges)
    assert [d[0] for d in small] == ["gearboxOilTemp", "engineOilTemp", "coolantTemp", "boostPressure"] and all(d[4] for d in small)
    assert not gauges.handle_press(MousePos(1080, 540))  # opens the sidebar as always
    assert gauges.handle_press(MousePos(small[2][1], small[2][2]))
    page = self.render(gauges)
    assert len(page) == len(module.GAUGES) and not any(d[4] for d in page)
    for _, x, y, r, _ in page:  # with the labels
      assert self.RECT.x <= x - r and x + r <= self.RECT.x + self.RECT.width
      assert self.RECT.y <= y - r and y + 1.35 * r <= self.RECT.y + self.RECT.height
    assert gauges.handle_press(MousePos(1080, 540)) and not gauges.page_open

  def test_alert_closes_the_page(self):
    for size in ('small', 'mid', 'full'):
      gauges = module.Gauges()
      gauges.page_open = True
      drawn = self.render(gauges, alert=size)
      assert not gauges.page_open and len(drawn) == (4 if size == 'small' else 0)
      self.render(gauges)
      assert not gauges.page_open  # doesn't come back by itself

  def test_nothing_to_show(self):
    assert self.render(module.Gauges(), mode=0) == self.render(module.Gauges(), mode=1) == []
    assert self.render(module.Gauges(), hide_small=True) == []
    nan = dict.fromkeys(VALUES, float("nan"))
    assert self.render(module.Gauges(), voltage=0, **nan) == []
    assert [d[0] for d in self.render(module.Gauges(), alive=False)] == ["batteryVoltage"]
    gauges = module.Gauges()
    gauges.page_open = True
    self.render(gauges, mode=0)
    assert not gauges.page_open

  def test_missing_values_leave_no_gap(self):
    assert [d[0] for d in self.render(module.Gauges(), gearboxOilTemp=float("nan"))] == \
      ["engineOilTemp", "coolantTemp", "boostPressure", "engineOilPressure"]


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
