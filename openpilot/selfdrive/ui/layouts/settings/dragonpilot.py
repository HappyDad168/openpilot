# Derived from dragonpilot 0.11.1. Non-commercial use only, see openpilot/dragonpilot/LICENSE.md
import raylib_nb as rl
from collections.abc import Callable

from openpilot.common.params import Params
from openpilot.dragonpilot.settings import SETTINGS, Context, Option
from openpilot.selfdrive.ui.ui_state import ui_state
from openpilot.system.ui.lib.application import FontWeight, TextAlignment, TextAlignmentVertical
from openpilot.system.ui.lib.multilang import tr
from openpilot.system.ui.widgets import Widget
from openpilot.system.ui.widgets.button import Button, ButtonStyle
from openpilot.system.ui.widgets.label import gui_label
from openpilot.system.ui.widgets.list_view import BUTTON_HEIGHT, ITEM_TEXT_FONT_SIZE, ITEM_TEXT_VALUE_COLOR, ItemAction, ListItem, ToggleAction
from openpilot.system.ui.widgets.scroller_tici import Scroller

SPIN_WIDTH = 560
SPIN_BUTTON_WIDTH = 110


class SpinAction(ItemAction):
  """- value + control backed by a list of values and a param"""
  def __init__(self, param: str, values: tuple, text: Callable, enabled: bool | Callable[[], bool] = True):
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


def option_context() -> Context:
  return Context(ui_state.CP, ui_state.has_longitudinal_control, ui_state.is_metric)


class SectionHeader(Widget):
  def __init__(self, title: str):
    super().__init__()
    self._title = title
    self.set_rect(rl.Rectangle(0, 0, 0, 120))

  def set_parent_rect(self, parent_rect: rl.Rectangle):
    super().set_parent_rect(parent_rect)
    self._rect.width = parent_rect.width

  def _render(self, rect: rl.Rectangle):
    gui_label(rl.Rectangle(rect.x + 20, rect.y, rect.width - 20, rect.height), tr(self._title), font_size=60, font_weight=FontWeight.BOLD,
              alignment_vertical=TextAlignmentVertical.BOTTOM)


class DragonpilotLayout(Widget):
  def __init__(self):
    super().__init__()
    self._params = Params()
    self._actions: list[tuple[Option, SpinAction | ToggleAction]] = []
    items: list[Widget] = []
    for section in SETTINGS:
      items.append(SectionHeader(section.title))
      items += [self._create_item(option) for option in section.options]
    self._scroller = Scroller(items, line_separator=True, spacing=0)

  def _create_item(self, option: Option) -> ListItem:
    def enabled() -> bool:
      return (not option.offroad_only or ui_state.is_offroad()) and option.available(option_context())

    action: SpinAction | ToggleAction
    if option.values is None:
      action = ToggleAction(initial_state=self._params.get_bool(option.key), enabled=enabled, callback=lambda state: self._params.put_bool(option.key, state))
    else:
      action = SpinAction(option.key, option.values, lambda v: option.text(v, option_context()), enabled=enabled)
    self._actions.append((option, action))
    return ListItem(title=lambda: tr(option.title), description=lambda: tr(option.description), action_item=action)

  def show_event(self):
    super().show_event()
    self._scroller.show_event()
    for option, action in self._actions:  # Dashy may have changed them
      if isinstance(action, SpinAction):
        action.refresh()
      else:
        action.set_state(self._params.get_bool(option.key))

  def _render(self, rect):
    self._scroller.render(rect)
