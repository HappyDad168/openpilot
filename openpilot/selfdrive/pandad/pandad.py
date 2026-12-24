#!/usr/bin/env python3
# simple pandad wrapper that updates the panda first
import os
import signal
import struct
import subprocess
import time

from panda import Panda, PandaDFU
from openpilot.common.basedir import BASEDIR
from openpilot.common.params import Params
from openpilot.common.hardware import HARDWARE
from openpilot.common.swaglog import cloudlog

# Legacy comma 3 internal STM32F413 panda (dos) constants — kept local so panda/ submodule stays untouched.
HW_TYPE_DOS = b'\x06'
HEALTH_V16_STRUCT = struct.Struct("<IIIIIIIIBBBBBHBBBHfBBHBHHB")
assert HEALTH_V16_STRUCT.size == 58


def _dos_heartbeat_lost(p: Panda) -> bool:
  dat = p._handle.controlRead(Panda.REQUEST_IN, 0xd2, 0, 0, HEALTH_V16_STRUCT.size)
  if len(dat) < HEALTH_V16_STRUCT.size:
    return False
  fields = HEALTH_V16_STRUCT.unpack(dat[:HEALTH_V16_STRUCT.size])
  return bool(fields[16])  # heartbeat_lost_pkt


def panda_ready() -> bool:
  """Is the panda up and running the firmware we ship?"""
  try:
    # a healthy SPI panda answers within ~200ms of reset; comma 3 (tici) USB re-enumeration takes ~1-3s
    timeout = 5 if HARDWARE.get_device_type() == "tici" else 1
    if not Panda.wait_for_panda(None, timeout=timeout):
      cloudlog.warning("no panda found")
      return False
    with Panda(cli=False) as p:
      if p.bootstub:
        cloudlog.warning(f"panda stuck in bootstub, version {p.get_version()}")
        return False
      if p.get_type() == HW_TYPE_DOS:
        cloudlog.info("legacy comma 3 (dos) panda detected; keeping unmodified stock F4 firmware")
        return True
      if not p.up_to_date():
        cloudlog.warning(f"panda firmware out of date, version {p.get_version()}")
        return False
      return True
  except Exception:
    # e.g. SPI protocol mismatch with old firmware
    cloudlog.exception("pandad.panda_check_failed")
    return False


def flash_panda() -> None:
  """Reflash bootstub + app from the ST bootloader. Works from any state the panda can be in."""
  cloudlog.warning("flashing panda")
  HARDWARE.recover_internal_panda()
  assert Panda.wait_for_dfu(None, timeout=5), "panda didn't enter DFU"
  with PandaDFU(None) as dfu:
    dfu.recover()

  assert Panda.wait_for_panda(None, timeout=5), "panda didn't boot into bootstub"
  with Panda(cli=False) as p:
    p.flash()
  cloudlog.warning("done flashing panda")


def main() -> None:
  # signal pandad to close the relay and exit
  def signal_handler(signum, frame):
    cloudlog.info(f"Caught signal {signum}, exiting")
    nonlocal do_exit
    do_exit = True
    if process is not None:
      process.send_signal(signal.SIGINT)

  process = None
  do_exit = False
  signal.signal(signal.SIGINT, signal_handler)

  # check health for lost heartbeat
  try:
    for s in Panda.list():
      with Panda(s) as p:
        if p.get_type() == HW_TYPE_DOS:
          if not p.bootstub and _dos_heartbeat_lost(p):
            Params().put_bool("PandaHeartbeatLost", True, block=True)
            cloudlog.event("heartbeat lost", deviceState={"hw_type": "dos"})
          continue
        health = p.health()
        if p.is_internal() and health["heartbeat_lost"]:
          Params().put_bool("PandaHeartbeatLost", True, block=True)
          cloudlog.event("heartbeat lost", deviceState=health)
  except Exception:
    cloudlog.exception("pandad.uncaught_exception")

  count = 0
  while not do_exit:
    try:
      cloudlog.event("pandad.flash_and_connect", count=count)
      count += 1

      HARDWARE.reset_internal_panda()
      if HARDWARE.get_device_type() == "tici":
        # allow USB disconnect to settle before polling for re-enumeration
        time.sleep(0.2)
      if not panda_ready():
        if HARDWARE.get_device_type() == "tici":
          cloudlog.error("comma 3 (tici) dos panda not ready; refusing to flash H7 firmware onto F4 MCU")
          time.sleep(1.0)
          continue
        flash_panda()
        assert panda_ready(), "panda not ready after flashing"

      # run real pandad
      os.environ['MANAGER_DAEMON'] = 'pandad'
      process = subprocess.Popen(["./pandad"], cwd=os.path.join(BASEDIR, "openpilot/selfdrive/pandad"))
      process.wait()
    except Exception:
      cloudlog.exception("pandad.uncaught_exception")


if __name__ == "__main__":
  main()
