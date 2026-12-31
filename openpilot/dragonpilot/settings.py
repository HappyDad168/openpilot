# Derived from dragonpilot 0.11.1. Non-commercial use only, see openpilot/dragonpilot/LICENSE.md
"""The dragonpilot options. The settings page on the device and Dashy both render this list."""
from collections.abc import Callable
from dataclasses import dataclass
from typing import Any

from opendbc.car.structs import CarParams
from openpilot.dragonpilot.curve_slowdown import LAT_ACCELS
from openpilot.dragonpilot.helpers import LAT_OFFSET_MAX_CM, has_bsm
from openpilot.system.ui.lib.multilang import tr, tr_noop


@dataclass(frozen=True)
class Context:
  """What an option's availability and text depend on"""
  CP: Any = None  # CarParams, None before the first drive
  has_longitudinal_control: bool = False
  is_metric: bool = True


@dataclass(frozen=True)
class Option:
  key: str
  title: str
  description: str
  values: tuple | None = None  # None for an on/off toggle
  text: Callable = lambda v, ctx: str(v)
  offroad_only: bool = True  # these are read once per drive
  available: Callable[[Context], bool] = lambda ctx: True


@dataclass(frozen=True)
class Section:
  title: str
  options: tuple[Option, ...]


def is_mqb(CP) -> bool:
  return CP is not None and len(CP.safetyConfigs) == 1 and CP.safetyConfigs[0].safetyModel == CarParams.SafetyModel.volkswagen


def car_has_bsm(ctx: Context) -> bool:
  return ctx.CP is not None and has_bsm(ctx.CP)


def choices(*labels: str) -> dict:
  return {"values": tuple(range(len(labels))), "text": lambda v, ctx: tr(labels[v])}


def _lane_position(cm: int, ctx: Context) -> str:
  if cm == 0:
    return tr("Center")
  return (tr("Left {} cm") if cm > 0 else tr("Right {} cm")).format(abs(cm))


def _lca_speed(mph: int, ctx: Context) -> str:
  if mph == 0:
    return tr("Off")
  return f"{round(mph * 1.609344)} km/h" if ctx.is_metric else f"{mph} mph"


def _hud_speed(kph: int, ctx: Context) -> str:
  if kph == 0:
    return tr("Off")
  return f"{kph} km/h" if ctx.is_metric else f"{round(kph / 1.609344)} mph"


SETTINGS = (
  Section(tr_noop("Lateral"), (
    Option("dp_lat_alka", tr_noop("Always-On Lane Keeping (ALKA)"),
           tr_noop("Keep steering while ACC main is on, even when cruise is not engaged, and while braking. " +
                   "Turn it off with the ACC main switch. Driver monitoring still applies."), available=lambda ctx: is_mqb(ctx.CP)),
    Option("dp_lat_alka_brake_pause", tr_noop("ALKA: Pause While Braking"),
           tr_noop("ALKA stops steering while you press the brake, and steers again shortly after you release it."), available=lambda ctx: is_mqb(ctx.CP)),
    Option("dp_lat_blinker_pause_kph", tr_noop("Pause Steering With Turn Signal Below"),
           tr_noop("Below this speed, stop steering when you use the turn signal, for turning at intersections. " +
                   "Steering stays paused until the signal is off. Speed control is not affected. Lane changes are not assisted while paused."),
           values=tuple(range(0, 65, 5)), text=_hud_speed),
    Option("dp_vag_avoid_eps_lockout", tr_noop("Avoid EPS Lockout"),
           tr_noop("Lower the maximum steering torque slightly below 14 km/h, for cars whose power steering faults at low speed."),
           available=lambda ctx: is_mqb(ctx.CP)),
    Option("dp_lat_lca_speed", tr_noop("Lane Change Minimum Speed"), tr_noop("Off disables assisted lane changes."),
           values=tuple(range(0, 65, 5)), text=_lca_speed),
    Option("dp_lat_lca_auto_sec", tr_noop("Auto Lane Change Delay"),
           tr_noop("Change lanes without a steering nudge once the blind spot has been clear for this long. " +
                   "Works once per turn signal, and only on cars with blind spot monitoring. Always check your surroundings."),
           values=tuple(i / 2 for i in range(11)), text=lambda v, ctx: tr("Off") if v == 0 or not car_has_bsm(ctx) else tr("{} sec").format(v),
           available=car_has_bsm),
    Option("dp_lat_road_edge_detection", tr_noop("Road Edge Detection"),
           tr_noop("Block lane changes toward a detected road edge. The blind spot alert is shown when this happens.")),
    Option("dp_lat_offset_cm", tr_noop("Lane Position Offset"), tr_noop("Shift where the car drives within the lane. Start with 5 cm or less."),
           values=tuple(range(-LAT_OFFSET_MAX_CM, LAT_OFFSET_MAX_CM + 1)), text=_lane_position),
  )),
  Section(tr_noop("Longitudinal"), (
    Option("dp_lon_acm", tr_noop("Adaptive Coasting Mode (ACM)"),
           tr_noop("Coast instead of braking when slightly above the set speed with no car close ahead. " +
                   "Braking for cars, curves and stops is not affected."), available=lambda ctx: ctx.has_longitudinal_control),
    Option("dp_lon_apm", tr_noop("Adaptive Personality Mode (APM)"),
           tr_noop("Follow with the aggressive personality below 60 km/h, and go back to your personality above 70 km/h."),
           available=lambda ctx: ctx.has_longitudinal_control),
    Option("dp_lon_curve_lat_accel", tr_noop("Slow Down for Curves"),
           tr_noop("Brake gently before a curve, to a speed at which the car can still steer through it. The number is the sideways acceleration " +
                   "in m/s2: lower is slower. Start with 1.1. Only while openpilot controls the speed. A sharp curve may be seen too late, " +
                   "so always be ready to brake."),
           values=(0., *LAT_ACCELS), text=lambda v, ctx: tr("Off") if v == 0 else f"{v:.1f}", available=lambda ctx: ctx.has_longitudinal_control),
    Option("dp_lon_ext_radar", tr_noop("Use External Radar"),
           tr_noop("Only for cars with the add-on radar wired to the harness. Vision is used while the radar sends nothing."),
           available=lambda ctx: ctx.CP is not None),
  )),
  Section(tr_noop("Display"), (
    Option("dp_ui_display_mode", tr_noop("Display Mode"),
           tr_noop("Std.: always on. MAIN+: on with ACC main. OP+: on when engaged. MAIN-: off with ACC main. OP-: off when engaged. " +
                   "Warnings always turn the display on."),
           values=tuple(range(5)), text=lambda v, ctx: ("Std.", "MAIN+", "OP+", "MAIN-", "OP-")[v], offroad_only=False),
    Option("dp_ui_hide_hud_speed_kph", tr_noop("Hide HUD Above"),
           tr_noop("Hide the speed, set speed and driver monitoring icons above this speed. Alerts are always shown."),
           values=tuple(range(0, 125, 5)), text=_hud_speed, offroad_only=False),
    Option("dp_ui_lead", tr_noop("Lead Car Info"),
           tr_noop("Show the speed, distance and time gap of the car ahead, the raw radar points, or both."),
           **choices(tr_noop("Off"), tr_noop("Lead"), tr_noop("Radar"), tr_noop("All")), offroad_only=False),
    Option("dp_ui_lead_depart_alert", tr_noop("Lead Car Moved Alert"),
           tr_noop("When you are stopped behind a car and it drives off, play a sound and show a message. Not used while cruise is engaged. " +
                   "Always check for yourself that the way is clear."), offroad_only=False),
    Option("dp_ui_green_light_alert", tr_noop("Time to Go Alert (No Car Ahead)"),
           tr_noop("When you are stopped with no car ahead and the driving model wants to go, play a sound and show a message. " +
                   "It does not see the color of the light: it can be early, or miss it. Not used while cruise is engaged. Always check the light yourself."),
           offroad_only=False),
    Option("dp_ui_standstill_timer", tr_noop("Standstill Timer"), tr_noop("Show how long the car has been standing still."), offroad_only=False),
    Option("dp_ui_vehicle_info", tr_noop("Vehicle Info"),
           tr_noop("Show what the car reports about itself on the driving screen, such as the gearbox oil temperature. " +
                   "Tap a gauge to see all of them, and tap again to go back. Values that your car doesn't send are left out."),
           **choices(tr_noop("Off"), tr_noop("Text"), tr_noop("Gauges")), offroad_only=False, available=lambda ctx: is_mqb(ctx.CP)),
    Option("dp_ui_system_usage", tr_noop("System Usage"),
           tr_noop("Show the memory and processor usage in the corner of the driving screen. The second processor value is the busiest core."),
           offroad_only=False),
    Option("dp_ui_rainbow", tr_noop("Rainbow Path"), tr_noop("Draw the driving path as a moving rainbow."), offroad_only=False),
  )),
  Section(tr_noop("Device"), (
    Option("dp_dev_audible_alert_mode", tr_noop("Audible Alerts"),
           tr_noop("Std.: all sounds. Warning: no engage and disengage sounds. " +
                   "Off: no sound at all, not even when you must take over immediately. Watch the display."),
           **choices(tr_noop("Std."), tr_noop("Warning"), tr_noop("Off"))),
    Option("dp_dev_auto_shutdown_in", tr_noop("Auto Shutdown"), tr_noop("Shut down this long after the car is turned off."),
           values=tuple(range(-5, 305, 5)), text=lambda v, ctx: tr("Off") if v < 0 else tr("Now") if v == 0 else tr("{} min").format(v), offroad_only=False),
    Option("dp_dev_delay_loggerd", tr_noop("Delay Recording"),
           tr_noop("Start recording this long after the drive starts, so where you leave from is not recorded."),
           values=tuple(range(0, 305, 5)), text=lambda v, ctx: tr("Off") if v == 0 else tr("{} sec").format(v)),
    Option("dp_dev_disable_connect", tr_noop("Disable comma connect"),
           tr_noop("Stop uploads and remote access through comma. Takes full effect after a reboot."), offroad_only=False),
    Option("dp_dev_dashy", tr_noop("Dashy"),
           tr_noop("Web page with a drive view, these settings and your recordings, at port 5088 of the device. " +
                   "There is no password: anyone on the same network can open it."), offroad_only=False),
  )),
)

OPTIONS = {option.key: option for section in SETTINGS for option in section.options}
