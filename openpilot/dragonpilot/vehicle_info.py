# dp: temperatures and other values that VW MQB cars broadcast on their own, for the driving screen.
# It only listens, in a process of its own and only when the option is on. Nothing that drives the car uses it.
# The signals are the ones of opendbc's vw_mqb.dbc, written out here to not load all of opendbc for a few numbers.
import time
from typing import NamedTuple

from openpilot.cereal import messaging
from openpilot.common.params import Params
from openpilot.common.swaglog import cloudlog

SERVICE = "vehicleInfoExt"
RATE = 2.  # Hz
MAX_AGE = 5.  # s, the slowest message comes once per second
CAN_BUSES = (0, 1, 2)  # with the gateway harness, 1 is the powertrain bus. higher numbers are our own messages


class Signal(NamedTuple):
  message: str
  name: str
  address: int
  start: int  # bit, all are little endian
  size: int
  factor: float
  offset: float
  raw_min: int  # the raw values outside of these mean "not known"
  raw_max: int


SIGNALS = {
  "gearboxOilTemp": Signal("Getriebe_14", "GE_Sumpftemperatur", 0x3C8, 56, 8, 1., -58., 1, 254),
  "engineOilTemp": Signal("Motor_07", "MO_Oel_Temp", 0x640, 16, 8, 1., -60., 1, 252),
  "coolantTemp": Signal("Motor_07", "MO_Kuehlmittel_Temp", 0x640, 24, 8, .75, -48., 1, 253),
  "intakeTemp": Signal("Motor_07", "MO_Ansaugluft_Temp", 0x640, 8, 8, .75, -48., 1, 253),
  "outsideTemp": Signal("Kombi_02", "KBI_Aussen_Temp_gef", 0x6B7, 56, 8, .5, -50., 1, 250),
  "boostPressure": Signal("Motor_04", "MO_Ladedruck", 0x107, 39, 9, .01, 0., 1, 510),
  "engineOilPressure": Signal("Motor_04", "MO_Oeldruck", 0x107, 16, 8, .04, 0., 0, 250),
  "gear": Signal("Motor_04", "MO_Istgang", 0x107, 8, 4, 1., 0., 1, 8),
  "fuelLiters": Signal("Kombi_02", "KBI_Inhalt_Tank", 0x6B7, 40, 7, 1., 0., 0, 125),
}
ADDRESSES = frozenset(s.address for s in SIGNALS.values())
UNKNOWN = float("nan")


def decode(signal: Signal, dat: bytes) -> float:
  if len(dat) != 8:
    return UNKNOWN
  raw = (int.from_bytes(dat, "little") >> signal.start) & ((1 << signal.size) - 1)
  return raw * signal.factor + signal.offset if signal.raw_min <= raw <= signal.raw_max else UNKNOWN


class VehicleInfo:
  def __init__(self):
    self._frames: dict[int, tuple[float, bytes]] = {}

  def update(self, address: int, dat: bytes, src: int, now: float) -> None:
    if address in ADDRESSES and src in CAN_BUSES:
      self._frames[address] = (now, dat)

  def values(self, now: float) -> dict[str, float]:
    out = {}
    for key, signal in SIGNALS.items():
      seen, dat = self._frames.get(signal.address, (float("-inf"), b""))
      out[key] = decode(signal, dat) if now - seen < MAX_AGE else UNKNOWN
    return out


def main() -> None:
  from opendbc.car.structs import car
  CP = messaging.log_from_bytes(Params().get("CarParams", block=True), car.CarParams)
  supported = CP.brand == "volkswagen" and any(str(c.safetyModel) == "volkswagen" for c in CP.safetyConfigs)

  can_sock = messaging.sub_sock("can")
  pm = messaging.PubMaster([SERVICE])
  info = VehicleInfo()
  while True:
    time.sleep(1. / RATE)
    try:
      now = time.monotonic()
      for event in messaging.drain_sock(can_sock):
        if supported:
          for frame in event.can:
            if frame.address in ADDRESSES:
              info.update(frame.address, frame.dat, frame.src, now)
      msg = messaging.new_message(SERVICE, valid=True)
      for key, value in info.values(now).items():
        setattr(getattr(msg, SERVICE), key, value)
      pm.send(SERVICE, msg)
    except Exception:
      cloudlog.exception("vehicle info")


if __name__ == "__main__":
  main()
