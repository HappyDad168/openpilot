# dp: the shapes and scales of the gauges. gauges.py draws the moving parts, and draw_gauge_faces.py made the pictures behind them
import math
from typing import NamedTuple

PAGE_RADIUS, SMALL_RADIUS = 218, 117

RPM_MAX, RPM_RED = 8000., 6500.  # the red part starts at the car's own limit, this one is only for when it isn't known
RPM_TICK = 200.
RPM_TICKS = (150, 188)  # radius from and to
TANK_CAPACITY = 58.  # L, 2021 Kodiaq. only for when the car doesn't say


class Dial(NamedTuple):
  low: float
  high: float
  start: float  # degrees, clockwise from the right
  end: float
  radius: float  # of the scale and the needle's tip
  pivot: float = 0.  # below the center of the dial

  def degrees(self, value: float) -> float:
    """stops at the ends of the scale"""
    return self.start + (self.end - self.start) * (min(max(value, self.low), self.high) - self.low) / (self.high - self.low)

  def point(self, radius: float, degrees: float) -> tuple[float, float]:
    """from the center of the dial"""
    return radius * math.cos(math.radians(degrees)), self.pivot + radius * math.sin(math.radians(degrees))


class Temperature(NamedTuple):
  low: float
  high: float
  step: float  # between the numbers
  blue: float | None  # cold up to here
  red: float  # hot from here on. these ranges are our own choice, not from the manufacturer


TEMPERATURES = {
  "gearboxOilTemp": Temperature(40, 140, 20, 60, 120),
  "engineOilTemp": Temperature(50, 150, 25, 70, 130),
  "coolantTemp": Temperature(50, 130, 20, 70, 105),
  "intakeTemp": Temperature(0, 80, 20, None, 70),
}

# in bar, 0 is the air pressure outside
BOOST_DIAL = Dial(-1, 2, 90, 360, 188)
SMALL_BOOST_DIAL = Dial(-1, 2, 200, 340, 93, -5)
RPM_DIAL = Dial(0, RPM_MAX, 146, 395, RPM_TICKS[1])
FUEL_DIAL = Dial(0, 1, 215, 325, 186, 42)  # share of a full tank


def temperature_dial(key: str, small: bool) -> Dial:
  t = TEMPERATURES[key]
  return Dial(t.low, t.high, 200, 340, 93, -5) if small else Dial(t.low, t.high, 212, 328, 137, 54)
