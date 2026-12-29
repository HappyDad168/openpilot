# dp: always-on lane keeping (ALKA), lateral control while openpilot isn't engaged.
# Reimplementation for openpilot 1.0 of the dragonpilot feature. Non-commercial use only, see openpilot/dragonpilot/LICENSE.md
from openpilot.common.realtime import DT_CTRL
from openpilot.selfdrive.selfdrived.events import ET

SOFT_DISABLE_TIME = 3.  # seconds, like openpilot
START_DELAY = 0.5  # the panda gets the heartbeat at 10 Hz, only steer once it has it
PANDA_MISMATCH_TIME = 0.5
PANDA_MISMATCH_MIN_SPEED = 1.  # m/s
BRAKE_RESUME_DELAY = 0.5  # seconds, after the brake is released


class AlkaState:
  def __init__(self, supported: bool, pause_on_brake: bool = False):
    self.supported = supported
    self.pause_on_brake = pause_on_brake
    self._brake_frames = 0
    self.enabled = False  # goes to the panda and driver monitoring
    self.active = False   # allowed to steer
    self.soft_disable_timer = 0
    self.alert_types: list[str] = []
    self._enabled_frames = 0
    self._mismatch_frames = 0
    self._dm_red = False
    self._locked_out = False

  def _disable(self):
    self.enabled = False
    self.soft_disable_timer = 0

  def update(self, events, main_on: bool, gear_ok: bool, parking_brake: bool, dm_red: bool, driver_input: bool,
             panda_lateral_allowed: bool, v_ego: float, braking: bool = False) -> bool:
    """Returns True if the panda disagrees with us, so that the caller can raise the matching event."""
    self.alert_types = []
    mismatch = False
    was_enabled = self.enabled

    # the main switch is how the driver turns ALKA off, and how it's re-armed
    if not main_on:
      self._locked_out = False
      self._dm_red = False

    if self.enabled:
      # on the final driver monitoring alert keep steering with the alarm on, until the driver responds
      self._dm_red |= dm_red

      if self.active and not panda_lateral_allowed and v_ego > PANDA_MISMATCH_MIN_SPEED:
        self._mismatch_frames += 1
      else:
        self._mismatch_frames = 0

      if not main_on or not gear_ok or parking_brake:
        self._disable()
      elif self._dm_red and driver_input:
        self._locked_out = True
        self._disable()
      elif self._mismatch_frames * DT_CTRL > PANDA_MISMATCH_TIME:
        mismatch = True
        self._locked_out = True
        self.alert_types.append(ET.IMMEDIATE_DISABLE)
        self._disable()
      elif events.contains(ET.IMMEDIATE_DISABLE):
        self.alert_types.append(ET.IMMEDIATE_DISABLE)
        self._disable()
      elif events.contains(ET.SOFT_DISABLE):
        if self.soft_disable_timer == 0:
          self.soft_disable_timer = int(SOFT_DISABLE_TIME / DT_CTRL)
        self.soft_disable_timer -= 1
        self.alert_types.append(ET.SOFT_DISABLE)
        if self.soft_disable_timer <= 0:
          self._disable()
      else:
        self.soft_disable_timer = 0

    elif self.supported and main_on and gear_ok and not parking_brake and not self._locked_out and \
         not events.contains(ET.IMMEDIATE_DISABLE) and not events.contains(ET.SOFT_DISABLE) and not events.contains(ET.NO_ENTRY):
      self.enabled = True

    if not self.enabled or not was_enabled:
      self._enabled_frames = 0
      self._mismatch_frames = 0
    self._enabled_frames += int(self.enabled)
    # only a pause: the panda and driver monitoring still see it as enabled
    if self.pause_on_brake and braking:
      self._brake_frames = round(BRAKE_RESUME_DELAY / DT_CTRL)
    elif self._brake_frames > 0:
      self._brake_frames -= 1
    self.active = self.enabled and self._enabled_frames * DT_CTRL >= START_DELAY and self._brake_frames == 0
    if self.active:
      self.alert_types.append(ET.WARNING)
    return mismatch
