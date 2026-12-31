import math
import multiprocessing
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
from openpilot.dragonpilot.gauge_dials import BOOST_DIAL, FUEL_DIAL, PAGE_RADIUS, RPM_DIAL, SMALL_RADIUS, TEMPERATURES, temperature_dial
from openpilot.dragonpilot.onroad_ui import vehicle_info_lines
from openpilot.dragonpilot.vehicle_info import MAX_AGE, RATE, SIGNALS, RelativePressure, VehicleInfo, decode
from openpilot.dragonpilot.voltage_history import DURATION, VoltageHistory
from openpilot.system.manager.process_config import managed_processes
from openpilot.system.ui.lib.application import MousePos, gui_app

VALUES = {"gearboxOilTemp": 86., "engineOilTemp": 95., "coolantTemp": 90., "intakeTemp": 33., "outsideTemp": 23.5,
          "boostPressure": 1.35, "engineOilPressure": 2.4, "gear": 5., "fuelLiters": 42.,
          "engineRpm": 2250., "engineRpmLimit": 6000., "intakeVacuum": 0., "tankCapacity": 58., "lowFuel": 1.,
          "wiper": 1., "rearFogLight": 1.}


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
      if signal.name not in ("MO_Istgang", "MO_obere_Drehzahlgrenze"):  # these allow the special values too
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
      if signal.size > 1:
        assert math.isnan(decode(signal, b"\xff" * 8)), key
      assert math.isnan(decode(signal, b"\x00" * 4)), key


class TestRelativePressure(OpenpilotTestCase):
  NAN = float("nan")

  def update(self, pressure, boost, vacuum=0., rpm=2000.):
    return pressure.update({"boostPressure": boost, "intakeVacuum": vacuum, "engineRpm": rpm})

  def test_vacuum_and_boost(self):
    p = RelativePressure()
    assert self.update(p, 1., vacuum=630.) == -.63
    assert abs(self.update(p, 1.58) - .58) < 1e-6
    assert self.update(p, .97) == 0.

  def test_learns_the_air_pressure_at_idle(self):
    p = RelativePressure()
    for _ in range(round(30 * RATE)):  # 2000 m high
      assert self.update(p, .8, vacuum=500., rpm=750.) == -.5
    assert abs(self.update(p, 1.4) - .6) < .01
    for _ in range(round(30 * RATE)):  # not from boost, and not while the engine speed isn't known
      self.update(p, 1.05)
      self.update(p, 1.8, rpm=750.)
      self.update(p, 1.05, rpm=self.NAN)
    assert abs(self.update(p, 1.4) - .6) < .01

  def test_missing_values(self):
    p = RelativePressure()
    assert math.isnan(self.update(p, self.NAN))
    assert math.isnan(self.update(p, self.NAN, vacuum=self.NAN, rpm=self.NAN))
    assert self.update(p, self.NAN, vacuum=400.) == -.4
    assert abs(self.update(p, 1.5, vacuum=self.NAN, rpm=self.NAN) - .5) < 1e-6
    assert p.ambient == 1.


class TestVoltageHistory(OpenpilotTestCase):
  def test_lines(self):
    history = VoltageHistory()
    assert history.lines(0.) == []
    history.add(12., 0.)
    assert history.lines(0.) == []  # one point is no line
    for i in range(1, 2001):
      history.add(14., i / 2)
    line, = history.lines(1000.)
    assert len(line) == 2 * DURATION + 1 and line[0].tolist() == [DURATION, 14.] and line[-1].tolist() == [0., 14.]

  def test_gap_and_no_reading(self):
    history = VoltageHistory()
    for now, volts in ((0., 12.), (.5, 12.), (1., 0.), (1.5, 12.), (20., 14.), (20.5, 14.)):
      history.add(volts, now)
    assert [len(line) for line in history.lines(21.)] == [3, 2]
    assert [len(line) for line in history.lines(301.)] == [2]  # the old ones go away without new ones too
    assert history.lines(1000.) == []


class TestText(OpenpilotTestCase):
  def test_lines(self):
    info = SimpleNamespace(**(VALUES | {"boostPressure": float("nan")}))
    assert [v for _, v in vehicle_info_lines(info)] == ["86°C", "95°C", "90°C", "33°C", "23.5°C", "2.4 bar", "5", "42 L", "On", "On"]


class FakeState:
  """What the gauges use of ui_state"""
  def __init__(self, mode=2, alert='none', alive=True, voltage=14100, **values):
    self.dp_ui_vehicle_info = mode
    info = SimpleNamespace(**(VALUES | {"relativePressure": .35} | values))
    messages = {'vehicleInfoExt': info, 'peripheralState': SimpleNamespace(voltage=voltage), 'selfdriveState': SimpleNamespace(alertSize=alert)}
    self.sm = type("SM", (dict,), {"alive": {'vehicleInfoExt': alive, 'peripheralState': True}})(messages)

  def received_since_started(self, service):
    return True


def draw_all():
  """every gauge with normal, extreme and missing values"""
  nan = float("nan")
  infos = ({}, {"intakeVacuum": nan, "engineRpmLimit": nan, "tankCapacity": nan, "lowFuel": nan}, {"engineRpmLimit": 8000., "lowFuel": 0.})
  module.voltage_history.add(14., time.monotonic() - 1)
  module.voltage_history.add(14.1, time.monotonic())
  gui_app.init_window("test")
  for g in module.GAUGES:
    for value in (-100., 0., 5., 1e4):
      for info in infos:
        reading = module.Reading(value, value, SimpleNamespace(**(VALUES | info)))
        module.draw_gauge(g, reading, 500., 500., False)
        if g.draw_small is not None:
          module.draw_gauge(g, reading, 500., 500., True)
  gui_app.close()


class TestGauges(OpenpilotTestCase):
  RECT = rl.Rectangle(30, 30, 2100, 1020)

  def render(self, gauges, hide_small=False, **kwargs):
    drawn = []
    with patch("openpilot.selfdrive.ui.ui_state.ui_state", FakeState(**kwargs)), \
         patch.object(module, "draw_gauge", lambda g, reading, x, y, small: drawn.append((g.key, x, y, small))), \
         patch.object(module.rl, "draw_rectangle_rec", lambda *_: None):
      gauges.render(self.RECT, hide_small)
    return drawn

  def test_definitions(self):
    keys = [g.key for g in module.GAUGES]
    assert set(keys) - {"batteryVoltage", "relativePressure"} <= set(SIGNALS) and len(set(keys)) == len(keys)
    for t in TEMPERATURES.values():
      steps = (t.high - t.low) / t.step
      assert abs(steps - round(steps)) < 1e-6 and (t.low if t.blue is None else t.blue) < t.red < t.high

  def test_needle_stays_on_the_scale(self):
    for dial in (BOOST_DIAL, RPM_DIAL, FUEL_DIAL, *(temperature_dial(k, small) for k in TEMPERATURES for small in (True, False))):
      assert dial.degrees(-1e3) == dial.degrees(dial.low) == dial.start
      assert dial.degrees(1e5) == dial.degrees(dial.high) == dial.end

  def test_engine_speed_limit(self):
    for limit, red in ((6000., 6000.), (float("nan"), 6500.), (50., 6500.), (12700., 6500.)):
      assert module.rpm_red(limit) == red

  def test_draws(self):
    # in its own process: a window changes how a process reacts to signals, and the tests share theirs
    p = multiprocessing.get_context("spawn").Process(target=draw_all)
    p.start()
    p.join(60)
    try:
      assert p.exitcode == 0
    finally:
      p.kill()
      p.join()

  def test_small_and_page(self):
    gauges = module.Gauges()
    small = self.render(gauges)
    assert [d[0] for d in small] == ["gearboxOilTemp", "engineOilTemp", "coolantTemp", "relativePressure"] and all(d[3] for d in small)
    assert not gauges.handle_press(MousePos(1080, 540))  # opens the sidebar as always
    assert gauges.handle_press(MousePos(small[2][1], small[2][2]))
    page = self.render(gauges)
    assert len(page) == len(module.GAUGES) and not any(d[3] for d in page)
    for drawn, r in ((small, SMALL_RADIUS), (page, PAGE_RADIUS)):
      for _, x, y, _ in drawn:
        assert self.RECT.x <= x - r and x + r <= self.RECT.x + self.RECT.width
        assert self.RECT.y <= y - r and y + r <= self.RECT.y + self.RECT.height
        assert all(math.hypot(x - x1, y - y1) >= 2 * r for _, x1, y1, _ in drawn if (x, y) != (x1, y1))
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
    nan = dict.fromkeys([*VALUES, "relativePressure"], float("nan"))
    assert self.render(module.Gauges(), voltage=0, **nan) == []
    gauges = module.Gauges()
    assert self.render(gauges, alive=False) == []  # the voltage has no small gauge
    gauges.page_open = True
    assert [d[0] for d in self.render(gauges, alive=False)] == ["batteryVoltage"]
    self.render(gauges, mode=0)
    assert not gauges.page_open

  def test_missing_values_leave_no_gap(self):
    assert [d[0] for d in self.render(module.Gauges(), gearboxOilTemp=float("nan"))] == \
      ["engineOilTemp", "coolantTemp", "relativePressure", "intakeTemp"]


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
    assert abs(info.relativePressure - .35) < .01

  def test_other_platform(self):
    info = self._run(CAR.VOLKSWAGEN_GOLF_MK7)
    assert abs(info.gearboxOilTemp - 86.) < .4
    info = self._run(CAR.VOLKSWAGEN_PASSAT_NMS)  # the same numbers mean something else there
    assert all(math.isnan(getattr(info, key)) for key in SIGNALS)
    assert math.isnan(info.relativePressure)


class TestWiperAndFogLight(OpenpilotTestCase):
  def test_lines(self):
    for wiper, fog in ((0., 1.), (1., 0.)):
      info = messaging.new_message('vehicleInfoExt').vehicleInfoExt
      values = filled({"wiper": wiper, "rearFogLight": fog}).values(100.)
      for key, value in values.items():
        setattr(info, key, value)
      assert vehicle_info_lines(info) == [("Wiper", "On" if wiper else "Off"), ("Rear fog light", "On" if fog else "Off")]
    info = messaging.new_message('vehicleInfoExt').vehicleInfoExt
    for key, value in filled({}).values(100.).items():
      setattr(info, key, value)
    assert vehicle_info_lines(info) == []  # not sent by this car
