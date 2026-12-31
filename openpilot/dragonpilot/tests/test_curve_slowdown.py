"""Slowing down for curves"""
import math

import numpy as np

from opendbc.car.structs import CarParams
from openpilot.cereal import messaging
from openpilot.common.constants import ACCELERATION_DUE_TO_GRAVITY, CV
from openpilot.common.params import Params
from openpilot.common.realtime import DT_MDL
from openpilot.common.test import OpenpilotTestCase
from openpilot.dragonpilot.curve_slowdown import FREE, JERK, LAT_ACCELS, MAX_BRAKE, MIN_SPEED, WINDING_ACCEL, CurveSlowdown, from_param
from openpilot.dragonpilot.settings import OPTIONS, Context
from openpilot.dragonpilot.tests.test_batch3 import PlannerSM, lead_msg
from openpilot.selfdrive.controls.lib.longitudinal_planner import LongitudinalPlanner

T = 10. * (np.arange(33) / 32) ** 2


class Road:
  """Straight, then curves of (radius, sign, length), with transitions, and straight road between them"""
  def __init__(self, *curves, start=350., gap=60., transition=30.):
    xs, ks, self.spans, x = [0.], [0.], [], start
    for radius, sign, length in curves:
      xs += [x, x + transition, x + transition + length, x + 2 * transition + length]
      ks += [0., sign / radius, sign / radius, 0.]
      self.spans.append((x + transition, x + transition + length))
      x = xs[-1] + gap
    self.xs, self.ks, self.end = xs, ks, x + 100.

  def curvature(self, x):
    return np.interp(x, self.xs, self.ks)

  def plan(self, x, ahead):
    """What the model sees from x"""
    return self.curvature(ahead)


def planner_sm():
  sm = PlannerSM()
  for s in ('carState', 'selfdriveState', 'controlsState', 'modelV2', 'radarState', 'vehicleParameters', 'carControl'):
    sm[s] = getattr(messaging.new_message(s), s)
  sm['controlsState'].longControlState = 'pid'
  sm['modelV2'].leadsV3 = [lead_msg(200., 30., 0.)] * 2
  return sm


def drive(road, kph, lat_accel=1.1, roll=lambda x: 0., v_start=None, lane_change=None, noise=0., delay=.3, seconds=200.):
  """The real planner on a road. The model looks 10 s ahead and never slows down itself. Returns distance, speed, acceleration"""
  rng = np.random.default_rng(0)
  v = (kph if v_start is None else v_start) * CV.KPH_TO_MS
  planner = LongitudinalPlanner(CarParams(openpilotLongitudinalControl=True), init_v=v, curve_lat_accel=lat_accel)
  sm = planner_sm()
  sm['carState'].vCruise = kph
  model = sm['modelV2']
  x, a, out = 0., 0., []
  for _ in range(round(seconds / DT_MDL)):
    ahead = max(v, .5) * T
    k = road.plan(x, x + ahead) + rng.normal(0, noise, 33) / max(v, 5.)
    model.position.t, model.position.x, model.velocity.x = T.tolist(), ahead.tolist(), [max(v, .5)] * 33
    model.orientationRate.z = (k * max(v, .5)).tolist()
    model.action.desiredAcceleration = 2.
    model.meta.laneChangeState = lane_change(x) if lane_change else 'off'
    sm['carState'].vEgo, sm['carState'].aEgo = v, a
    sm['controlsState'].curvature = float(road.curvature(x))
    sm['vehicleParameters'].roll = float(roll(x))
    planner.update(sm)
    a += (float(planner.output_a_target) - a) * DT_MDL / delay
    v = max(0., v + a * DT_MDL)
    x += v * DT_MDL
    out.append((x, v, planner.output_a_target))
    if x > road.end:
      break
  return np.array(out).T


def in_curve(road, x, i=0):
  return (x > road.spans[i][0]) & (x < road.spans[i][1])


class TestCurveSlowdown(OpenpilotTestCase):
  def test_param(self):
    assert Params().get("dp_lon_curve_lat_accel", return_default=True) == 1.1
    option = OPTIONS["dp_lon_curve_lat_accel"]
    assert option.values == (0., 1.1, 1.3, 1.5)
    assert [option.text(v, Context()) for v in option.values] == ["Off", "1.1", "1.3", "1.5"]
    assert not option.available(Context()) and option.available(Context(has_longitudinal_control=True))
    for value in (None, 0., -1., 1.7, 50., math.nan):
      assert from_param(value) is None
    for value in LAT_ACCELS:
      Params().put("dp_lon_curve_lat_accel", value, block=True)
      slowdown = from_param(Params().get("dp_lon_curve_lat_accel"))
      assert slowdown is not None and slowdown.lat_accel == value

  def test_off(self):
    CP = CarParams(openpilotLongitudinalControl=True)
    assert LongitudinalPlanner(CP).curve_slowdown is None
    assert LongitudinalPlanner(CarParams(openpilotLongitudinalControl=False), curve_lat_accel=1.1).curve_slowdown is None

  def test_speed_in_curve(self):
    for lat_accel in LAT_ACCELS:
      for radius, kph in ((30, 40), (50, 50), (100, 60), (200, 80), (300, 90), (300, 110), (500, 110)):
        for sign in (1, -1):
          road = Road((radius, sign, max(80., radius)))
          x, v, a = drive(road, kph, lat_accel)
          expected = max(math.sqrt(lat_accel * radius), MIN_SPEED)
          inside = v[in_curve(road, x)]
          with self.subTest(lat_accel=lat_accel, radius=radius, kph=kph, sign=sign):
            assert inside.max() < expected * 1.05
            assert inside.min() > expected * .85
            assert a.min() > -MAX_BRAKE - .01
            assert np.abs(np.diff(a)).max() < JERK * DT_MDL + .05  # nothing sudden
            assert v[-1] > inside.min() + 1.  # speeds up again

  def test_nothing_to_slow_down_for(self):
    for road, kph in ((Road(), 110), (Road((2000, 1, 500)), 110), (Road((300, 1, 200)), 50)):
      _, v, _ = drive(road, kph, noise=.002)
      assert v.min() * 3.6 > kph - 1.5

  def test_starts_from_standstill(self):
    road = Road((40, 1, 60), start=60.)
    with_curve, without = (drive(road, 60, lat, v_start=0., seconds=5.) for lat in (1.1, 0.))
    assert with_curve[1][60] > .9 * without[1][60]  # 3 s

  def test_never_raises(self):
    slowdown = CurveSlowdown(1.1)
    model = messaging.new_message('modelV2').modelV2
    assert slowdown.update(model, 20., 0., 0., 0.) == FREE  # an empty plan

  def test_lane_change(self):
    # 3.5 m to the side in 5 s looks like two bends in a row
    v = 100 / 3.6
    amplitude = 3.5 * 2 * math.pi / 5 ** 2
    class LaneChange(Road):
      def curvature(self, x):
        s = (np.asarray(x) - 350.) / (5 * v)
        return np.where((s > 0) & (s < 1), amplitude * np.sin(2 * np.pi * s) / v ** 2, 0.) * 1.5

      def plan(self, x, ahead):  # the model only plans it once the lane change has started
        return self.curvature(ahead) if x > 345. else np.zeros(33)
    road = LaneChange()
    def state(x):
      return 'laneChangeStarting' if 345. < x < 350. + 5 * v else 'off'
    _, speed, _ = drive(road, 100, lane_change=state)
    assert speed.min() * 3.6 > 99.
    _, speed, _ = drive(road, 100)  # the test would notice
    assert speed.min() * 3.6 < 97.

  def test_banked_road(self):
    bank = .05
    road = Road((400, 1, 400))
    # the lateral acceleration that the car has to steer for is v^2 * k - g * roll
    speeds = {}
    for name, r in (("inside", bank), ("flat", 0.), ("outside", -.02)):
      x, v, _ = drive(road, 100, roll=lambda x, r=r: r * float(road.curvature(x)) * 400)
      late = v[in_curve(road, x)][-60:].mean()
      speeds[name] = late
      assert late ** 2 / 400 - ACCELERATION_DUE_TO_GRAVITY * r < 1.1 * 1.05
    assert speeds["inside"] > speeds["flat"] + 1. > speeds["outside"] + 1.

  def test_winding_road(self):
    road = Road((60, 1, 60), (60, -1, 60), gap=100.)
    x, _, a = drive(road, 70)
    after_first, after_second = ((x > road.spans[i][1] + 45.) & (x < road.spans[i][1] + 70.) for i in (0, 1))
    assert a[after_first].max() > WINDING_ACCEL + .1
    assert a[after_second].max() < WINDING_ACCEL + .01

  def test_other_braking_is_kept(self):
    braking = []
    for lat_accel in (0., 1.1):
      planner = LongitudinalPlanner(CarParams(openpilotLongitudinalControl=True), init_v=20., curve_lat_accel=lat_accel)
      sm = planner_sm()
      sm['carState'].vCruise, sm['carState'].vEgo = 80., 20.
      model = sm['modelV2']
      model.position.t, model.position.x, model.velocity.x = T.tolist(), (20. * T).tolist(), [20.] * 33
      model.orientationRate.z = [.1] * 33
      model.action.desiredAcceleration, model.action.shouldStop = -2.5, True
      for _ in range(40):
        planner.update(sm)
      braking.append(planner.output_a_target)
      assert planner.output_should_stop
      # the driver takes over with the gas, and it starts from scratch after that
      sm['controlsState'].longControlState = 'off'
      sm['carState'].aEgo = 1.
      planner.update(sm)
      if planner.curve_slowdown is not None:
        assert not planner.curve_slowdown.braking and planner.curve_slowdown._limit == FREE
    assert braking[0] == braking[1] < -2.3
