# dp: tells the driver that the car ahead has driven off
from openpilot.common.realtime import DT_CTRL
from openpilot.selfdrive.selfdrived.events import ET, Alert, AlertSize, AlertStatus, AudibleAlert, Priority, VisualAlert

# not an event, those need a number in log.capnp that upstream may take
LEAD_DEPARTED_ALERT = Alert("Lead Car Has Moved", "", AlertStatus.normal, AlertSize.small, Priority.LOW, VisualAlert.none, AudibleAlert.prompt, 3.)
LEAD_DEPARTED_ALERT.alert_type = "leadDeparted/permanent"
LEAD_DEPARTED_ALERT.event_type = ET.PERMANENT

MAX_GAP = 12.       # m, further away it isn't the car we're waiting behind
ARM_TIME = 2.       # s, both cars have to stand still this long
STOPPED_SPEED = .5  # m/s
DEPART_DISTANCE = 2.  # m, vision alone is off by some tens of centimeters
DEPART_TIME = .3    # s


class LeadDeparture:
  """Once per stop, and only while the driver is the one who has to drive off"""
  def __init__(self):
    self._reset()

  def _reset(self):
    self._armed_time = 0.
    self._depart_time = 0.
    self._gap: float | None = None
    self._done = False

  def update(self, waiting: bool, has_lead: bool, gap: float, v_lead: float) -> bool:
    if not waiting:
      self._reset()
      return False
    if self._done or not has_lead:
      self._depart_time = 0.
      return False

    armed = self._armed_time >= ARM_TIME
    if not armed or self._gap is None:
      if gap < MAX_GAP and abs(v_lead) < STOPPED_SPEED:
        self._armed_time += DT_CTRL
        self._gap = gap if self._gap is None else self._gap + (gap - self._gap) * DT_CTRL / (ARM_TIME / 4)
      else:
        self._armed_time, self._gap = 0., None
      return False

    # it may still roll closer
    if abs(v_lead) < STOPPED_SPEED and gap < self._gap:
      self._gap += (gap - self._gap) * DT_CTRL / (ARM_TIME / 4)

    leaving = v_lead > STOPPED_SPEED and gap - self._gap > DEPART_DISTANCE
    self._depart_time = self._depart_time + DT_CTRL if leaving else 0.
    self._done = self._depart_time >= DEPART_TIME
    return self._done
