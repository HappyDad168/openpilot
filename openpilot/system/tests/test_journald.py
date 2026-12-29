import json
import os
import subprocess
import tempfile
import time
from multiprocessing import Process
from pathlib import Path
from unittest.mock import patch

from openpilot.cereal import messaging
from openpilot.common.test import OpenpilotTestCase
from openpilot.system import journald

LINES = """\
2026-12-29T18:15:01.123456+08:00 6 kernel: [   12.3] usb 1-1: new device
2026-12-29T18:15:02.000001+08:00 3 networkd[812]: scan failed: timeout
2026-12-29T18:15:03.5+08:00 5 comma:
"""


def run_journald(path, journalctl):
  which = shutil_which if journalctl is None else lambda name: journalctl
  with patch.object(journald, "SYSLOG", path), patch.object(journald.shutil, "which", which), patch.object(journald, "RETRY_TIME", .1):
    journald.main()


def shutil_which(name):
  return None


class TestJournald(OpenpilotTestCase):
  def setUp(self):
    super().setUp()
    d = tempfile.TemporaryDirectory()
    self.addCleanup(d.cleanup)
    self.dir = Path(d.name)
    self.log = self.dir / "messages"
    self.sock = messaging.sub_sock("operatingSystemLog", timeout=100)

  def start(self, journalctl=None):
    p = Process(target=run_journald, args=(str(self.log), journalctl))
    p.start()
    self.addCleanup(p.join)
    self.addCleanup(p.terminate)
    return p

  def receive(self, count, timeout=8.):
    out, end = [], time.monotonic() + timeout
    while len(out) < count and time.monotonic() < end:
      if (msg := messaging.recv_one(self.sock)) is not None:
        out.append(msg.operatingSystemLog)
    return out

  def test_parse(self):
    kernel, networkd, empty = (journald.parse_syslog(line) for line in LINES.splitlines())
    assert kernel == {'__REALTIME_TIMESTAMP': '1798539301123456', 'PRIORITY': '6', 'SYSLOG_IDENTIFIER': 'kernel', 'MESSAGE': '[   12.3] usb 1-1: new device'}
    assert networkd['_PID'] == '812' and networkd['MESSAGE'] == 'scan failed: timeout'
    assert empty['SYSLOG_IDENTIFIER'] == 'comma'
    for bad in ("", "x", "tail: /var/log/messages has been replaced", "notatime 6 kernel: x"):
      assert journald.parse_syslog(bad) is None

  def test_without_journalctl(self):
    p = self.start()
    time.sleep(.5)  # for the socket
    self.log.write_text(LINES)
    entries = self.receive(3)
    assert [e.tag for e in entries] == ["kernel", "networkd", "comma"]
    assert entries[1].pid == 812 and entries[1].priority == 3 and json.loads(entries[1].message)["MESSAGE"] == "scan failed: timeout"
    # rotated like on the device
    os.rename(self.log, self.dir / "messages.1")
    self.log.write_text("2026-12-29T18:16:00.0+08:00 6 after: rotation\n")
    assert [e.tag for e in self.receive(1)] == ["after"]
    assert p.is_alive()

  def test_never_ends(self):
    p = self.start()  # neither a journal nor a file
    time.sleep(.5)
    assert p.is_alive()
    self.log.write_text(LINES)
    assert len(self.receive(3)) == 3 and p.is_alive()

  def test_command_missing(self):
    p = self.start(journalctl="/nonexistent")  # found, but can't be started
    with patch.dict(os.environ, {"PATH": "/nonexistent"}):
      q = self.start(journalctl="/nonexistent")
    time.sleep(1.)
    assert p.is_alive() and q.is_alive()

  def test_unreadable_bytes(self):
    p = self.start()
    time.sleep(.5)
    self.log.write_bytes(b"2026-12-29T18:15:01+08:00 6 kernel: \xff\xfe\n")
    assert len(self.receive(1)) == 1 and p.is_alive()

  def test_command_is_available(self):
    assert subprocess.run(["tail", "--version"], capture_output=True).returncode == 0
