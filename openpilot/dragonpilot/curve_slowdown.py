# dp: slow down for a curve before it, to a speed at which this car can still steer through it.
# Written for this port. The approach (look at every point of the plan, build the braking up, ignore lane changes, take it easy
# between the bends of a winding road) comes from the second version of curve_speed.py in https://github.com/henryopen/openpilot,
# Copyright (c) 2018, Comma.ai, Inc., MIT license, see LICENSE. Nothing of that file's part that comes from sunnypilot is used.
import math

import numpy as np

from openpilot.cereal import log
from openpilot.common.constants import ACCELERATION_DUE_TO_GRAVITY
from openpilot.common.realtime import DT_MDL

LAT_ACCELS = (1.1, 1.3, 1.5)  # m/s^2, the choices. An MQB Kodiaq is expected to manage about 1.17

MAX_BRAKE = 1.2      # m/s^2
JERK = 1.5           # m/s^3, how fast the braking builds up and is let go
MIN_SPEED = 15 / 3.6  # m/s, never asks for less than this
BRAKE_START = 0.6    # m/s^2 of braking needed to get down to the speed in time, before it brakes at all
BRAKE_END = 0.2
NO_GAS = 0.25        # from here on it doesn't speed up anymore
START_TIME = 0.3     # s, a curve that shows up for a moment isn't one
MARGIN_TIME = 0.5    # s, reach the speed this long before the curve
NEAR_TIME = 3.0      # s
CLOSING_TIME = 2.0   # s, to speed up to what the curve allows
MAX_ROLL_HELP = 0.8  # m/s^2, from a banked road
MIN_LAT_ACCEL = 0.5  # m/s^2, on a road that leans the wrong way
FREE = 4.0           # m/s^2, above any acceleration that openpilot asks for
LANE_CHANGE_HOLD = 2.0  # s

# winding road: after two bends in a row, speed up slowly for a while
BEND = 0.7           # of the chosen lateral acceleration
BEND_TIME = 0.5      # s
BEND_WINDOW = 25.0   # s, between the ends of the two
WINDING_TIME = 8.0   # s
WINDING_ACCEL = 0.3  # m/s^2

LANE_CHANGE_STATES = (log.LaneChangeState.laneChangeStarting, log.LaneChangeState.laneChangeFinishing)


class CurveSlowdown:
  """Returns the highest acceleration that the curves ahead allow. It never asks for more than the planner does."""
  def __init__(self, lat_accel: float, dt: float = DT_MDL):
    self.lat_accel = lat_accel
    self.dt = dt
    self._time = 0.
    self._bend_time = 0.
    self._bend_ends: list[float] = []
    self.reset()

  def reset(self) -> None:
    self.braking = False
    self._over_time = 0.
    self._lane_change_time = LANE_CHANGE_HOLD
    self._limit = FREE

  def update(self, model, v_ego: float, curvature: float, roll: float, a_prev: float) -> float:
    self._time += self.dt
    lat_accel = abs(curvature * v_ego ** 2 - ACCELERATION_DUE_TO_GRAVITY * roll)  # what the car steers for now
    winding = self._winding(lat_accel)
    target = self._target(model, v_ego, curvature, roll, lat_accel)
    if self._lane_change(model.meta.laneChangeState):  # the plan's move to the side looks like a curve
      self.braking, self._over_time, target = False, 0., FREE
    target = min(target, winding)

    # build up from what the car is doing now, not from far above it
    start = min(self._limit, max(a_prev, 0.))
    if target < self._limit:
      self._limit = max(target, start - JERK * self.dt)
    else:
      self._limit = min(target, self._limit + JERK * self.dt)
    return self._limit

  def _lane_change(self, state) -> bool:
    self._lane_change_time = 0. if state in LANE_CHANGE_STATES else self._lane_change_time + self.dt
    return self._lane_change_time < LANE_CHANGE_HOLD

  def _target(self, model, v_ego: float, curvature: float, roll: float, lat_accel_now: float) -> float:
    t, x, v, yaw_rate = (np.array(a) for a in (model.position.t, model.position.x, model.velocity.x, model.orientationRate.z))
    if not len(t) or not (len(t) == len(x) == len(v) == len(yaw_rate)):
      self.braking = False
      return FREE
    k = yaw_rate / np.maximum(v, 1.)
    k[1:-1] = (k[:-2] + k[1:-1] + k[2:]) / 3
    sharpness = np.maximum(np.abs(k), 1e-5)

    # A bank toward the inside helps. Only the road under the car is known, so it counts as far as the car is in that curve already.
    # A lean to the outside counts at once.
    help_now = ACCELERATION_DUE_TO_GRAVITY * roll * np.sign(k)
    in_curve = np.clip(curvature * np.sign(k) / sharpness, 0., 1.)
    lat_accel = self.lat_accel + np.where(help_now > 0., np.minimum(help_now, MAX_ROLL_HELP) * in_curve, help_now)
    v_curve = np.maximum(np.sqrt(np.maximum(lat_accel, MIN_LAT_ACCEL) / sharpness), MIN_SPEED)

    # the braking it takes to be down to that speed at each point, less the distance that building it up costs
    distance = np.maximum(x - MARGIN_TIME * v_ego, x / 2)
    dv2 = v_ego ** 2 - v_curve ** 2
    needed = dv2 / (2 * np.maximum(distance, 2.))
    ramp = np.clip(needed, 0., MAX_BRAKE) / JERK
    needed = float((dv2 / (2 * np.maximum(distance - v_ego * ramp / 2, 2.))).max())

    self._over_time = self._over_time + self.dt if needed >= BRAKE_START else 0.
    self.braking = needed > BRAKE_END if self.braking else self._over_time >= START_TIME
    if self.braking:
      return -min(needed, MAX_BRAKE)
    if needed > NO_GAS:
      return 0.

    near = t <= NEAR_TIME
    if lat_accel_now > .8 * self.lat_accel and np.abs(k[near]).max() >= .95 * abs(curvature) and v_ego > MIN_SPEED:
      return 0.  # hold the speed in the curve
    return min(FREE, max(0., (float(v_curve[near].min()) - v_ego) / CLOSING_TIME))

  def _winding(self, lat_accel: float) -> float:
    if lat_accel > BEND * self.lat_accel:
      self._bend_time += self.dt
    elif lat_accel < BEND * self.lat_accel / 2:
      if self._bend_time >= BEND_TIME:
        self._bend_ends = [*self._bend_ends[-1:], self._time]
      self._bend_time = 0.
    if len(self._bend_ends) == 2 and self._bend_ends[1] - self._bend_ends[0] < BEND_WINDOW and self._time - self._bend_ends[1] < WINDING_TIME:
      return WINDING_ACCEL
    return FREE


def from_param(value: float | None) -> CurveSlowdown | None:
  return next((CurveSlowdown(a) for a in LAT_ACCELS if value is not None and math.isclose(a, value, abs_tol=1e-3)), None)
