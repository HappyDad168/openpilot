# Derived from dragonpilot 0.11.1. Non-commercial use only, see openpilot/dragonpilot/LICENSE.md
import colorsys
import math

import raylib_nb as rl

from openpilot.dragonpilot.onroad_info import indicator_color
from openpilot.system.ui.lib.application import FontWeight, gui_app
from openpilot.system.ui.lib.multilang import tr, tr_noop
from openpilot.system.ui.lib.polygon import Gradient
from openpilot.system.ui.lib.text_measure import measure_text_cached

STATUS_TEXT_Y = 360  # below the speed
STANDSTILL_TIMER_MIN = 3.  # s

RAINBOW_SAMPLES = 20
RAINBOW_REPEATS = 3
RAINBOW_ALPHA = 128
RAINBOW_SPEED = 1 / 20  # turns per meter


def draw_centered_text(text: str, x: float, y: float, size: int = 45) -> None:
  font = gui_app.font(FontWeight.MEDIUM)
  pos = rl.Vector2(x - measure_text_cached(font, text, size).x / 2, y)
  rl.draw_text_ex(font, text, rl.Vector2(pos.x + 2, pos.y + 2), size, 0, rl.BLACK)
  rl.draw_text_ex(font, text, pos, size, 0, rl.WHITE)


class RainbowPath:
  def __init__(self):
    self._offset = 0.

  def update(self, v_ego: float) -> Gradient:
    self._offset = (self._offset + max(0.01, v_ego) * RAINBOW_SPEED / gui_app.target_fps) % 1.
    stops = [i / (RAINBOW_SAMPLES - 1) for i in range(RAINBOW_SAMPLES)]
    colors = [rl.Color(*(round(255 * c) for c in colorsys.hsv_to_rgb((stop * RAINBOW_REPEATS + self._offset) % 1., 1., 1.)), RAINBOW_ALPHA)
              for stop in stops]
    return Gradient(start=(0., 1.), end=(0., 0.), colors=colors, stops=stops)


class SideIndicators:
  """Turn signals and blind spots on the sides of the border"""
  def render(self, rect: rl.Rectangle, border: int) -> None:
    from openpilot.selfdrive.ui.ui_state import ui_state
    CS = ui_state.sm['carState']
    for x, blinker, blind_spot in ((rect.x, CS.leftBlinker, CS.leftBlindspot), (rect.x + rect.width - border, CS.rightBlinker, CS.rightBlindspot)):
      if (color := indicator_color(blinker, blind_spot, rl.get_time())) is not None:
        rl.draw_rectangle(int(x), int(rect.y + 4 * border), border, int(rect.height - 8 * border), color)


def steering_paused_by_blinker() -> bool:
  """Would be steering, but lets go for the turn signal"""
  from openpilot.selfdrive.ui.ui_state import ui_state
  sm = ui_state.sm
  CS = sm['carState']
  return ui_state.dp_lat_blinker_pause and (sm['selfdriveState'].enabled or ui_state.alka_active) and not sm['carControl'].latActive and \
    CS.leftBlinker != CS.rightBlinker and not CS.standstill


class StatusText:
  """One line below the speed: steering paused, or how long the car has been standing still"""
  def __init__(self):
    self._stopped_at: float | None = None

  def text(self, now: float) -> str:
    from openpilot.selfdrive.ui.ui_state import ui_state
    if not ui_state.sm['carState'].standstill or not ui_state.received_since_started('carState'):
      self._stopped_at = None
      return tr("Turn signal: steering paused") if steering_paused_by_blinker() else ""
    if self._stopped_at is None:
      self._stopped_at = now
    stopped = now - self._stopped_at
    if not ui_state.dp_ui_standstill_timer or stopped < STANDSTILL_TIMER_MIN:
      return ""
    return tr("Stopped {}").format(f"{int(stopped) // 60}:{int(stopped) % 60:02}")

  def render(self, rect: rl.Rectangle) -> None:
    if text := self.text(rl.get_time()):
      draw_centered_text(text, rect.x + rect.width / 2, rect.y + STATUS_TEXT_Y, 60)


def usage_lines(memory_percent: int, cpu_percent: list[int], total_gb: float) -> list[str]:
  used = f" ({memory_percent / 100 * total_gb:.1f}/{total_gb:.1f} GB)" if total_gb > 0 else ""
  lines = [f"RAM {memory_percent}%{used}"]
  if cpu_percent:
    lines.append(f"CPU {round(sum(cpu_percent) / len(cpu_percent))}% (max {max(cpu_percent)}%)")
  return lines


def total_memory_gb() -> float:
  try:
    with open("/proc/meminfo") as f:
      return next(int(line.split()[1]) for line in f if line.startswith("MemTotal:")) / 1024 ** 2
  except (OSError, StopIteration, ValueError):
    return 0.


class SystemUsage:
  """Memory and processor usage at the bottom right"""
  SIZE = 40
  MARGIN = 40

  def __init__(self):
    self._total_gb = total_memory_gb()

  def render(self, rect: rl.Rectangle) -> None:
    from openpilot.selfdrive.ui.ui_state import ui_state
    if not ui_state.dp_ui_system_usage or not ui_state.sm.seen['deviceState']:
      return
    if ui_state.sm['selfdriveState'].alertSize != 0:  # alerts use the same place
      return
    ds = ui_state.sm['deviceState']
    font = gui_app.font(FontWeight.MEDIUM)
    lines = usage_lines(ds.memoryUsagePercent, list(ds.cpuUsagePercent), self._total_gb)
    for i, line in enumerate(reversed(lines)):
      x = rect.x + rect.width - self.MARGIN - measure_text_cached(font, line, self.SIZE).x
      y = rect.y + rect.height - self.MARGIN - (i + 1) * (self.SIZE + 12)
      rl.draw_text_ex(font, line, rl.Vector2(x + 2, y + 2), self.SIZE, 0, rl.BLACK)
      rl.draw_text_ex(font, line, rl.Vector2(x, y), self.SIZE, 0, rl.WHITE)


VEHICLE_INFO = (
  ("gearboxOilTemp", tr_noop("Gearbox oil"), "{:.0f}°C"),
  ("engineOilTemp", tr_noop("Engine oil"), "{:.0f}°C"),
  ("coolantTemp", tr_noop("Coolant"), "{:.0f}°C"),
  ("intakeTemp", tr_noop("Intake air"), "{:.0f}°C"),
  ("outsideTemp", tr_noop("Outside"), "{:.1f}°C"),
  ("boostPressure", tr_noop("Boost"), "{:.2f} bar"),
  ("engineOilPressure", tr_noop("Oil pressure"), "{:.1f} bar"),
  ("gear", tr_noop("Gear"), "{:.0f}"),
  ("fuelLiters", tr_noop("Fuel"), "{:.0f} L"),
  ("wiper", tr_noop("Wiper"), None),  # on or off
  ("rearFogLight", tr_noop("Rear fog light"), None),
)


def vehicle_info_lines(info) -> list[tuple[str, str]]:
  """The values that the car sends"""
  return [(tr(label), text.format(value) if text else tr("On") if value else tr("Off"))
          for key, label, text in VEHICLE_INFO if math.isfinite(value := getattr(info, key))]


class VehicleInfoText:
  """A list on the left, below the set speed"""
  SIZE = 44
  X, VALUE_X, Y = 60, 270, 300
  ROWS, COLUMN = 9, 440  # the driver monitoring icon is below the 9th

  def render(self, rect: rl.Rectangle) -> None:
    from openpilot.selfdrive.ui.ui_state import ui_state
    sm = ui_state.sm
    if ui_state.dp_ui_vehicle_info != 1 or not ui_state.received_since_started('vehicleInfoExt') or not sm.alive['vehicleInfoExt']:
      return
    if sm['selfdriveState'].alertSize not in ('none', 'small'):  # larger alerts reach up here
      return
    font = gui_app.font(FontWeight.MEDIUM)
    for i, line in enumerate(vehicle_info_lines(sm['vehicleInfoExt'])):
      for x, text in zip((self.X, self.VALUE_X), line, strict=True):
        pos = rl.Vector2(rect.x + x + i // self.ROWS * self.COLUMN, rect.y + self.Y + i % self.ROWS * (self.SIZE + 10))
        rl.draw_text_ex(font, text, rl.Vector2(pos.x + 2, pos.y + 2), self.SIZE, 0, rl.BLACK)
        rl.draw_text_ex(font, text, pos, self.SIZE, 0, rl.WHITE)
