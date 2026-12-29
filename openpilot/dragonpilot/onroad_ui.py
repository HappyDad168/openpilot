# Derived from dragonpilot 0.11.1. Non-commercial use only, see openpilot/dragonpilot/LICENSE.md
import colorsys

import raylib_nb as rl

from openpilot.dragonpilot.onroad_info import indicator_color
from openpilot.system.ui.lib.application import FontWeight, gui_app
from openpilot.system.ui.lib.polygon import Gradient
from openpilot.system.ui.lib.text_measure import measure_text_cached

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
