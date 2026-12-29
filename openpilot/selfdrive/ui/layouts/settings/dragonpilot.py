# Derived from dragonpilot 0.11.1. Non-commercial use only, see openpilot/dragonpilot/LICENSE.md
import raylib_nb as rl
from collections.abc import Callable

from openpilot.common.params import Params
from openpilot.dragonpilot.helpers import LAT_OFFSET_MAX_CM, has_bsm
from openpilot.selfdrive.ui.ui_state import ui_state
from openpilot.system.ui.lib.application import FontWeight, TextAlignment, TextAlignmentVertical
from openpilot.system.ui.lib.multilang import tr
from openpilot.system.ui.widgets import Widget
from openpilot.system.ui.widgets.button import Button, ButtonStyle
from openpilot.system.ui.widgets.label import gui_label
from openpilot.system.ui.widgets.list_view import BUTTON_HEIGHT, ITEM_TEXT_FONT_SIZE, ITEM_TEXT_VALUE_COLOR, ItemAction, ListItem, toggle_item
from openpilot.system.ui.widgets.scroller_tici import Scroller

SPIN_WIDTH = 560
SPIN_BUTTON_WIDTH = 110


class SpinAction(ItemAction):
  """- value + control backed by a list of values and a param"""
  def __init__(self, param: str, values: list, text: Callable, enabled: bool | Callable[[], bool] = True):
    super().__init__(width=SPIN_WIDTH, enabled=enabled)
    self._params = Params()
    self._param = param
    self._values = values
    self._text = text
    self._index = 0
    self._minus = self._child(Button("-", lambda: self._step(-1), font_size=70, button_style=ButtonStyle.LIST_ACTION))
    self._plus = self._child(Button("+", lambda: self._step(1), font_size=70, button_style=ButtonStyle.LIST_ACTION))
    self.refresh()

  @property
  def value(self):
    return self._values[self._index]

  def refresh(self):
    current = self._params.get(self._param, return_default=True)
    self._index = min(range(len(self._values)), key=lambda i: abs(self._values[i] - current))

  def _step(self, direction: int):
    self._index = max(0, min(len(self._values) - 1, self._index + direction))
    self._params.put(self._param, self.value)

  def set_touch_valid_callback(self, touch_callback: Callable[[], bool]) -> None:
    super().set_touch_valid_callback(touch_callback)
    self._minus.set_touch_valid_callback(touch_callback)
    self._plus.set_touch_valid_callback(touch_callback)

  def _render(self, rect: rl.Rectangle) -> bool:
    self._minus.set_enabled(self.enabled and self._index > 0)
    self._plus.set_enabled(self.enabled and self._index < len(self._values) - 1)
    y = rect.y + (rect.height - BUTTON_HEIGHT) / 2
    self._minus.render(rl.Rectangle(rect.x, y, SPIN_BUTTON_WIDTH, BUTTON_HEIGHT))
    self._plus.render(rl.Rectangle(rect.x + rect.width - SPIN_BUTTON_WIDTH, y, SPIN_BUTTON_WIDTH, BUTTON_HEIGHT))
    label_rect = rl.Rectangle(rect.x + SPIN_BUTTON_WIDTH, rect.y, rect.width - 2 * SPIN_BUTTON_WIDTH, rect.height)
    gui_label(label_rect, self._text(self.value), font_size=ITEM_TEXT_FONT_SIZE, color=ITEM_TEXT_VALUE_COLOR, font_weight=FontWeight.NORMAL,
              alignment=TextAlignment.CENTER, alignment_vertical=TextAlignmentVertical.MIDDLE)
    return False


def car_has_bsm() -> bool:
  return ui_state.CP is not None and has_bsm(ui_state.CP)


def lane_position_text(cm: int) -> str:
  if cm == 0:
    return tr("Center")
  return (tr("Left {} cm") if cm > 0 else tr("Right {} cm")).format(abs(cm))


class DragonpilotLayout(Widget):
  def __init__(self):
    super().__init__()
    self._params = Params()

    self._lca_speed = SpinAction("dp_lat_lca_speed", list(range(0, 65, 5)),
                                 lambda v: tr("Off") if v == 0 else f"{round(v * 1.609344)} km/h" if ui_state.is_metric else f"{v} mph",
                                 enabled=ui_state.is_offroad)
    self._lca_auto = SpinAction("dp_lat_lca_auto_sec", [i / 2 for i in range(11)],
                                lambda v: tr("Off") if v == 0 or not car_has_bsm() else tr("{} sec").format(v),
                                enabled=lambda: ui_state.is_offroad() and self._lca_speed.value > 0 and car_has_bsm())
    self._lat_offset = SpinAction("dp_lat_offset_cm", list(range(-LAT_OFFSET_MAX_CM, LAT_OFFSET_MAX_CM + 1)), lane_position_text,
                                  enabled=ui_state.is_offroad)
    self._display_mode = SpinAction("dp_ui_display_mode", list(range(5)), lambda v: ("Std.", "MAIN+", "OP+", "MAIN-", "OP-")[v])
    self._auto_shutdown = SpinAction("dp_dev_auto_shutdown_in", list(range(-5, 305, 5)),
                                     lambda v: tr("Off") if v < 0 else tr("Now") if v == 0 else tr("{} min").format(v))
    self._spins = (self._lca_speed, self._lca_auto, self._lat_offset, self._display_mode, self._auto_shutdown)

    self._road_edge = toggle_item(
      lambda: tr("Road Edge Detection"),
      description=lambda: tr("Block lane changes toward a detected road edge. The blind spot alert is shown when this happens."),
      initial_state=self._params.get_bool("dp_lat_road_edge_detection"),
      callback=lambda state: self._params.put_bool("dp_lat_road_edge_detection", state),
      enabled=ui_state.is_offroad,
    )

    self._scroller = Scroller([
      ListItem(title=lambda: tr("Lane Change Minimum Speed"), action_item=self._lca_speed,
               description=lambda: tr("Off disables assisted lane changes.")),
      ListItem(title=lambda: tr("Auto Lane Change Delay"), action_item=self._lca_auto,
               description=lambda: tr("Change lanes without a steering nudge once the blind spot has been clear for this long. " +
                                      "Works once per turn signal, and only on cars with blind spot monitoring. Always check your surroundings.")),
      self._road_edge,
      ListItem(title=lambda: tr("Lane Position Offset"), action_item=self._lat_offset,
               description=lambda: tr("Shift where the car drives within the lane. Start with 5 cm or less.")),
      ListItem(title=lambda: tr("Display Mode"), action_item=self._display_mode,
               description=lambda: tr("Std.: always on. MAIN+: on with ACC main. OP+: on when engaged. MAIN-: off with ACC main. OP-: off when engaged. " +
                                      "Warnings always turn the display on.")),
      ListItem(title=lambda: tr("Auto Shutdown"), action_item=self._auto_shutdown,
               description=lambda: tr("Shut down this long after the car is turned off.")),
    ], line_separator=True, spacing=0)

  def show_event(self):
    super().show_event()
    self._scroller.show_event()
    for spin in self._spins:
      spin.refresh()

  def _render(self, rect):
    self._scroller.render(rect)
