# Derived from dragonpilot 0.11.1. Non-commercial use only, see openpilot/dragonpilot/LICENSE.md
import importlib
from enum import IntFlag

LAT_OFFSET_MAX_CM = 15
LAT_OFFSET_LOOKAHEAD_M = 30.


def lat_offset_curvature(offset_cm: int) -> float:
  """Curvature bias for a lane position offset. Positive cm = left. openpilot curvature is positive to the right."""
  offset_m = max(-LAT_OFFSET_MAX_CM, min(LAT_OFFSET_MAX_CM, offset_cm)) / 100.
  return -2. * offset_m / LAT_OFFSET_LOOKAHEAD_M ** 2


def has_bsm(CP) -> bool:
  """Whether the car reports blind spot monitoring. Each brand keeps its own HAS_BSM flag."""
  try:
    values = importlib.import_module(f"opendbc.car.{CP.brand}.values")
  except ImportError:
    return False
  for obj in vars(values).values():
    if isinstance(obj, type) and issubclass(obj, IntFlag) and "HAS_BSM" in obj.__members__:
      return bool(CP.flags & obj["HAS_BSM"])
  return False


def display_should_be_on(mode: int, cruise_available: bool, cruise_enabled: bool, alert_active: bool) -> bool:
  """Onroad display state. 0: stock, 1: MAIN+, 2: OP+, 3: MAIN-, 4: OP-. Alerts always turn the display on."""
  if alert_active:
    return True
  return {1: cruise_available, 2: cruise_enabled, 3: not cruise_available, 4: not cruise_enabled}.get(mode, True)
