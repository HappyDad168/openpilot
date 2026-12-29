# dp: round gauges for the values in vehicle_info.py. Small ones beside the road, a tap opens a page with all of them
import math
from typing import NamedTuple

import raylib_nb as rl

from openpilot.system.ui.lib.application import FontWeight, MousePos, gui_app
from openpilot.system.ui.lib.multilang import tr, tr_noop
from openpilot.system.ui.lib.text_measure import measure_text_cached

START_ANGLE, SWEEP = 135., 270.  # degrees, clockwise from the right
NEEDLE_TIME = .3  # s, the values come twice per second

WHITE = rl.Color(255, 255, 255, 255)
DIM = rl.Color(255, 255, 255, 130)
RED = rl.Color(214, 48, 49, 255)
LABEL = rl.Color(90, 200, 220, 255)
HUB = rl.Color(120, 130, 145, 255)
DIAL_BACKGROUND = rl.Color(0, 0, 0, 150)
PAGE_BACKGROUND = rl.Color(8, 9, 11, 255)

SMALL_RADIUS = 108
SMALL_X = 160  # from the edges
SMALL_Y = (366, 635)  # between the set speed and the driver monitoring icon
PAGE_RADIUS = 190
PAGE_COLUMNS = 4


class Gauge(NamedTuple):
  key: str
  label: str
  unit: str
  low: float
  high: float
  step: float
  red: float | None = None  # from here on it's red. our own choice, not from the manufacturer
  text: str = "{:.0f}"


# the first ones that the car sends are the small gauges
GAUGES = (
  Gauge("gearboxOilTemp", tr_noop("Gearbox oil"), "°C", 0, 140, 20, 120),
  Gauge("engineOilTemp", tr_noop("Engine oil"), "°C", 0, 150, 30, 130),
  Gauge("coolantTemp", tr_noop("Coolant"), "°C", 0, 120, 20, 105),
  Gauge("boostPressure", tr_noop("Boost"), "bar", 0, 3, .5, 2.5, "{:.2f}"),
  Gauge("engineOilPressure", tr_noop("Oil pressure"), "bar", 0, 10, 2, None, "{:.1f}"),
  Gauge("intakeTemp", tr_noop("Intake air"), "°C", 0, 80, 20, 70),
  Gauge("batteryVoltage", tr_noop("Battery"), "V", 10, 16, 1, 15, "{:.1f}"),
  Gauge("fuelLiters", tr_noop("Fuel"), "L", 0, 70, 10),
)


def needle_angle(gauge: Gauge, value: float) -> float:
  """radians, stops at the ends of the scale"""
  share = (min(max(value, gauge.low), gauge.high) - gauge.low) / (gauge.high - gauge.low)
  return math.radians(START_ANGLE + SWEEP * share)


def small_centers(rect: rl.Rectangle) -> list[tuple[float, float]]:
  return [(x, rect.y + y) for x in (rect.x + SMALL_X, rect.x + rect.width - SMALL_X) for y in SMALL_Y]


def _on_circle(x: float, y: float, r: float, angle: float) -> rl.Vector2:
  return rl.Vector2(x + r * math.cos(angle), y + r * math.sin(angle))


def _text(text: str, x: float, y: float, size: int, color: rl.Color, weight: FontWeight = FontWeight.MEDIUM) -> None:
  font = gui_app.font(weight)
  rl.draw_text_ex(font, text, rl.Vector2(x - measure_text_cached(font, text, size).x / 2, y), size, 0, color)


def draw_gauge(gauge: Gauge, value: float, needle: float, x: float, y: float, r: float, small: bool) -> None:
  if small:
    rl.draw_circle(int(x), int(y), r * 1.08, DIAL_BACKGROUND)

  segments = 24 if small else 48
  thickness = max(4., r * .045)
  for i in range(segments):
    v0, v1 = (gauge.low + (gauge.high - gauge.low) * j / segments for j in (i, i + 1))
    red = gauge.red is not None and v1 > gauge.red + 1e-6
    rl.draw_line_ex(_on_circle(x, y, r, needle_angle(gauge, v0)), _on_circle(x, y, r, needle_angle(gauge, v1)),
                    thickness * (2.2 if red else 1.), RED if red else WHITE)

  for i in range(round((gauge.high - gauge.low) / gauge.step) + 1):
    v = gauge.low + gauge.step * i
    angle = needle_angle(gauge, v)
    rl.draw_line_ex(_on_circle(x, y, r * .86, angle), _on_circle(x, y, r * .98, angle), max(3., thickness * .7), WHITE)
    if not small:
      p = _on_circle(x, y, r * .68, angle)
      _text(f"{v:g}", p.x, p.y - r * .085, int(r * .17), DIM)

  color = RED if gauge.red is not None and value >= gauge.red else WHITE
  angle = needle_angle(gauge, needle)
  rl.draw_line_ex(_on_circle(x, y, -r * .18, angle), _on_circle(x, y, r * .82, angle), max(5., r * .05), color)
  rl.draw_circle(int(x), int(y), r * .09, HUB)
  _text(gauge.text.format(value), x, y + r * .36, int(r * .34), color, FontWeight.BOLD)
  _text(gauge.unit, x, y + r * .70, int(max(24, r * .18)), DIM)
  _text(tr(gauge.label), x, y + r * (1.06 if small else 1.10), int(max(34, r * .22)), LABEL)


class Gauges:
  def __init__(self):
    self._needles: dict[str, float] = {}
    self._small_rects: list[rl.Rectangle] = []
    self.page_open = False

  @staticmethod
  def _values() -> list[tuple[Gauge, float]]:
    """What there is to show, nothing while the option is off"""
    from openpilot.selfdrive.ui.ui_state import ui_state
    sm = ui_state.sm
    if ui_state.dp_ui_vehicle_info != 2:
      return []
    values = {}
    if ui_state.received_since_started('vehicleInfoExt') and sm.alive['vehicleInfoExt']:
      values = {g.key: getattr(sm['vehicleInfoExt'], g.key) for g in GAUGES if g.key != "batteryVoltage"}
    if ui_state.received_since_started('peripheralState') and sm.alive['peripheralState'] and sm['peripheralState'].voltage > 0:
      values["batteryVoltage"] = sm['peripheralState'].voltage / 1000.  # measured by the device itself
    return [(g, values[g.key]) for g in GAUGES if math.isfinite(values.get(g.key, math.nan))]

  def _needle(self, gauge: Gauge, value: float) -> float:
    last = self._needles.get(gauge.key, value)
    share = min(1., rl.get_frame_time() / NEEDLE_TIME)
    self._needles[gauge.key] = last + (value - last) * share
    return self._needles[gauge.key]

  def render(self, rect: rl.Rectangle, hide_small: bool = False) -> None:
    from openpilot.selfdrive.ui.ui_state import ui_state
    self._small_rects = []
    values = self._values()
    alert_size = ui_state.sm['selfdriveState'].alertSize
    if not values or alert_size != 'none':  # an alert brings the road back
      self.page_open = False

    if self.page_open:
      self._render_page(rect, values)
    elif not hide_small and alert_size in ('none', 'small'):
      for (gauge, value), (x, y) in zip(values, small_centers(rect), strict=False):
        draw_gauge(gauge, value, self._needle(gauge, value), x, y, SMALL_RADIUS, True)
        self._small_rects.append(rl.Rectangle(x - SMALL_RADIUS, y - SMALL_RADIUS, 2 * SMALL_RADIUS, 2 * SMALL_RADIUS + 45))

  def _render_page(self, rect: rl.Rectangle, values: list[tuple[Gauge, float]]) -> None:
    rl.draw_rectangle_rec(rect, PAGE_BACKGROUND)
    rows = math.ceil(len(values) / PAGE_COLUMNS)
    width, height = rect.width / PAGE_COLUMNS, rect.height / 2
    top = rect.y + (rect.height - rows * height) / 2
    radius = min(PAGE_RADIUS, width * .42)
    for i, (gauge, value) in enumerate(values):
      x, y = rect.x + (i % PAGE_COLUMNS + .5) * width, top + (i // PAGE_COLUMNS + .5) * height - radius * .17
      draw_gauge(gauge, value, self._needle(gauge, value), x, y, radius, False)

  def handle_press(self, pos: MousePos) -> bool:
    """Whether the tap was for the gauges"""
    if self.page_open:
      self.page_open = False
      return True
    if any(rl.check_collision_point_rec(rl.Vector2(pos.x, pos.y), r) for r in self._small_rects):
      self.page_open = True
      return True
    return False
