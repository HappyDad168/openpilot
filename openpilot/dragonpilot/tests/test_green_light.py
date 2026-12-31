"""The alert for a stop without a car ahead"""
from unittest.mock import patch

import numpy as np

from openpilot.cereal import messaging
from openpilot.common.params import Params
from openpilot.common.realtime import DT_CTRL
from openpilot.common.test import OpenpilotTestCase
from openpilot.dragonpilot.green_light import GreenLight
from openpilot.dragonpilot.tests.test_alka_integration import TestAlkaIntegration as AlkaLoop

T = 10. * (np.arange(33) / 32) ** 2


class TestGreenLight(OpenpilotTestCase):
  def run_for(self, light, seconds, speed, waiting=True, lead=False):
    return sum(light.update(waiting, lead, speed) for _ in range(round(seconds / DT_CTRL)))

  def test_param(self):
    assert Params().get("dp_ui_green_light_alert", return_default=True) is False

  def test_alert_once(self):
    light = GreenLight()
    assert self.run_for(light, 10., 0.) == 0
    assert self.run_for(light, 10., 8.) == 1
    assert self.run_for(light, 5., 0.) + self.run_for(light, 5., 8.) == 0
    self.run_for(light, .1, 0., waiting=False)
    assert self.run_for(light, 10., 0.) == 0 and self.run_for(light, 1., 8.) == 1

  def test_no_alert(self):
    for kwargs in ({"waiting": False}, {"lead": True}):
      light = GreenLight()
      assert self.run_for(light, 10., 0., **kwargs) + self.run_for(light, 10., 8., **kwargs) == 0
    light = GreenLight()
    assert self.run_for(light, 30., 8.) == 0  # it never wanted to stay
    light = GreenLight()
    assert self.run_for(light, 10., 0.) + self.run_for(light, 10., 3.) == 0  # only creeping
    light = GreenLight()
    self.run_for(light, 10., 0.)
    for _ in range(20):  # short blips
      assert self.run_for(light, .25, 8.) + self.run_for(light, .25, 0.) == 0

  def test_lead_has_just_left(self):
    light = GreenLight()
    self.run_for(light, 10., 0., lead=True)
    assert self.run_for(light, 2.5, 8.) == 0


class TestGreenLightLoop(AlkaLoop):
  """In the loop with the real selfdrived"""
  plan = 0.

  def _run(self, enabled=True, lead=None):
    Params().put_bool("dp_ui_green_light_alert", enabled, block=True)
    self._start()
    pm = messaging.PubMaster(['radarState'])
    sent = []
    send = self.selfdrived.pm.send
    def spy(service, msg):
      if service == 'selfdriveState':
        sent.append((msg.selfdriveState.alertType, str(msg.selfdriveState.alertSound)))
      send(service, msg)
    self.enterContext(patch.object(self.selfdrived.pm, 'send', spy))
    for i in range(900):
      self.plan = 8. if i >= 600 else 0.
      if i % 5 == 0:
        msg = messaging.new_message('radarState', valid=True)
        if lead is not None:
          msg.radarState.leadOne = {"present": True, "dRel": lead, "vLead": 0.}
        pm.send('radarState', msg)
      self._step(v_kph=0.)
    return [i for i, s in enumerate(sent) if s == ("maybeGreenLight/permanent", "prompt")]

  def _send(self, service, **fields):
    if service == 'modelV2':
      msg = messaging.new_message(service, valid=True)
      msg.modelV2.action = fields['action']
      msg.modelV2.velocity.t, msg.modelV2.velocity.x = T.tolist(), (T / 6. * self.plan).tolist()
      return self.pm.send(service, msg)
    return super()._send(service, **fields)

  def test_alert(self):
    shown = self._run()
    assert shown and 630 < shown[0] < 700
    assert shown == list(range(shown[0], shown[-1] + 1))

  def test_no_alert(self):
    assert not self._run(enabled=False)
    assert not self._run(lead=5.)


del AlkaLoop  # its own tests run in their own file
