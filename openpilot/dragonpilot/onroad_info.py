# Derived from dragonpilot 0.11.1. Non-commercial use only, see openpilot/dragonpilot/LICENSE.md
"""What the onroad UI features show, without the drawing"""
import raylib_nb as rl

from openpilot.common.constants import CV

# values of dp_ui_lead
LEAD_INFO = (1, 3)
RADAR_POINTS = (2, 3)
MAX_TIME_GAP = 5.  # s

M_TO_FT = 3.28084

BSM_COLOR = rl.Color(255, 255, 0, 255)
BLINKER_COLOR = rl.Color(0, 255, 0, 255)
BLINK_TIME, BLINK_TIME_BSM = 0.5, 0.25  # s


def lead_info_text(d_rel: float, v_rel: float, v_ego: float, is_metric: bool) -> list[str]:
  """Speed and distance of the lead, and the time gap to it when that's short"""
  v_lead = max(0., v_ego + v_rel)
  speed = f"{v_lead * CV.MS_TO_KPH:.0f} km/h" if is_metric else f"{v_lead * CV.MS_TO_MPH:.0f} mph"
  distance = f"{d_rel:.1f} m" if is_metric else f"{d_rel * M_TO_FT:.0f} ft"
  text = [f"{speed} | {distance}"]
  if v_ego > 0.5 and d_rel / v_ego < MAX_TIME_GAP:
    text.append(f"{d_rel / v_ego:.1f} s")
  return text


def radar_point_text(pt, is_metric: bool) -> str:
  if is_metric:
    return f"{pt.dRel:.1f} m, {pt.vRel * CV.MS_TO_KPH:+.0f} km/h"
  return f"{pt.dRel * M_TO_FT:.0f} ft, {pt.vRel * CV.MS_TO_MPH:+.0f} mph"


def indicator_color(blinker: bool, blind_spot: bool, t: float) -> rl.Color | None:
  """Green blinks with the turn signal. Yellow is a car in the blind spot, and blinks fast when signaling toward it."""
  if blind_spot:
    return BSM_COLOR if not blinker or t % (2 * BLINK_TIME_BSM) < BLINK_TIME_BSM else None
  if blinker:
    return BLINKER_COLOR if t % (2 * BLINK_TIME) < BLINK_TIME else None
  return None
