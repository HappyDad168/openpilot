# dp: round gauges for the values in vehicle_info.py. Small ones beside the road, a tap opens a page with all of them
import math
import time
from collections.abc import Callable
from typing import Any, NamedTuple

import numpy as np
import raylib_nb as rl

from openpilot.dragonpilot.gauge_dials import (BOOST_DIAL, FUEL_DIAL, RPM_DIAL, RPM_MAX, RPM_RED, RPM_TICK, RPM_TICKS, SMALL_BOOST_DIAL,
                                               SMALL_RADIUS, TANK_CAPACITY, TEMPERATURES, Dial, temperature_dial)
from openpilot.dragonpilot.voltage_history import DURATION, voltage_history
from openpilot.system.ui.lib.application import FontWeight, MousePos, gui_app
from openpilot.system.ui.lib.polygon import draw_polygon
from openpilot.system.ui.lib.text_measure import measure_text_cached

WHITE = rl.Color(255, 255, 255, 255)
PALE = rl.Color(225, 226, 230, 255)
DIM = rl.Color(255, 255, 255, 130)
GRID = rl.Color(255, 255, 255, 45)
HOT_TEXT = rl.Color(255, 75, 70, 255)
RED_ZONE = rl.Color(185, 30, 35, 255)
CHART_RED = rl.Color(214, 48, 49, 90)
CHART_LINE = rl.Color(90, 200, 220, 255)
NEON = rl.Color(70, 205, 255, 255)
ICE = rl.Color(170, 230, 255, 255)
RED_NEEDLE = rl.Color(240, 50, 30, 255)
BOOST_NEEDLE = rl.Color(255, 35, 60, 255)
ORANGE_NEEDLE = rl.Color(255, 80, 35, 255)
ORANGE = rl.Color(255, 150, 30, 255)
LAMP_OFF = rl.Color(90, 55, 20, 255)
PAGE_BACKGROUND = rl.Color(8, 9, 11, 255)

SMALL_X = 160  # from the edges
SMALL_Y = (372, 630)  # between the set speed and the driver monitoring icon
PAGE_COLUMNS = 4

VOLTAGE_RANGE = (10., 16.)
VOLTAGE_RED = 15.


class Reading(NamedTuple):
  value: float
  needle: float
  info: Any  # the whole message


# *** drawing ***

def _text(text: str, x: float, y: float, size: int, color: rl.Color, weight: FontWeight = FontWeight.BOLD) -> None:
  """centered on x, y"""
  font = gui_app.font(weight)
  box = measure_text_cached(font, text, size)
  rl.draw_text_ex(font, text, rl.Vector2(x - box.x / 2, y - box.y / 2), size, 0, color)


def _text_row(x: float, y: float, gap: float, *parts: tuple[str, int, rl.Color, FontWeight]) -> None:
  """a value and its unit, centered together, on one baseline"""
  boxes = [measure_text_cached(gui_app.font(weight), text, size) for text, size, _, weight in parts]
  x -= (sum(b.x for b in boxes) + gap * (len(boxes) - 1)) / 2
  for (text, size, color, weight), box in zip(parts, boxes, strict=True):
    rl.draw_text_ex(gui_app.font(weight), text, rl.Vector2(x, y - boxes[0].y / 2 + (boxes[0].y - box.y) * .8), size, 0, color)
    x += box.x + gap


def _picture(name: str) -> rl.Texture:
  return gui_app.texture(f"dp_gauges/{name}.png")


def _draw_picture(name: str, x: float, y: float) -> None:
  picture = _picture(name)
  rl.draw_texture_ex(picture, rl.Vector2(round(x - picture.width / 2), round(y - picture.height / 2)), 0, 1, WHITE)


def _circle(x: float, y: float, r: float, color: rl.Color) -> None:
  rl.draw_circle_v(rl.Vector2(x, y), r, color)


def _needle(dial: Dial, value: float, x: float, y: float, width: float, tip: float, color: rl.Color, length: float = 0., tail: float = 0.) -> None:
  angle = math.radians(dial.degrees(value))
  along, across = np.array([math.cos(angle), math.sin(angle)]), np.array([-math.sin(angle), math.cos(angle)])
  pivot = np.array([x, y + dial.pivot])
  shape = [(0., width), (length or dial.radius + 3., tip)]
  if tail:
    shape.insert(0, (-tail, tip))
  points = [pivot + a * along + w / 2 * across for a, w in shape] + [pivot + a * along - w / 2 * across for a, w in reversed(shape)]
  draw_polygon(rl.Rectangle(), np.array(points), color)


# *** gauges. x and y are the center ***

def draw_small_temperature(key: str, r: Reading, x: float, y: float) -> None:
  dial = temperature_dial(key, True)
  _draw_picture(f"small_{key}", x, y)
  _needle(dial, r.needle, x, y, 10, 4, RED_NEEDLE)
  _circle(x, y + dial.pivot, 12, rl.Color(48, 48, 52, 255))
  _text(f"{r.value:.0f}", x, y + 36, 48, HOT_TEXT if r.value >= TEMPERATURES[key].red else WHITE)


def draw_temperature(key: str, r: Reading, x: float, y: float) -> None:
  t, dial = TEMPERATURES[key], temperature_dial(key, False)
  _draw_picture(f"page_{key}", x, y)
  _text("°C", x, y - 165, 30, DIM, FontWeight.MEDIUM)
  for i in range(round((t.high - t.low) / t.step) + 1):
    value = t.low + i * t.step
    if value in (t.low, t.high):
      px, py = dial.point(133, dial.degrees(value))
      px, py = px + (6 if value == t.high else -6), py + 38
    else:
      px, py = dial.point(168, dial.degrees(value))
    _text(f"{value:g}", x + px, y + py, 38, PALE)
  _needle(dial, r.needle, x, y, 18, 6, RED_NEEDLE)
  _circle(x, y + dial.pivot, 31, rl.Color(48, 48, 52, 255))
  _circle(x, y + dial.pivot, 27, rl.Color(36, 36, 40, 255))

  # the icon and the value, centered together
  text, size, gap = f"{r.value:.0f}", 58, 14
  icon, box = _picture(f"icon_{key}"), measure_text_cached(gui_app.font(FontWeight.BOLD), text, 58)
  left = x - (icon.width + gap + box.x) / 2
  _draw_picture(f"icon_{key}", left + icon.width / 2, y + 131)
  _text(text, left + icon.width + gap + box.x / 2, y + 131, size, HOT_TEXT if r.value >= t.red else WHITE)


def _has_vacuum(info: Any) -> bool:
  return math.isfinite(info.intakeVacuum)


def _signed(value: float, digits: int) -> str:
  return f"{round(value, digits) + 0.:.{digits}f}"  # no "-0.0"


def draw_small_boost(key: str, r: Reading, x: float, y: float) -> None:
  _draw_picture("small_relativePressure_vacuum" if _has_vacuum(r.info) else "small_relativePressure", x, y)
  _needle(SMALL_BOOST_DIAL, r.needle, x, y, 10, 4, BOOST_NEEDLE)
  _circle(x, y + SMALL_BOOST_DIAL.pivot, 12, rl.Color(48, 48, 52, 255))
  _text(_signed(r.value, 1), x, y + 36, 48, WHITE)


def draw_boost(key: str, r: Reading, x: float, y: float) -> None:
  _draw_picture("page_relativePressure_vacuum" if _has_vacuum(r.info) else "page_relativePressure", x, y)
  for value, dx, dy in ((-1., 0, 4), (-.5, 0, 0), (0., -6, -26), (.5, 0, 0), (1., 0, 0), (1.5, 0, 0), (2., 10, 0)):
    if value >= 0. or _has_vacuum(r.info):
      px, py = BOOST_DIAL.point(132, BOOST_DIAL.degrees(value))
      _text(f"{value:g}", x + px + dx, y + py + dy, 34 if value < 0. else 44, NEON if value > 1. else ICE)
  _text("BOOST", x + 94, y + 60, 44, NEON)
  _text_row(x + 94, y + 112, 6, (_signed(r.value, 2), 52, WHITE, FontWeight.BOLD), ("bar", 28, DIM, FontWeight.MEDIUM))
  _needle(BOOST_DIAL, r.needle, x, y, 20, 7, BOOST_NEEDLE, length=182)
  _circle(x, y, 28, rl.Color(22, 23, 27, 255))
  _circle(x, y, 21, rl.Color(9, 10, 12, 255))


def rpm_red(limit: float) -> float:
  """where the red part starts"""
  return limit if 4000. <= limit <= RPM_MAX else RPM_RED


def draw_rpm(key: str, r: Reading, x: float, y: float) -> None:
  _draw_picture("page_engineRpm", x, y)
  red = rpm_red(r.info.engineRpmLimit)
  for i in range(int(red // RPM_TICK), round(RPM_MAX / RPM_TICK)):  # between the marks
    start, end = RPM_DIAL.degrees(max(i * RPM_TICK, red)), RPM_DIAL.degrees((i + 1) * RPM_TICK)
    start += 1.7 if i % 5 == 0 and red <= i * RPM_TICK else .8
    end -= 1.7 if i % 5 == 4 else .8
    if end > start:
      rl.draw_ring(rl.Vector2(x, y), RPM_TICKS[0] + 12, RPM_TICKS[1], start, end, 2, RED_ZONE)
  for i in range(1, 9):
    px, py = RPM_DIAL.point(121, RPM_DIAL.degrees(i * 1000))
    _text(str(i), x + px, y + py, 48, PALE)
  _text("RPM ×1000", x, y + 81, 30, PALE, FontWeight.MEDIUM)
  _text(f"{round(r.value / 50) * 50}", x, y + 139, 62, HOT_TEXT if r.value >= red else WHITE)
  _needle(RPM_DIAL, r.needle, x, y, 20, 4, ORANGE_NEEDLE, length=155, tail=60)
  for radius, shade in ((35, 95), (33, 150), (26, 172), (17, 190), (8, 205)):
    _circle(x, y, radius, rl.Color(shade, shade, shade + 3, 255))


def draw_fuel(key: str, r: Reading, x: float, y: float) -> None:
  _draw_picture("page_fuelLiters", x, y)
  capacity = r.info.tankCapacity if math.isfinite(r.info.tankCapacity) else TANK_CAPACITY
  _text("E", x - 122, y + 2, 54, ORANGE)
  _text("F", x + 122, y + 2, 54, PALE)
  if r.info.lowFuel == 1.:
    _circle(x - 118, y + 61, 24, rl.Color(255, 150, 30, 80))
  _circle(x - 118, y + 61, 14, ORANGE if r.info.lowFuel == 1. else LAMP_OFF)
  _text_row(x, y + 140, 8, (f"{r.value:.0f}", 64, WHITE, FontWeight.BOLD), ("L", 34, DIM, FontWeight.MEDIUM))
  _needle(FUEL_DIAL, r.needle / capacity, x, y, 11, 9, ORANGE, length=149)
  _circle(x, y + FUEL_DIAL.pivot, 17, ORANGE)


def draw_voltage(key: str, r: Reading, x: float, y: float) -> None:
  left, right, top, bottom = round(x - 150), round(x + 205), round(y - 205), round(y + 168)
  low, high = VOLTAGE_RANGE

  def y_of(volts):
    return bottom - (np.clip(volts, low, high) - low) / (high - low) * (bottom - top)

  rl.draw_rectangle_rec(rl.Rectangle(left, top, right - left, float(y_of(VOLTAGE_RED)) - top), CHART_RED)
  for volts in (10, 12, 14, 16):
    row = float(y_of(volts))
    rl.draw_rectangle(left, round(row) - 1, right - left, 2, GRID)
    _text(str(volts), left - 32, row, 30, DIM, FontWeight.MEDIUM)
  for minutes in range(6):
    column = right - minutes * (right - left) / 5
    rl.draw_rectangle(round(column) - 1, top, 2, bottom - top, GRID)
    if minutes in (0, 1, 2, 3):
      _text(f"-{minutes}" if minutes else "0", column, bottom + 25, 30, DIM, FontWeight.MEDIUM)
  _text("-5 min", left + 28, bottom + 25, 30, DIM, FontWeight.MEDIUM)
  rl.draw_rectangle(left - 2, top, 5, bottom - top + 3, WHITE)
  rl.draw_rectangle(left - 2, bottom - 2, right - left + 2, 5, WHITE)

  for line in voltage_history.lines(time.monotonic()):
    xs, ys = right - line[:, 0] / DURATION * (right - left), y_of(line[:, 1])
    points = [rl.Vector2(px, py) for px, py in zip(xs.tolist(), ys.tolist(), strict=True)]
    rl.draw_spline_linear(points, len(points), 4, CHART_LINE)
  _circle(right, float(y_of(r.value)), 8, WHITE)

  text = f"{r.value:.1f}"
  row, center = float(y_of(11)), (left + right) / 2
  _draw_picture("icon_batteryVoltage", center - 76, row)
  _text_row(center + 52, row, 8, (text, 66, WHITE, FontWeight.BOLD), ("V", 34, DIM, FontWeight.MEDIUM))


class Gauge(NamedTuple):
  key: str
  draw: Callable[[str, Reading, float, float], None]
  draw_small: Callable[[str, Reading, float, float], None] | None = None
  needle_time: float = .3  # s


# the first ones that the car sends and that have a small version are the small gauges
GAUGES = (
  Gauge("gearboxOilTemp", draw_temperature, draw_small_temperature),
  Gauge("engineOilTemp", draw_temperature, draw_small_temperature),
  Gauge("coolantTemp", draw_temperature, draw_small_temperature),
  Gauge("relativePressure", draw_boost, draw_small_boost, .15),
  Gauge("engineRpm", draw_rpm, needle_time=.1),
  Gauge("intakeTemp", draw_temperature, draw_small_temperature),
  Gauge("batteryVoltage", draw_voltage),
  Gauge("fuelLiters", draw_fuel),
)


def small_centers(rect: rl.Rectangle) -> list[tuple[float, float]]:
  return [(x, rect.y + y) for x in (rect.x + SMALL_X, rect.x + rect.width - SMALL_X) for y in SMALL_Y]


def draw_gauge(gauge: Gauge, reading: Reading, x: float, y: float, small: bool) -> None:
  draw = gauge.draw_small if small else gauge.draw
  assert draw is not None
  draw(gauge.key, reading, x, y)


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

  def _reading(self, gauge: Gauge, value: float) -> Reading:
    from openpilot.selfdrive.ui.ui_state import ui_state
    last = self._needles.get(gauge.key, value)
    share = min(1., rl.get_frame_time() / gauge.needle_time)
    self._needles[gauge.key] = last + (value - last) * share
    return Reading(value, self._needles[gauge.key], ui_state.sm['vehicleInfoExt'])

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
      small = [v for v in values if v[0].draw_small is not None]
      for (gauge, value), (x, y) in zip(small, small_centers(rect), strict=False):
        draw_gauge(gauge, self._reading(gauge, value), x, y, True)
        self._small_rects.append(rl.Rectangle(x - SMALL_RADIUS, y - SMALL_RADIUS, 2 * SMALL_RADIUS, 2 * SMALL_RADIUS))

  def _render_page(self, rect: rl.Rectangle, values: list[tuple[Gauge, float]]) -> None:
    rl.draw_rectangle_rec(rect, PAGE_BACKGROUND)
    rows = math.ceil(len(values) / PAGE_COLUMNS)
    width, height = rect.width / PAGE_COLUMNS, rect.height / 2
    top = rect.y + (rect.height - rows * height) / 2
    for i, (gauge, value) in enumerate(values):
      x, y = rect.x + (i % PAGE_COLUMNS + .5) * width, top + (i // PAGE_COLUMNS + .5) * height
      draw_gauge(gauge, self._reading(gauge, value), x, y, False)

  def handle_press(self, pos: MousePos) -> bool:
    """Whether the tap was for the gauges"""
    if self.page_open:
      self.page_open = False
      return True
    if any(rl.check_collision_point_rec(rl.Vector2(pos.x, pos.y), r) for r in self._small_rects):
      self.page_open = True
      return True
    return False
