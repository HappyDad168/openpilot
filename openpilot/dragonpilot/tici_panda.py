# comma 3 (tici) panda flashing, derived from sunnypilot's pandad.py, see openpilot/dragonpilot/LICENSE.sunnypilot.md
# This project uses software from Haibin Wen and SUNNYPILOT LLC and is licensed under a custom license requiring permission for use.
import os
import time

from panda import FW_PATH, McuType, Panda, PandaDFU
from openpilot.common.gpio import gpio_set
from openpilot.common.hardware import HARDWARE
from openpilot.common.hardware.comma.pins import GPIO
from openpilot.common.swaglog import cloudlog

USB_HUB = "/sys/bus/usb/devices/1-1"


def is_untyped_bootstub(p: Panda) -> bool:
  # the first comma 3 bootstubs don't report a type
  return p.bootstub and p.get_type() not in Panda.SUPPORTED_DEVICES and p.get_mcu_type() == McuType.F4


def find_internal_panda() -> str | None:
  for serial in Panda.usb_list():
    with Panda(serial) as p:
      if p.get_type() == Panda.HW_TYPE_DOS or is_untyped_bootstub(p):
        return serial
  return None


def reset_and_find_panda(timeout: float = 10.) -> str | None:
  HARDWARE.reset_internal_panda()
  time.sleep(0.2)  # let the old connection drop off the bus

  # USB takes seconds to enumerate
  st = time.monotonic()
  while time.monotonic() - st < timeout:
    if (serial := find_internal_panda()) is not None:
      return serial
    time.sleep(0.1)

  # the panda and the modem sit behind this hub
  if not os.path.exists(USB_HUB):
    cloudlog.warning("USB hub not found, resetting it")
    gpio_set(GPIO.HUB_RST_N, False)
    time.sleep(0.2)
    gpio_set(GPIO.HUB_RST_N, True)
    return None

  cloudlog.warning("no internal panda found, recovering from DFU")
  recover_bootstub()
  return find_internal_panda()


def recover_bootstub() -> None:
  HARDWARE.recover_internal_panda()
  assert Panda.wait_for_dfu(None, timeout=10), "panda didn't enter DFU"
  with PandaDFU(None) as dfu:
    # never write F4 code to anything else
    assert dfu.get_mcu_type() == McuType.F4, f"unexpected MCU {dfu.get_mcu_type()}"
    dfu.recover()
  assert Panda.wait_for_panda(None, timeout=10), "panda didn't boot into bootstub"


def flash_app(serial: str) -> bool:
  """Returns True if the panda runs the firmware we ship"""
  with Panda(serial, cli=False) as p:
    if p.get_mcu_type() != McuType.F4:
      raise RuntimeError(f"refusing to flash {p.get_type()!r}")
    expected = Panda.get_signature_from_firmware(os.path.join(FW_PATH, McuType.F4.config.app_fn))
    if not p.bootstub and p.get_signature() == expected:
      return True
    if is_untyped_bootstub(p):
      return False
    cloudlog.warning(f"flashing comma 3 panda, version {'bootstub' if p.bootstub else p.get_version()}")
    p.flash()
    return not p.bootstub and p.get_signature() == expected


def prepare_tici_panda() -> str:
  """Resets and updates the internal panda, raises if it's not ready. Returns its serial."""
  serial = reset_and_find_panda()
  assert serial is not None, "no internal panda found"
  if not flash_app(serial):
    # e.g. a release bootstub, which only boots firmware signed by comma
    cloudlog.warning("firmware not booting, flashing the development bootstub")
    recover_bootstub()
    assert flash_app(serial), "panda not running the expected firmware after flashing"
  return serial
