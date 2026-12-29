# Derived from dragonpilot 0.11.1. Non-commercial use only, see openpilot/dragonpilot/LICENSE.md
import math

from openpilot.common.realtime import DT_MDL

SPEED_RATIO = 0.98  # start coasting just below the set speed, before cruise would brake
MAX_OVERSPEED = 10 / 3.6  # m/s, cruise brakes as usual above this
LEAD_TIME_GAP = 3.0  # s
LEAD_COOLDOWN = 0.5  # s
ACCEL_COAST_FLAT = -0.3  # m/s^2, engine braking and drag


def coast_accel(pitch: float) -> float:
  """Acceleration without gas or brake. Never positive, so that a descent can't build up speed."""
  return min(math.sin(pitch) * -5.65 + ACCEL_COAST_FLAT, 0.)


class ACM:
  """Adaptive Coasting Mode: cruise coasts back to the set speed instead of braking.

  Only the cruise target is changed. The planner still takes the lowest of cruise, lead and the
  driving model, so braking for anything on the road is never reduced."""
  def __init__(self, dt: float = DT_MDL):
    self.dt = dt
    self.active = False
    self.time_since_lead = LEAD_COOLDOWN

  def update(self, sm, a_cruise: float, v_cruise: float, controlling: bool) -> float:
    v_ego = sm['carState'].vEgo
    lead = sm['radarState'].leadOne
    if lead.present and lead.dRel < LEAD_TIME_GAP * v_ego:
      self.time_since_lead = 0.
    else:
      self.time_since_lead += self.dt

    orientation = sm['carControl'].orientationNED
    self.active = (controlling and len(orientation) == 3 and v_cruise > 0. and self.time_since_lead >= LEAD_COOLDOWN and
                   v_cruise * SPEED_RATIO < v_ego < v_cruise + MAX_OVERSPEED)
    return max(a_cruise, coast_accel(orientation[1])) if self.active else a_cruise
