# dp: the last minutes of the voltage that the device measures, for the chart in gauges.py. Kept in memory only
from collections import deque

import numpy as np

DURATION = 300.  # s
MAX_GAP = 3.  # s, without a value for longer interrupts the line


class VoltageHistory:
  def __init__(self):
    self._samples: deque[tuple[float, float]] = deque()  # seconds, volts

  def add(self, volts: float, now: float) -> None:
    if volts > 0.:
      self._samples.append((now, volts))
    while self._samples and now - self._samples[0][0] > DURATION:
      self._samples.popleft()

  def lines(self, now: float) -> list[np.ndarray]:
    """seconds ago and volts, one array for each part without a gap"""
    samples = np.array([s for s in self._samples if now - s[0] <= DURATION]).reshape(-1, 2)
    parts = np.split(samples, np.flatnonzero(np.diff(samples[:, 0]) > MAX_GAP) + 1)
    return [np.column_stack((now - p[:, 0], p[:, 1])) for p in parts if len(p) > 1]


voltage_history = VoltageHistory()  # ui_state fills it, also while the gauges aren't shown
