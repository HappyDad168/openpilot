import raylib_nb as rl

from openpilot.common.params import Params
from openpilot.common.test import OpenpilotTestCase
from openpilot.selfdrive.ui.layouts.settings import developer
from openpilot.selfdrive.ui.ui_state import ui_state
from openpilot.system.ui.lib.application import gui_app
from openpilot.system.ui.widgets import DialogResult
from openpilot.system.ui.widgets.list_view import toggle_item


class TestAlphaLongToggle(OpenpilotTestCase):
  """Changing it with the ignition on makes some cars report a cruise fault"""

  def setUp(self):
    super().setUp()
    self.params = Params()
    self.dialogs: list = []
    for obj, name, value in ((ui_state, "ignition", False), (ui_state, "started", False), (gui_app, "push_widget", self.dialogs.append),
                             (gui_app, "font", lambda *_: rl.Font()), (developer, "ssh_key_item", lambda title, **_: toggle_item(title))):
      self.addCleanup(setattr, obj, name, getattr(obj, name))
      setattr(obj, name, value)
    self.layout = developer.DeveloperLayout()
    self.item = self.layout._alpha_long_toggle

  def enabled(self):
    return self.params.get_bool("AlphaLongitudinalEnabled")

  def test_car_off(self):
    self.assertTrue(self.item.action_item.enabled)
    self.layout._on_alpha_long_enabled(True)
    self.dialogs[0]._callback(DialogResult.CANCEL)
    self.assertFalse(self.enabled())
    self.layout._on_alpha_long_enabled(True)
    self.dialogs[1]._callback(DialogResult.CONFIRM)
    self.assertTrue(self.enabled())
    self.layout._on_alpha_long_enabled(False)
    self.assertFalse(self.enabled())

  def test_locked_with_ignition_on(self):
    # started stays off for a moment after the ignition, and during an onroad cycle
    for ignition, started in ((True, False), (True, True)):
      ui_state.ignition, ui_state.started = ignition, started
      self.assertFalse(self.item.action_item.enabled)
      self.assertIn("Turn the car off", self.item.description)
    ui_state.ignition = ui_state.started = False
    self.assertTrue(self.item.action_item.enabled)
    self.assertNotIn("Turn the car off", self.item.description)

  def test_ignition_on_during_dialog(self):
    self.layout._on_alpha_long_enabled(True)
    ui_state.ignition = True
    self.dialogs[0]._callback(DialogResult.CONFIRM)
    self.assertFalse(self.enabled())
    self.assertFalse(self.params.get_bool("OnroadCycleRequested"))
    self.assertFalse(self.item.action_item.get_state())
