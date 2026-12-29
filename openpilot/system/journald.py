#!/usr/bin/env python3
import datetime
import json
import os
import re
import shutil
import subprocess
import time

import openpilot.cereal.messaging as messaging
from openpilot.common.swaglog import cloudlog

# dp: the comma 3's AGNOS has runit instead of systemd, and no journal. rsyslog writes everything to this file,
# see /etc/rsyslog.conf there: time, severity, tag with an optional pid, and the message
SYSLOG = "/var/log/messages"
SYSLOG_LINE = re.compile(r"(\S+) ([0-7]) ([^\s\[:]+)(?:\[(\d+)\])?:? ?(.*)")
RETRY_TIME = 5.  # s


def parse_syslog(line: str) -> dict | None:
  """a line of the file with the journal's names"""
  if (match := SYSLOG_LINE.fullmatch(line)) is None:
    return None
  timestamp, priority, tag, pid, text = match.groups()
  try:
    ts = datetime.datetime.fromisoformat(timestamp).timestamp()
  except ValueError:
    return None
  kv = {'__REALTIME_TIMESTAMP': str(int(ts * 1e6)), 'PRIORITY': priority, 'SYSLOG_IDENTIFIER': tag, 'MESSAGE': text}
  return kv | ({'_PID': pid} if pid else {})


def log_command() -> tuple[list[str], bool] | None:
  """the command that prints new log lines, and whether they are the journal's JSON"""
  if shutil.which('journalctl') is not None:
    return ['journalctl', '-f', '-o', 'json'], True
  if os.path.exists(SYSLOG):
    return ['tail', '-n', '10', '-F', SYSLOG], False  # by name, the file is replaced when it's full
  return None


def follow(pm: messaging.PubMaster, cmd: list[str], is_json: bool) -> None:
  proc = subprocess.Popen(cmd, stdout=subprocess.PIPE, text=True, errors='replace')
  assert proc.stdout is not None
  try:
    for line in proc.stdout:
      line = line.strip()
      if not line:
        continue
      try:
        kv = json.loads(line) if is_json else parse_syslog(line)
      except json.JSONDecodeError:
        cloudlog.exception("failed to parse journalctl output")
        continue
      if kv is None:
        continue

      msg = messaging.new_message('operatingSystemLog')
      entry = msg.operatingSystemLog
      entry.ts = int(kv.get('__REALTIME_TIMESTAMP', 0))
      entry.message = json.dumps(kv)
      if '_PID' in kv:
        entry.pid = int(kv['_PID'])
      if 'PRIORITY' in kv:
        entry.priority = int(kv['PRIORITY'])
      if 'SYSLOG_IDENTIFIER' in kv:
        entry.tag = kv['SYSLOG_IDENTIFIER']

      pm.send('operatingSystemLog', msg)
  finally:
    proc.terminate()
    proc.wait()


def main():
  pm = messaging.PubMaster(['operatingSystemLog'])
  # dp: this is only for the logs. openpilot can't be engaged when it isn't running, so it never ends by itself
  while True:
    try:
      if (command := log_command()) is not None:
        follow(pm, *command)
    except Exception:
      cloudlog.exception("system log")
    time.sleep(RETRY_TIME)


if __name__ == '__main__':
  main()
