import os
import re
import signal
import subprocess
import tempfile
import time
from pathlib import Path

from openpilot.common.basedir import BASEDIR
from openpilot.common.test import OpenpilotTestCase
from openpilot.dragonpilot import install_status as s

LAUNCH = Path(BASEDIR) / "launch_chffrplus.sh"


def _launch(tmp_path, status_script, agnos_failures=1):
  """the real AGNOS step of the launch script, with everything outside of it faked"""
  d = tmp_path / "op"
  comma = d / "openpilot/common/hardware/comma"
  comma.mkdir(parents=True)
  (d / "openpilot/dragonpilot").mkdir()
  (d / "openpilot/system/hardware/comma").mkdir(parents=True)
  (d / "openpilot/system/hardware/comma/agnos_tici.json").write_text("[]")
  (d / "openpilot/dragonpilot/install_status.py").write_text(status_script)
  (comma / "agnos.py").write_text(f"""
import sys, pathlib
if sys.argv[1] == '--verify': sys.exit(1)
n = pathlib.Path({str(tmp_path / 'tries')!r}); tries = int(n.read_text()) if n.exists() else 0
n.write_text(str(tries + 1)); print('Installing system: 5', flush=True)
sys.exit(1 if tries < {agnos_failures} else 0)
""")
  (tmp_path / "model").write_text("comma tici")
  (tmp_path / "VERSION").write_text("12.8")
  source = LAUNCH.read_text()
  functions = source[source.index("# dp: say on the comma 3's screen"):source.index("function launch {")]
  functions = functions.replace("/sys/firmware/devicetree/base/model", str(tmp_path / "model")).replace("/VERSION", str(tmp_path / "VERSION"))
  functions = functions.replace("/tmp/dp_agnos.log", str(tmp_path / "agnos.log")).replace("sleep 5", "sleep 0.1")
  script = f"""
DIR={d}; AGNOS_VERSION=20.8
function sudo {{
  if [ "$1" = reboot ]; then
    [ -n "$DP_STATUS_PID" ] && kill -0 "$DP_STATUS_PID" 2>/dev/null && echo STATUS_ALIVE
    dp_status_stop; echo REBOOT; exit 0
  fi
  case "$1" in rm|abctl) ;; *) "$@" ;; esac
}}
{functions}
agnos_init
"""
  return subprocess.run(["bash", "-c", script], capture_output=True, encoding="utf8", timeout=30)


class TestInstallStatus(OpenpilotTestCase):
  def tmp(self) -> Path:
    d = tempfile.TemporaryDirectory()
    self.addCleanup(d.cleanup)
    return Path(d.name)

  def test_agnos_progress_only_goes_up(self):
    log, seen = "ERROR:agnos:Verification failed. Flashing AGNOS\n", []
    assert s.agnos_status(log).progress is None
    for name in ("boot", "system"):
      for p in range(1, 101):
        log += f"Installing {name}: {p}\n"
        seen.append(s.agnos_status(log).progress)
    assert seen == sorted(seen)
    assert seen[0] == 0 and seen[-1] == 100

  def test_agnos_end_and_retry(self):
    log = "Installing system: 40\n"
    at_40 = s.agnos_status(log)
    retry = s.agnos_status(log + "INFO:agnos:Failed to download system, retrying (0)\n")
    assert retry.detail == s.OFFLINE and retry.progress == at_40.progress
    assert s.agnos_status(log + "INFO:agnos:Failed to download system, retrying (0)\nInstalling system: 1\n").detail != s.OFFLINE
    assert "檢查" in s.agnos_status("Installing system: 100\n").detail
    assert "即將自動重開" in s.agnos_status("Installing system: 100\nWARNING:agnos:Verification succeeded. Swapping to slot 1\n").detail

  def test_agnos_messages_match_agnos_py(self):
    source = (Path(BASEDIR) / "openpilot/common/hardware/comma/agnos.py").read_text()
    for text in ("Installing {partition['name']}: {p}", "Failed to download", "AGNOS ready", "Verification succeeded"):
      assert text in source

  def test_agnos_log_missing(self):
    assert s.agnos_reader("/nonexistent/log")().progress is None

  def test_models_status(self):
    assert s.models_status(0, 0).progress is None
    assert s.models_status(50, 200).progress == 25
    assert s.models_status(300, 200).progress == 100

  def test_disk_usage_ignores_preallocated(self):
    tmp_path = self.tmp()
    with open(tmp_path / "object", "wb") as f:
      f.truncate(50_000_000)
    assert s.disk_usage(tmp_path) < 1_000_000
    (tmp_path / "small").write_bytes(b"x" * 10)
    assert s.disk_usage(tmp_path / "gone") == 0

  def test_stall(self):
    stall, status = s.Stall(0.), s.models_status(1, 10)
    assert stall.update(status, 1.) == status
    assert stall.update(status, 1. + s.STALL_TIME + 1).detail == s.OFFLINE
    assert stall.update(s.models_status(2, 10), 60.).detail != s.OFFLINE
    checking = s.models_status(10, 10)
    stall.update(checking, 61.)
    assert stall.update(checking, 999.).detail != s.OFFLINE

  def test_font_has_every_character(self):
    try:
      from fontTools.ttLib import TTFont
    except ImportError:
      self.skipTest("needs fontTools")
    cmap = TTFont(s.FONT_PATH).getBestCmap() or {}
    text = Path(s.__file__).read_text(encoding="utf-8")
    assert not [c for c in text if ord(c) >= 32 and ord(c) not in cmap]
    assert "\u3000" not in text  # raylib 5.5 on AGNOS 12.8 draws it without a width

  def test_plain_files_in_git(self):
    # they are needed before any LFS file is there
    out = subprocess.check_output(["git", "check-attr", "filter", str(s.FONT_PATH)], cwd=BASEDIR, encoding="utf8")
    assert out.strip().endswith("unset")
    assert s.FONT_PATH.read_bytes()[:4] == b"OTTO"

  def test_install_goes_on_whatever_the_status_does(self):
    for status_script, alive in (("import time; time.sleep(60)", True), ("raise SystemExit(1)", False), ("syntax error", False),
                                 ("import signal, time; signal.signal(signal.SIGTERM, signal.SIG_IGN); time.sleep(60)", True)):
      with self.subTest(status_script), tempfile.TemporaryDirectory() as d:
        tmp = Path(d)
        r = _launch(tmp, status_script)
        assert r.stdout.strip().endswith("REBOOT"), r.stdout + r.stderr
        assert (tmp / "tries").read_text() == "2"  # a failed download is still tried again
        assert (tmp / "agnos.log").read_text().count("Installing system: 5") == 2
        assert not alive or "STATUS_ALIVE" in r.stdout

  def test_install_goes_on_without_a_log(self):
    tmp_path = self.tmp()
    (tmp_path / "agnos.log").mkdir()  # can't be written
    r = _launch(tmp_path, "import time; time.sleep(60)", agnos_failures=0)
    assert r.stdout.strip().endswith("REBOOT"), r.stdout + r.stderr

  def test_leaves_with_the_launch_script(self):
    tmp_path = self.tmp()
    if not os.environ.get("DISPLAY"):
      self.skipTest("needs a display")
    log = tmp_path / "log"
    log.write_text("Installing system: 5\n")
    p = subprocess.Popen(["python3", s.__file__, "agnos", str(log)], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    time.sleep(2)
    assert p.poll() is None
    p.send_signal(signal.SIGTERM)
    assert p.wait(3) == 0

  def test_launch_script_shows_both_downloads(self):
    source = LAUNCH.read_text()
    assert re.search(r"dp_status_start agnos .*?agnos_py.*?--swap", source, re.DOTALL | re.IGNORECASE)
    assert re.search(r"dp_status_start models\n\s+until .*?lfs\.sh.*?done\n\s+dp_status_stop", source, re.DOTALL)
    subprocess.check_call(["bash", "-n", str(LAUNCH)])
