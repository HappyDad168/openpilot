# Derived from dragonpilot 0.11.1. Non-commercial use only, see openpilot/dragonpilot/LICENSE.md
"""Add-on radar on CAN bus 1, see https://github.com/eFiniLan/openpilot-ext-radar-addon"""
from opendbc.can import CANParser
from opendbc.car import structs
from opendbc.car.interfaces import RadarInterfaceBase

RADAR_BUS = 1
CYCLE_START, OBJECT = 0x60A, 0x60B
DREL_OFFSET = -1.52  # m
MAX_LAT_DIST = 3.8 * 1.5  # m, our lane and the two next to it
CLASS_POINT, DYNPROP_ONCOMING = 0, 2

PUBLISH_STEP = 5  # 20 Hz, card runs at 100 Hz
HOLD_FRAMES = 33  # keep a track this long after it was last seen


class RadarInterface(RadarInterfaceBase):
  def __init__(self, CP):
    super().__init__(CP)
    self.radar_cp = CANParser('u_radar', [("Status", float('nan')), ("ObjectData", float('nan'))], RADAR_BUS)
    self.last_seen: dict[int, int] = {}

  def update(self, can_strings):
    self.frame += 1
    updated = self.radar_cp.update(can_strings)
    if OBJECT in updated:
      objs = self.radar_cp.vl_all['ObjectData']
      for track_id, dist_long, dist_lat, v_rel, dyn_prop, obj_class in zip(objs['ID'], objs['DistLong'], objs['DistLat'],
                                                                           objs['VRelLong'], objs['DynProp'], objs['Class'], strict=True):
        track_id = int(track_id)
        if obj_class == CLASS_POINT or dyn_prop == DYNPROP_ONCOMING or abs(dist_lat) > MAX_LAT_DIST:
          self.pts.pop(track_id, None)
          continue
        if track_id not in self.pts:
          self.pts[track_id] = structs.RadarData.RadarPoint(trackId=track_id)
        self.pts[track_id].dRel = dist_long + DREL_OFFSET
        self.pts[track_id].yRel = -dist_lat
        self.pts[track_id].vRel = v_rel
        self.last_seen[track_id] = self.frame

    if self.frame % PUBLISH_STEP != 0:
      return None
    # also clears everything when the radar goes quiet, radard then uses vision
    self.pts = {i: pt for i, pt in self.pts.items() if self.frame - self.last_seen[i] <= HOLD_FRAMES}
    return structs.RadarData(points=list(self.pts.values()))
