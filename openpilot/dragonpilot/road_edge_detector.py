# Ported from dragonpilot 0.11.1 (rav4kumar, Rick Lan, dragonpilot community).
# Non-commercial use only, see openpilot/dragonpilot/LICENSE.md
import numpy as np

NEARSIDE_PROB = 0.2
EDGE_PROB = 0.35


class RoadEdgeDetector:
  """Flags a side as road edge when the edge is confident and there is no lane line beyond our own lane."""
  def __init__(self, enabled: bool = False):
    self.enabled = enabled
    self.left_edge_detected = False
    self.right_edge_detected = False

  def update(self, road_edge_stds, lane_line_probs) -> None:
    if not self.enabled:
      return

    left_edge_prob = np.clip(1.0 - road_edge_stds[0], 0.0, 1.0)
    right_edge_prob = np.clip(1.0 - road_edge_stds[1], 0.0, 1.0)
    left_nearside_prob = lane_line_probs[0]
    right_nearside_prob = lane_line_probs[3]

    self.left_edge_detected = bool(left_edge_prob > EDGE_PROB and left_nearside_prob < NEARSIDE_PROB and
                                   right_nearside_prob >= left_nearside_prob)
    self.right_edge_detected = bool(right_edge_prob > EDGE_PROB and right_nearside_prob < NEARSIDE_PROB and
                                    left_nearside_prob >= right_nearside_prob)
