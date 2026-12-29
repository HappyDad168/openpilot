# Derived from dragonpilot 0.11.1. Non-commercial use only, see openpilot/dragonpilot/LICENSE.md
import socket
import time

import raylib_nb as rl

from openpilot.common.qrcode import make_texture
from openpilot.dragonpilot.dashy import PORT

IP_REFRESH_INTERVAL = 5.  # s


def dashy_url() -> str | None:
  """The address of the interface with the default route, or of the hotspot"""
  for target in ("8.8.8.8", "192.168.43.255"):
    with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as s:
      try:
        s.setsockopt(socket.SOL_SOCKET, socket.SO_BROADCAST, 1)
        s.connect((target, 80))  # sends nothing
        return f"http://{s.getsockname()[0]}:{PORT}"
      except OSError:
        continue
  return None


class DashyQR:
  def __init__(self):
    self._texture: rl.Texture | None = None
    self._url: str | None = None
    self._last_check = float('-inf')

  def texture(self) -> rl.Texture | None:
    now = time.monotonic()
    if now - self._last_check >= IP_REFRESH_INTERVAL:
      self._last_check = now
      if (url := dashy_url()) != self._url:
        if self._texture is not None:
          rl.unload_texture(self._texture)
        self._texture = make_texture(url) if url is not None else None
        self._url = url
    return self._texture
