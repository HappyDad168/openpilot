# dp: lets go of the steering while the driver turns at low speed with the turn signal on
from openpilot.common.constants import CV
from openpilot.common.realtime import DT_CTRL

RESUME_DELAY = 1.  # s without the turn signal before steering again


class BlinkerPause:
  """Only ever takes steering away. Once paused it stays paused until the turn signal is off, so that speeding up
  in the middle of a turn doesn't bring the steering back."""
  def __init__(self, below_kph: float):
    self._below = below_kph * CV.KPH_TO_MS  # 0 is off
    self._frames_left = 0

  @property
  def paused(self) -> bool:
    return self._frames_left > 0

  def update(self, left_blinker: bool, right_blinker: bool, v_ego: float, lane_changing: bool) -> bool:
    one_blinker = left_blinker != right_blinker  # both are the hazard lights
    # a lane change that openpilot is in the middle of is finished, whatever the speed
    if one_blinker and (self.paused or (v_ego < self._below and not lane_changing)):
      self._frames_left = round(RESUME_DELAY / DT_CTRL)
    elif self.paused:
      self._frames_left -= 1
    return self.paused
