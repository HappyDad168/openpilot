#!/usr/bin/env python3
"""Draws the pictures in selfdrive/assets/dp_gauges: everything on a gauge that never moves, and the icons.

The UI draws on the CPU, so one picture is much cheaper than the many circles and lines in it. Only needed after a change
here or in gauge_dials.py, on a computer. Needs `pip install playwright`, which isn't one of openpilot's dependencies.
"""
import math
from pathlib import Path

from openpilot.dragonpilot.gauge_dials import (BOOST_DIAL, FUEL_DIAL, PAGE_RADIUS, RPM_DIAL, RPM_TICK, RPM_TICKS, SMALL_BOOST_DIAL,
                                               SMALL_RADIUS, TEMPERATURES, Dial, temperature_dial)

OUT = Path(__file__).resolve().parents[1] / "selfdrive/assets/dp_gauges"
ICON_COLOR = "#5ac8dc"
PALE, BLUE, RED, ORANGE = "#e1e2e6", "#2855d7", "#be1923", "#ff961e"


def points(pts) -> str:
  return " ".join(f"{x:.2f},{y:.2f}" for x, y in pts)


# *** icons, white lines in a box of 96 x 96, 128 x 96 for the gearbox ***

def drop(cx: float, top: float, h: float) -> str:
  r, b = h * .33, top + h
  return f'<path d="M{cx} {top}C{cx + r * .5} {top + h * .3} {cx + r} {top + h * .45} {cx + r} {b - r}A{r} {r} 0 0 1 {cx - r} {b - r}' + \
         f'C{cx - r} {top + h * .45} {cx - r * .5} {top + h * .3} {cx} {top}Z"/>'


def thermometer(cx: float, top: float, bottom: float) -> str:
  w, bulb = 5.5, 10
  y = bottom - bulb
  neck = y - math.sqrt(bulb ** 2 - w ** 2)
  return f'<path d="M{cx - w} {neck:.1f}V{top + w}A{w} {w} 0 0 1 {cx + w} {top + w}V{neck:.1f}A{bulb} {bulb} 0 1 1 {cx - w} {neck:.1f}Z"/>' + \
         f'<circle cx="{cx}" cy="{y}" r="3.5" fill="currentColor"/><path d="M{cx} {y}V{top + 14}"/>'


def gear_teeth(cy: float, sign: int) -> str:
  """what shows of a gear above (-1) or below (1) the banner"""
  edge, pts = 25., []
  for i in range(-3, 4):
    a = 2 * math.pi * i / 14
    pts += [(64 + r * math.sin(a + da), r * math.cos(a + da)) for da, r in ((-.17, 36), (-.105, 45), (.105, 45), (.17, 36))]
  pts = [p for p in pts if p[1] >= 23]
  pts = [(pts[0][0] - 1, edge - 2), *pts, (pts[-1][0] + 1, edge - 2)]
  return f'<polyline points="{points((x, cy + sign * y) for x, y in pts)}"/>'


ICONS = {
  "gearboxOilTemp": (gear_teeth(48, -1) + gear_teeth(48, 1) +
    '<path d="M18 25H110L125 48L110 71H18L3 48Z"/><g stroke-width="7" transform="translate(-2 0)">' +
    '<path d="M27 36H37Q46 36 46 45V51Q46 60 37 60H27Z"/><path d="M76 36H63Q56 36 56 42T63 48H69Q76 48 76 54T69 60H56"/>' +
    '<path d="M105 36H94Q86 36 86 44V52Q86 60 94 60H105V49H98"/></g>'),
  "engineOilTemp": ('<path d="M24 42H62L68 50L88 36L92 41L66 76H24Z"/><path d="M24 48H12Q6 48 6 54V58Q6 63 11 64L24 68"/>' +
    f'<path d="M42 42V32M31 31H53"/><g fill="currentColor" stroke="none">{drop(88, 54, 19)}</g>'),
  "coolantTemp": (thermometer(48, 6, 66) + '<path d="M61 16H72M61 28H72M61 40H72"/>' +
    '<path d="M6 62Q13 55 20 62T31 63M65 63Q70 56 76 62T90 62M6 82Q13 75 20 82T34 82T48 82T62 82T76 82T90 82"/>'),
  "relativePressure": ('<path d="M46 14H78V38H72A32 32 0 1 1 46 14Z"/><path d="M78 9H89V43H78Z"/><circle cx="42" cy="48" r="15"/>' +
    '<path d="M42 33V63M27 48H57M31.4 37.4L52.6 58.6M52.6 37.4L31.4 58.6" stroke-width="3.5"/>'),
  "intakeTemp": ('<path d="M6 34H40A11 11 0 1 0 29 23M6 50H56M6 66H36A10 10 0 1 1 26 76"/>' + thermometer(77, 14, 80)),
  "batteryVoltage": ('<rect x="8" y="28" width="80" height="52" rx="5"/>' +
    '<path d="M18 28V17H34V28M62 28V17H78V28M20 54H38M29 45V63M59 54H77"/>'),
  "fuelLiters": ('<path d="M16 86V18Q16 11 23 11H49Q56 11 56 18V86M8 86H64"/><rect x="25" y="21" width="22" height="19" rx="2"/>' +
    '<path d="M56 52H62Q69 52 69 59V69A7.5 7.5 0 0 0 84 69V36L70 20M84 44H78Q74 44 74 40V25"/>'),
}
# what the lines cover of the box: x, y, width, height
ICON_BOUNDS = {
  "gearboxOilTemp": (0, 0, 128, 96), "engineOilTemp": (3.5, 28.5, 91, 50), "coolantTemp": (3, 3.5, 90, 85), "relativePressure": (7.5, 6.5, 84, 76),
  "intakeTemp": (3.5, 10, 86, 77), "batteryVoltage": (5.5, 14.5, 85, 68), "fuelLiters": (5, 8.5, 82, 80),
}


def icon(key: str, cx: float, cy: float, width: float, height: float, color: str = ICON_COLOR) -> str:
  """as large as fits, centered"""
  x, y, w, h = ICON_BOUNDS[key]
  scale = min(width / w, height / h)
  return f'<g transform="translate({cx} {cy}) scale({scale:.4f}) translate({-x - w / 2} {-y - h / 2})" color="{color}" fill="none" ' + \
         f'stroke="{color}" stroke-width="5" stroke-linecap="round" stroke-linejoin="round">{ICONS[key]}</g>'


# *** faces, 0,0 is the center ***

def rings(*steps: tuple[float, str]) -> str:
  return "".join(f'<circle r="{r}" fill="{color}"/>' for r, color in steps)


def tick(dial: Dial, value: float, r0: float, r1: float, width: float, color: str) -> str:
  (x0, y0), (x1, y1) = (dial.point(r, dial.degrees(value)) for r in (r0, r1))
  return f'<path d="M{x0:.2f} {y0:.2f}L{x1:.2f} {y1:.2f}" stroke="{color}" stroke-width="{width}"/>'


def arc(dial: Dial, low: float, high: float, r: float, width: float, color: str) -> str:
  (x0, y0), (x1, y1) = (dial.point(r, dial.degrees(v)) for v in (low, high))
  large = int(dial.degrees(high) - dial.degrees(low) > 180)
  return f'<path d="M{x0:.2f} {y0:.2f}A{r} {r} 0 {large} 1 {x1:.2f} {y1:.2f}" stroke="{color}" stroke-width="{width}" fill="none"/>'


def ice(value: float) -> str:
  share = min(1., abs(value) / 1.5)
  return "#" + "".join(f"{round(a + (b - a) * share):02x}" for a, b in zip((205, 240, 255), (70, 205, 255), strict=True))


SMALL_RINGS = rings((117, "#3c3e44"), (114, "#121215"), (110, "#08080b"))


def small_temperature(key: str) -> str:
  t, dial = TEMPERATURES[key], temperature_dial(key, True)
  out = SMALL_RINGS + (arc(dial, t.low, t.blue, 86, 11, BLUE) if t.blue is not None else "") + arc(dial, t.red, t.high, 86, 11, RED)
  for i in range(round((t.high - t.low) / t.step * 2) + 1):
    out += tick(dial, t.low + i * t.step / 2, *((77, 96, 5) if i % 2 == 0 else (82, 91, 3)), PALE)
  return out + icon(key, 0, 82, 64, 44)


def page_temperature(key: str) -> str:
  t, dial = TEMPERATURES[key], temperature_dial(key, False)
  out = rings((218, "#222226"), (214, "#3c3d42"), (210, "#18181c"), (201, "#686970"), (198, "#1e1e22"), (192, "#08080b"))
  out += (arc(dial, t.low, t.blue, 123.5, 22, BLUE) if t.blue is not None else "") + arc(dial, t.red, t.high, 123.5, 22, RED)
  for i in range(round((t.high - t.low) / t.step * 2) + 1):
    out += tick(dial, t.low + i * t.step / 2, *((108, 140, 10) if i % 2 == 0 else (115, 133, 5)), PALE)
  return out


def small_boost(vacuum: bool) -> str:
  out = SMALL_RINGS
  for i in range(-2 if vacuum else 0, 5):
    out += tick(SMALL_BOOST_DIAL, i / 2, *((77, 96, 5) if i % 2 == 0 else (82, 91, 3)), ice(i / 2))
  return out + icon("relativePressure", 0, 82, 64, 44)


def page_boost(vacuum: bool) -> str:
  out = rings((218, "#282a30"), (215, "#5c606a"), (211, "#1e1f24"), (200, "#0e0f12"), (197, "#0a2a54"), (193, "#081830"), (188, "#070c16"), (182, "#06080c"))
  for i in range(-10 if vacuum else 0, 21):
    out += tick(BOOST_DIAL, i / 10, *((160, 188, 9) if i % 5 == 0 else (174, 188, 4)), ice(i / 10))
  return out


def page_rpm() -> str:
  out = rings((218, "#1c2226"), (214, "#46545c"), (211, "#0e1215"), (198, "#283238"), (196, "#07090b"))
  for i in range(round(RPM_DIAL.high / RPM_TICK) + 1):
    out += tick(RPM_DIAL, i * RPM_TICK, *((RPM_TICKS[0], RPM_TICKS[1], 11, "#dee0de") if i % 5 == 0 else (162, RPM_TICKS[1], 5, "#a5aaaa")))
  return out


def page_fuel() -> str:
  out = rings((218, "#5a5d60"), (215, "#96999c"), (211, "#cdd0d3"), (205, "#a5a8ab"), (201, "#5f6265"), (197, "#0c0d0f"))
  out += arc(FUEL_DIAL, 0, 1, FUEL_DIAL.radius, 9, PALE) + arc(FUEL_DIAL, 0, 1 / 8, FUEL_DIAL.radius, 9, ORANGE)
  for i in range(9):
    major = i % 4 == 0
    out += tick(FUEL_DIAL, i / 8, 156 if major else 169, 190, 9 if major else 5, ORANGE if i <= 1 else PALE)
  return out + icon("fuelLiters", 0, -76, 56, 56, "#ffffff")


def pictures() -> dict[str, tuple[int, int, str]]:
  """name: width, height, SVG with its center at 0,0"""
  page, small = 2 * PAGE_RADIUS + 4, 2 * SMALL_RADIUS + 4
  out = {
    "small_relativePressure": (small, small, small_boost(False)), "small_relativePressure_vacuum": (small, small, small_boost(True)),
    "page_relativePressure": (page, page, page_boost(False)), "page_relativePressure_vacuum": (page, page, page_boost(True)),
    "page_engineRpm": (page, page, page_rpm()), "page_fuelLiters": (page, page, page_fuel()),
    "icon_batteryVoltage": (72, 58, icon("batteryVoltage", 0, 0, 72, 58)),
  }
  for key in TEMPERATURES:
    out |= {f"small_{key}": (small, small, small_temperature(key)), f"page_{key}": (page, page, page_temperature(key))}
    width = 96 if key == "gearboxOilTemp" else 72
    out[f"icon_{key}"] = (width, 72, icon(key, 0, 0, width, 72))
  return out


def main() -> None:
  from playwright.sync_api import sync_playwright  # ty: ignore[import-not-found]
  OUT.mkdir(exist_ok=True)
  with sync_playwright() as p:
    browser = p.chromium.launch()
    page = browser.new_page(viewport={"width": 500, "height": 500})
    for name, (w, h, body) in pictures().items():
      page.set_content(f'<body style="margin:0"><svg xmlns="http://www.w3.org/2000/svg" width="{w}" height="{h}" style="display:block" ' +
                       f'viewBox="{-w / 2} {-h / 2} {w} {h}">{body}</svg>')
      page.screenshot(path=str(OUT / f"{name}.png"), omit_background=True, clip={"x": 0, "y": 0, "width": w, "height": h})
    browser.close()


if __name__ == "__main__":
  main()
