# dp: tells the driver that it may be time to go, when stopped with no car ahead.
# It doesn't see the color of a traffic light. It notices that the driving model, which wanted to stay stopped, now wants to go.
# The idea comes from the green light alert of https://github.com/FrogAi/FrogPilot
from openpilot.common.realtime import DT_CTRL
from openpilot.selfdrive.selfdrived.events import ET, Alert, AlertSize, AlertStatus, AudibleAlert, Priority, VisualAlert

# not an event, those need a number in log.capnp that upstream may take
GREEN_LIGHT_ALERT = Alert("Maybe Time to Go, Check the Light", "", AlertStatus.normal, AlertSize.small, Priority.LOW, VisualAlert.none,
                          AudibleAlert.prompt, 3.)
GREEN_LIGHT_ALERT.alert_type = "maybeGreenLight/permanent"
GREEN_LIGHT_ALERT.event_type = ET.PERMANENT

LOOKAHEAD = 6.      # s, how far ahead in the model's plan to look
STAY_SPEED = 1.5    # m/s, a plan that is slower than this by then is to stay
GO_SPEED = 5.       # m/s
STOPPED_TIME = 2.   # s
STAY_TIME = 1.      # s, the model has to want to stay for this long first
GO_TIME = .35       # s
LEAD_DISTANCE = 20.  # m, a car this close is what we're waiting for, not a light
LEAD_GONE_TIME = 3.  # s, the lead car alert is for this


class GreenLight:
  """Once per stop, and only while the driver is the one who has to drive off"""
  def __init__(self):
    self._reset()

  def _reset(self):
    self._stopped_time = 0.
    self._stay_time = 0.
    self._go_time = 0.
    self._no_lead_time = LEAD_GONE_TIME
    self._done = False

  def update(self, waiting: bool, has_lead: bool, planned_speed: float) -> bool:
    """planned_speed: what the model wants to drive in LOOKAHEAD seconds"""
    if not waiting:
      self._reset()
      return False
    self._stopped_time += DT_CTRL
    self._no_lead_time = 0. if has_lead else self._no_lead_time + DT_CTRL
    if self._done:
      return False

    if self._stay_time < STAY_TIME:
      self._stay_time = self._stay_time + DT_CTRL if planned_speed < STAY_SPEED else 0.
      return False
    ready = self._stopped_time >= STOPPED_TIME and self._no_lead_time >= LEAD_GONE_TIME
    self._go_time = self._go_time + DT_CTRL if ready and planned_speed >= GO_SPEED else 0.
    self._done = self._go_time >= GO_TIME
    return self._done
