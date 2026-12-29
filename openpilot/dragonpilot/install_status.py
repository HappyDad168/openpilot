#!/usr/bin/env python3
"""Says on the comma 3's screen which install step is running, so that a long download doesn't look like a brick.

launch_chffrplus.sh runs this beside the AGNOS update and the model download, which otherwise show only the logo. It has
to work on stock AGNOS 12.8 and before any LFS file is there, so it uses nothing from openpilot. It only watches: the
install never waits for it, and goes on if it fails.
"""
import math
import os
import re
import signal
import sys
import time
from collections.abc import Callable
from pathlib import Path
from typing import Any, NamedTuple

ROOT = Path(__file__).resolve().parents[2]
FONT_PATH = Path(__file__).resolve().parent / "install_status.otf"
BUILT_MARKER = Path("/data/dp_install_done")  # set after the first build. later ones aren't part of an install

WIDTH, HEIGHT = 2160, 1080
MARGIN = 80
TITLE_SIZE, DETAIL_SIZE = 56, 38
TITLE_BOTTOM, DETAIL_BOTTOM = 170, 88  # from the bottom edge, below the build's progress bar
STALL_TIME = 45.  # s without a change before we say that the network may be gone

KEEP_POWER = "請勿拔電"
OFFLINE = "等待網路中，連上後會自動繼續"


class Status(NamedTuple):
  title: str
  detail: str
  progress: int | None = None
  network: bool = True  # this part needs the network, so no change may mean that it's gone


def agnos_status(log: str) -> Status:
  """from what agnos.py printed so far"""
  title = "步驟 2／4  更新系統 AGNOS"
  detail = f"{KEEP_POWER}，完成後會自動重開"
  if "Verification succeeded" in log:
    return Status(title, "即將自動重開", 100, network=False)
  steps = re.findall(r"^Installing (\w+): (\d+)$|(Failed to download)|(AGNOS ready)", log, re.MULTILINE)
  if not steps:
    return Status(title, detail)
  name, percent, failed, ready = steps[-1]
  if failed:
    done = [s for s in steps if s[0]]
    return Status(title, OFFLINE, _agnos_progress(*done[-1][:2]) if done else None)
  if ready or (name == "system" and percent == "100"):
    return Status(title, f"正在檢查寫入結果，{detail}", 100, network=False)
  return Status(title, detail, _agnos_progress(name, percent))


def _agnos_progress(name: str, percent: str) -> int:
  # the boot image is tiny next to the system image
  return min(int(percent), 100) * 2 // 100 if name == "boot" else 2 + min(int(percent), 100) * 98 // 100


def models_status(done: int, total: int) -> Status:
  title = "步驟 3／4  下載駕駛模型"
  if total <= 0:
    return Status(title, KEEP_POWER)
  done = min(done, total)
  if done == total:
    return Status(title, f"正在檢查檔案，{KEEP_POWER}", 100, network=False)
  return Status(title, f"{KEEP_POWER}  {done / 1e6:.0f}／{total / 1e6:.0f} MB", done * 100 // total)


def build_status(progress: int, first: bool) -> Status:
  if first:
    return Status("步驟 4／4  編譯程式", f"第一次比較久，{KEEP_POWER}", progress, network=False)
  return Status("編譯程式", KEEP_POWER, progress, network=False)


def disk_usage(path: Path) -> int:
  """bytes written so far. downloads are preallocated, so their size says nothing"""
  used = 0
  for directory, _, files in os.walk(path):
    for name in files:
      try:
        st = os.stat(os.path.join(directory, name))
      except OSError:
        continue  # moved into place meanwhile
      used += min(st.st_blocks * 512, st.st_size)
  return used


def agnos_reader(log_path: str) -> Callable[[], Status]:
  def read() -> Status:
    try:
      return agnos_status(Path(log_path).read_text(errors="replace"))
    except OSError:
      return agnos_status("")
  return read


def models_reader() -> Callable[[], Status]:
  total, store = 0, ROOT / ".git/lfs/objects"
  try:
    os.chdir(ROOT)  # lfs.py asks git where it is
    sys.path.insert(0, str(ROOT))
    import lfs
    store = lfs.STORE
    total = sum(size for _, size in lfs.pointers_for_index())
  except Exception as e:
    print(f"no download size: {e}")
  return lambda: models_status(disk_usage(store), total)


class Stall:
  """notices when a download stands still"""
  def __init__(self, now: float):
    self._last: Status | None = None
    self._since = now

  def update(self, status: Status, now: float) -> Status:
    if status != self._last or not status.network:
      self._last, self._since = status, now
    return status._replace(detail=OFFLINE) if now - self._since > STALL_TIME else status


def elapsed_text(seconds: float) -> str:
  minutes, seconds = divmod(int(seconds), 60)
  return f"已進行 {minutes}:{seconds:02}"


def load_font(rl: Any):
  chars = sorted(set(range(32, 127)) | {ord(c) for c in Path(__file__).read_text(encoding="utf-8") if ord(c) > 126})
  if rl.__name__ == "raylib_nb":
    return rl.load_font_ex(FONT_PATH.as_posix(), TITLE_SIZE, chars, len(chars))
  array = rl.ffi.new("int[]", chars)  # pyray takes a C pointer
  return rl.load_font_ex(FONT_PATH.as_posix(), TITLE_SIZE, rl.ffi.cast("int *", array), len(chars))


def draw_status(rl: Any, font, status: Status, elapsed: float, height: int = HEIGHT):
  """two lines at the bottom left. the running clock shows that it's alive"""
  white, gray = rl.Color(255, 255, 255, 230), rl.Color(170, 170, 170, 255)
  title = status.title if status.progress is None else f"{status.title}  {status.progress}%"
  rl.draw_text_ex(font, f"{status.detail}  {elapsed_text(elapsed)}", rl.Vector2(MARGIN, height - DETAIL_BOTTOM), DETAIL_SIZE, 0, gray)
  rl.draw_text_ex(font, title, rl.Vector2(MARGIN, height - TITLE_BOTTOM), TITLE_SIZE, 0, white)


def draw_background(rl: Any, status: Status, t: float):
  # turning dots and a bar. the usual images are still in LFS
  for i in range(8):
    angle = i * math.pi / 4
    alpha = 60 + 195 * ((i - int(t * 8)) % 8) // 7
    rl.draw_circle(int(WIDTH / 2 + 110 * math.cos(angle)), int(HEIGHT / 2 - 60 + 110 * math.sin(angle)), 16, rl.Color(255, 255, 255, alpha))
  if status.progress is not None:
    x, y, w = (WIDTH - 1000) // 2, HEIGHT // 2 + 130, 1000
    rl.draw_rectangle(x, y, w, 20, rl.Color(55, 55, 55, 255))
    rl.draw_rectangle(x, y, w * status.progress // 100, 20, rl.Color(255, 255, 255, 255))


def main(step: str, log_path: str = ""):
  stop = []
  for sig in (signal.SIGTERM, signal.SIGINT, signal.SIGHUP):
    signal.signal(sig, lambda *_: stop.append(True))
  parent = os.getppid()
  start = time.monotonic()

  import pyray
  rl: Any = pyray
  read = agnos_reader(log_path) if step == "agnos" else models_reader()
  if stop:
    return
  rl.init_window(WIDTH, HEIGHT, "Install status")
  rl.set_target_fps(10)
  font = load_font(rl)
  stall, last_read, status = Stall(start), 0., read()
  try:
    # don't outlive the launch script
    while not stop and os.getppid() == parent and not rl.window_should_close():
      now = time.monotonic()
      if now - last_read > 1.:
        status, last_read = stall.update(read(), now), now
      rl.begin_drawing()
      rl.clear_background(rl.Color(0, 0, 0, 255))
      draw_background(rl, status, now)
      draw_status(rl, font, status, now - start)
      rl.end_drawing()
  finally:
    rl.close_window()  # gives the display back


if __name__ == "__main__":
  main(*sys.argv[1:])
