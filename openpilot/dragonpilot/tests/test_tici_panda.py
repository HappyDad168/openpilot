from panda import McuType, Panda
from openpilot.common.test import OpenpilotTestCase
from openpilot.dragonpilot import tici_panda

SHIPPED = b"shipped"


class FakeDevice:
  """The internal panda: what's in its flash, and how it behaves"""
  def __init__(self, hw_type=Panda.HW_TYPE_DOS, app=b"stock", release_bootstub=False, mcu=McuType.F4):
    self.hw_type, self.app, self.release_bootstub, self.mcu = hw_type, app, release_bootstub, mcu
    self.present = True
    self.flashed = self.recovered = 0

  @property
  def boots(self):
    return self.app is not None and not (self.release_bootstub and self.app == SHIPPED)


class TestTiciPanda(OpenpilotTestCase):
  def _setup(self, dev):
    mocker = self._fixture("mocker")

    class FakePanda:
      HW_TYPE_DOS = Panda.HW_TYPE_DOS
      SUPPORTED_DEVICES = Panda.SUPPORTED_DEVICES

      def __init__(self, serial=None, cli=True):
        self.bootstub = not dev.boots

      def __enter__(self):
        return self

      def __exit__(self, *args):
        pass

      def get_type(self):
        return dev.hw_type

      def get_mcu_type(self):
        return dev.mcu

      def get_signature(self):
        return dev.app

      def get_version(self):
        return "fake"

      def flash(self):
        dev.flashed += 1
        dev.app = SHIPPED
        self.bootstub = not dev.boots

      @staticmethod
      def usb_list():
        return ["serial"] if dev.present else []

      @staticmethod
      def get_signature_from_firmware(fn):
        assert fn.endswith("panda.bin.signed")
        return SHIPPED

      @staticmethod
      def wait_for_dfu(serial, timeout):
        return True

      @staticmethod
      def wait_for_panda(serial, timeout):
        return True

    class FakeDFU:
      def __init__(self, serial):
        pass

      __enter__ = FakePanda.__enter__
      __exit__ = FakePanda.__exit__

      def get_mcu_type(self):
        return dev.mcu

      def recover(self):
        dev.recovered += 1
        dev.app, dev.release_bootstub, dev.present, dev.hw_type = None, False, True, Panda.HW_TYPE_DOS

    mocker.patch("openpilot.dragonpilot.tici_panda.Panda", FakePanda)
    mocker.patch("openpilot.dragonpilot.tici_panda.PandaDFU", FakeDFU)
    mocker.patch("openpilot.dragonpilot.tici_panda.time.sleep", lambda s: None)
    mocker.patch("openpilot.dragonpilot.tici_panda.USB_HUB", "/")
    real = tici_panda.reset_and_find_panda
    mocker.patch("openpilot.dragonpilot.tici_panda.reset_and_find_panda", lambda: real(timeout=0.05))
    return dev

  def test_up_to_date(self):
    dev = self._setup(FakeDevice(app=SHIPPED))
    assert tici_panda.prepare_tici_panda() == "serial"
    assert (dev.flashed, dev.recovered) == (0, 0)

  def test_update(self):
    dev = self._setup(FakeDevice())
    tici_panda.prepare_tici_panda()
    assert dev.app == SHIPPED and (dev.flashed, dev.recovered) == (1, 0)

  def test_release_bootstub(self):
    dev = self._setup(FakeDevice(release_bootstub=True))
    tici_panda.prepare_tici_panda()
    assert dev.app == SHIPPED and dev.boots and dev.recovered == 1

  def test_untyped_bootstub(self):
    dev = self._setup(FakeDevice(hw_type=Panda.NO_HW_TYPE_ENDPOINT, app=None))
    tici_panda.prepare_tici_panda()
    assert dev.app == SHIPPED and dev.recovered == 1

  def test_missing_panda(self):
    dev = self._setup(FakeDevice())
    dev.present = False
    tici_panda.prepare_tici_panda()
    assert dev.app == SHIPPED and dev.recovered == 1

  def test_never_flashes_other_mcu(self):
    dev = self._setup(FakeDevice(hw_type=Panda.HW_TYPE_RED_PANDA, mcu=McuType.H7))
    with self.assertRaises(AssertionError):
      tici_panda.prepare_tici_panda()
    assert (dev.flashed, dev.recovered) == (0, 0)
