# Derived from dragonpilot 0.11.1. Non-commercial use only, see openpilot/dragonpilot/LICENSE.md
"""The drive state that Dashy's web page draws.

The page is dragonpilot's own, so the keys keep the names messages had in openpilot 0.11."""
from openpilot.cereal import log
from openpilot.common.constants import CV

SERVICES = ['carState', 'selfdriveState', 'selfdriveStateExt', 'radarState', 'radarTracks', 'modelV2', 'deviceState', 'extrinsicsCalibration',
            'carParams', 'narrowRoadCameraState']
SET_SPEED_NA = 255
M_TO_FT = 3.28084
MIN_TRACK_V_REL = 0.5  # m/s
DOWNSAMPLE = 2
THERMAL = {log.DeviceState.ThermalStatus.ok: 'green', log.DeviceState.ThermalStatus.overheated: 'red'}


def _speed(v: float, is_metric: bool) -> float:
  return max(0., v * (CV.MS_TO_KPH if is_metric else CV.MS_TO_MPH))


def _line(line) -> dict:
  return {axis: list(getattr(line, axis))[::DOWNSAMPLE] for axis in 'xyz'}


def car_state(CS, is_metric: bool) -> dict:
  v_cruise = CS.vCruiseCluster if 0 < CS.vCruiseCluster < SET_SPEED_NA else CS.vCruise
  if not 0 < v_cruise < SET_SPEED_NA:
    set_speed = SET_SPEED_NA
  else:
    set_speed = round(v_cruise if is_metric else v_cruise * CV.KPH_TO_MPH)
  return {
    'vEgo': CS.vEgo, 'vEgoCluster': CS.vEgoCluster, 'aEgo': CS.aEgo, 'gearShifter': str(CS.gearShifter), 'steeringAngleDeg': CS.steeringAngleDeg,
    'steeringPressed': CS.steeringPressed, 'gasPressed': CS.gasPressed, 'leftBlinker': CS.leftBlinker, 'rightBlinker': CS.rightBlinker,
    'leftBlindspot': CS.leftBlindspot, 'rightBlindspot': CS.rightBlindspot, 'cruiseEnabled': CS.cruiseState.enabled, 'setSpeed': set_speed,
    'speedDisplay': f"{_speed(CS.vEgo, is_metric):.0f}", 'speedClusterDisplay': f"{_speed(CS.vEgoCluster or CS.vEgo, is_metric):.0f}",
    'speedUnit': 'km/h' if is_metric else 'mph',
  }


def lead(ld, v_ego: float, is_metric: bool) -> dict:
  ret = {'status': ld.present, 'dRel': ld.dRel, 'yRel': ld.yRel, 'vRel': ld.vRel, 'distValue': '--', 'distUnit': '', 'speedValue': '--', 'speedUnit': '',
         'ttcValue': '—', 'ttcUnit': 's', 'ttcUrgent': False}
  if ld.present:
    ret |= {'distValue': f"{ld.dRel if is_metric else ld.dRel * M_TO_FT:.1f}", 'distUnit': 'm' if is_metric else 'ft',
            'speedValue': f"{_speed(v_ego + ld.vRel, is_metric):.1f}", 'speedUnit': 'km/h' if is_metric else 'mph'}
    if v_ego > 0 and ld.dRel / v_ego < 5.:  # time gap
      ret |= {'ttcValue': f"{ld.dRel / v_ego:.1f}", 'ttcUrgent': True}
  return ret


def device_state(ds, is_metric: bool) -> dict:
  temp = ds.maxTempC if is_metric else ds.maxTempC * 9 / 5 + 32
  return {
    'cpuUsagePercent': list(ds.cpuUsagePercent), 'gpuUsagePercent': ds.gpuUsagePercent, 'memoryUsagePercent': ds.memoryUsagePercent,
    'freeSpacePercent': ds.freeSpacePercent, 'maxTempC': ds.maxTempC, 'thermalStatus': THERMAL.get(ds.thermalStatus.raw, 'danger'),
    'fanSpeedPercentDesired': ds.fanSpeedPercentDesired, 'powerDrawW': ds.powerDrawW, 'deviceType': str(ds.deviceType),
    'tempDisplay': f"{temp:.0f}°" if ds.maxTempC > 0 else '--',
  }


def dashy_state(sm, is_metric: bool) -> dict | None:
  """None until there's something to draw"""
  if not all(sm.seen[s] for s in ('carState', 'modelV2', 'selfdriveState')):
    return None
  CS, ss, model, rs, cal = sm['carState'], sm['selfdriveState'], sm['modelV2'], sm['radarState'], sm['extrinsicsCalibration']
  lead_tracks = [ld.radarTrackId for ld in (rs.leadOne, rs.leadTwo) if ld.present]
  return {
    'ts': sm.logMonoTime['carState'],
    'display': {'isMetric': is_metric, 'speedUnit': 'km/h' if is_metric else 'mph', 'distanceUnit': 'km' if is_metric else 'mi'},
    'carState': car_state(CS, is_metric),
    'selfdriveState': {'enabled': ss.enabled, 'activeOverride': 0, 'experimentalMode': False, 'alertText1': ss.alertText1, 'alertText2': ss.alertText2,
                       'alertSize': str(ss.alertSize), 'alertStatus': str(ss.alertStatus)},
    'radarState': {'leadOne': lead(rs.leadOne, CS.vEgo, is_metric), 'leadTwo': lead(rs.leadTwo, CS.vEgo, is_metric)},
    'liveTracks': {'points': [{'d': pt.dRel, 'y': pt.yRel, 'v': pt.vRel, 'm': True} for pt in sm['radarTracks'].points
                              if pt.trackId not in lead_tracks and abs(pt.vRel) >= MIN_TRACK_V_REL]},
    'modelV2': {'position': _line(model.position), 'laneLines': [_line(ll) for ll in model.laneLines], 'laneLineProbs': list(model.laneLineProbs),
                'roadEdges': [_line(e) for e in model.roadEdges], 'roadEdgeStds': list(model.roadEdgeStds)},
    'longitudinalPlan': {'allowThrottle': True},
    'deviceState': device_state(sm['deviceState'], is_metric),
    'liveCalibration': {'rpyCalib': list(cal.rpyCalib), 'calStatus': str(cal.calStatus), 'height': list(cal.height)},
    'carParams': {'openpilotLongitudinalControl': sm['carParams'].openpilotLongitudinalControl},
    'controlsStateExt': {'alkaActive': sm['selfdriveStateExt'].alkaActive},
    'roadCameraState': sm.valid['narrowRoadCameraState'],
  }
