# Derived from dragonpilot 0.11.1. Non-commercial use only, see openpilot/dragonpilot/LICENSE.md
from openpilot.cereal import log

APM_ACTIVATE_SPEED = 60 / 3.6
APM_DEACTIVATE_SPEED = 70 / 3.6


class APM:
  """Adaptive Personality Mode: aggressive at low speed, the user's personality at high speed"""
  def __init__(self):
    self.active = False

  def update(self, v_ego: float, personality):
    if v_ego < APM_ACTIVATE_SPEED:
      self.active = True
    elif v_ego > APM_DEACTIVATE_SPEED:
      self.active = False
    return log.LongitudinalPersonality.aggressive if self.active else personality
