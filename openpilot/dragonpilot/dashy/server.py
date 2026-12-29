# Derived from dragonpilot 0.11.1. Non-commercial use only, see openpilot/dragonpilot/LICENSE.md
"""Dashy: a web page with a drive view, the dragonpilot settings and the recordings.

Anyone on the same network can open it, so it only touches the options in dragonpilot's settings page,
changes nothing that is read once per drive while driving, and only shows files of the recordings."""
import base64
import hashlib
import ipaddress
import json
import mimetypes
import os
import select
import socket
import threading
import time
from datetime import datetime
from http import HTTPStatus
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qs, quote, unquote, urlsplit

import openpilot.cereal.messaging as messaging
from opendbc.car.structs import car
from openpilot.common.hardware.hw import Paths
from openpilot.common.params import Params
from openpilot.common.realtime import Ratekeeper, set_core_affinity
from openpilot.common.swaglog import cloudlog
from openpilot.dragonpilot.dashy import PORT
from openpilot.dragonpilot.dashy.state import SERVICES, dashy_state
from openpilot.dragonpilot.settings import OPTIONS, SETTINGS, Context, Option
from openpilot.system.ui.lib.multilang import multilang, tr

STATE_RATE = 15  # Hz
MAX_BODY = 4096
MAX_STREAMS = 4
SOCKET_TIMEOUT = 30  # s
WEB_ROOT = Path(__file__).parent / "web"
WS_GUID = b"258EAFA5-E914-47DA-95CA-C5AB0DC85B11"
WS_CLOSE, WS_PING, WS_PONG = 8, 9, 10

mimetypes.add_type("video/mp2t", ".ts")


class HTTPError(Exception):
  def __init__(self, status: HTTPStatus, message: str):
    super().__init__(message)
    self.status = status


class StatePublisher:
  """Encodes the drive state once for all streams, and only while there are any"""
  def __init__(self):
    self.cond = threading.Condition()
    self.seq = 0
    self.payload = b""
    self.streams = 0

  def run(self):
    params = Params()
    rk = Ratekeeper(STATE_RATE, print_delay_threshold=None)
    sm = None
    while True:
      if self.streams == 0:
        sm = None
        time.sleep(0.2)
        rk = Ratekeeper(STATE_RATE, print_delay_threshold=None)
        continue
      if sm is None:
        sm = messaging.SubMaster(SERVICES)
      sm.update(0)
      try:
        state = dashy_state(sm, params.get_bool("IsMetric"))
      except Exception:
        cloudlog.exception("dashy: couldn't read the state")
        state = None
      if state is not None and sm.updated['carState']:
        self.publish(json.dumps(state, ensure_ascii=False).encode())
      rk.keep_time()

  def publish(self, payload: bytes):
    with self.cond:
      self.payload = payload
      self.seq += 1
      self.cond.notify_all()

  def wait(self, seq: int, timeout: float) -> tuple[int, bytes]:
    with self.cond:
      self.cond.wait_for(lambda: self.seq != seq, timeout)
      return self.seq, self.payload


def ws_frame(payload: bytes, opcode: int = 1) -> bytes:
  n = len(payload)
  if n < 126:
    head = bytes([0x80 | opcode, n])
  elif n < 1 << 16:
    head = bytes([0x80 | opcode, 126]) + n.to_bytes(2, "big")
  else:
    head = bytes([0x80 | opcode, 127]) + n.to_bytes(8, "big")
  return head + payload


def allowed_host(host: str) -> bool:
  """Only addresses and local names, so that a web page elsewhere can't reach Dashy by pointing its own name at the device"""
  try:
    name = urlsplit(f"//{host}").hostname or ""
  except ValueError:
    return False
  try:
    ipaddress.ip_address(name)
    return True
  except ValueError:
    return name == "localhost" or name.endswith(".local") or name == socket.gethostname().lower()


def get_context(params: Params) -> Context:
  CP = None
  if (cp_bytes := params.get("CarParamsPersistent")) is not None:
    CP = messaging.log_from_bytes(cp_bytes, car.CarParams)
  has_long = CP is not None and (params.get_bool("AlphaLongitudinalEnabled") if CP.alphaLongitudinalAvailable else CP.openpilotLongitudinalControl)
  return Context(CP, has_long, params.get_bool("IsMetric"))


def option_value(params: Params, option: Option):
  """What the page shows: a bool, or the index of the value"""
  if option.values is None:
    return params.get_bool(option.key)
  values = option.values
  current = params.get(option.key, return_default=True)
  return min(range(len(values)), key=lambda i: abs(values[i] - current))


def settings_config(params: Params) -> dict:
  ctx = get_context(params)
  sections = []
  for section in SETTINGS:
    items = []
    for option in section.options:
      if not option.available(ctx):
        continue
      item = {"key": option.key, "title": tr(option.title), "description": tr(option.description), "current_value": option_value(params, option),
              "type": "toggle_item" if option.values is None else "text_spin_button_item"}
      if option.values is not None:
        item["options"] = [option.text(v, ctx) for v in option.values]
      items.append(item)
    if items:
      sections.append({"title": tr(section.title), "settings": items})
  return {"settings": sections}


def set_option(params: Params, key: str, value) -> None:
  if key == "DoReboot":
    if value is not True:
      raise HTTPError(HTTPStatus.BAD_REQUEST, "Invalid value")
    if not params.get_bool("IsOffroad"):
      raise HTTPError(HTTPStatus.CONFLICT, "Not while driving")
    params.put_bool(key, True)
    return

  option = OPTIONS.get(key)
  if option is None or not option.available(get_context(params)):
    raise HTTPError(HTTPStatus.FORBIDDEN, "Unknown option")
  if option.offroad_only and not params.get_bool("IsOffroad"):
    raise HTTPError(HTTPStatus.CONFLICT, "Not while driving")
  if option.values is None:
    if not isinstance(value, bool):
      raise HTTPError(HTTPStatus.BAD_REQUEST, "Invalid value")
    params.put_bool(key, value)
  else:
    try:
      index = int(value)
    except (TypeError, ValueError) as e:
      raise HTTPError(HTTPStatus.BAD_REQUEST, "Invalid value") from e
    if not 0 <= index < len(option.values):
      raise HTTPError(HTTPStatus.BAD_REQUEST, "Invalid value")
    params.put(key, option.values[index])


def safe_path(root: Path, requested: str) -> Path:
  """A path under root, after following links"""
  root = root.resolve()
  try:
    path = (root / requested.lstrip("/")).resolve()
  except (OSError, ValueError) as e:
    raise HTTPError(HTTPStatus.NOT_FOUND, "Not found") from e
  if not path.is_relative_to(root) or not path.exists():
    raise HTTPError(HTTPStatus.NOT_FOUND, "Not found")
  return path


def list_files(root: Path, requested: str) -> dict:
  path = safe_path(root, requested)
  if not path.is_dir():
    raise HTTPError(HTTPStatus.NOT_FOUND, "Not found")
  files = []
  for entry in os.scandir(path):
    try:
      if entry.is_symlink():
        continue
      st = entry.stat()
    except OSError:  # the deleter was faster
      continue
    files.append((entry.is_dir(), st.st_mtime, {"name": entry.name, "is_dir": entry.is_dir(), "size": 0 if entry.is_dir() else st.st_size,
                                                "mtime": datetime.fromtimestamp(st.st_mtime).strftime("%Y-%m-%d %H:%M")}))
  files.sort(key=lambda f: f[:2], reverse=True)
  relative = path.relative_to(root.resolve()).as_posix()
  return {"path": "" if relative == "." else relative, "files": [f[2] for f in files]}


class Server(ThreadingHTTPServer):
  daemon_threads = True

  def __init__(self, address, publisher: StatePublisher, recordings: Path):
    super().__init__(address, Handler)
    self.publisher = publisher
    self.recordings = recordings

  def handle_error(self, request, client_address):
    cloudlog.exception("dashy: request failed")


class Handler(BaseHTTPRequestHandler):
  server: Server  # ty: ignore[incompatible-mutable-override]
  protocol_version = "HTTP/1.1"
  timeout = SOCKET_TIMEOUT

  def log_message(self, format, *args):  # noqa: A002
    pass

  def do_GET(self):
    self._handle(self._get)

  def do_HEAD(self):
    self._handle(self._get)

  def do_POST(self):
    self._handle(self._post)

  def _handle(self, func):
    try:
      if not allowed_host(self.headers.get("Host", "")):
        raise HTTPError(HTTPStatus.FORBIDDEN, "Open Dashy by its address")
      origin = self.headers.get("Origin")
      if origin is not None and urlsplit(origin).netloc != self.headers["Host"]:
        raise HTTPError(HTTPStatus.FORBIDDEN, "Not from another site")
      url = urlsplit(self.path)
      func(unquote(url.path), {k: v[0] for k, v in parse_qs(url.query).items()})
    except HTTPError as e:
      self.close_connection = True  # the body may not have been read
      self._send(e.status, "application/json", json.dumps({"error": str(e)}).encode())
    except (ConnectionError, TimeoutError):
      self.close_connection = True

  # *** responses ***

  def _send(self, status: HTTPStatus, content_type: str, body: bytes):
    self.send_response(status)
    self.send_header("Content-Type", content_type)
    self.send_header("Content-Length", str(len(body)))
    self.send_header("Cache-Control", "no-store")
    self.end_headers()
    if self.command != "HEAD":
      self.wfile.write(body)

  def _json(self, obj):
    self._send(HTTPStatus.OK, "application/json", json.dumps(obj, ensure_ascii=False).encode())

  def _file(self, path: Path, download: bool = False):
    if not path.is_file():
      raise HTTPError(HTTPStatus.NOT_FOUND, "Not found")
    with open(path, "rb") as f:
      size = os.fstat(f.fileno()).st_size
      start, end = 0, size - 1
      requested = self.headers.get("Range", "")
      partial = requested.startswith("bytes=") and "," not in requested
      if partial:
        first, _, last = requested.removeprefix("bytes=").partition("-")
        try:
          if first:
            start, end = int(first), min(int(last), size - 1) if last else size - 1
          else:
            start = max(size - int(last), 0)
        except ValueError:
          partial = False
          start, end = 0, size - 1
        if partial and not 0 <= start <= end:
          raise HTTPError(HTTPStatus.REQUESTED_RANGE_NOT_SATISFIABLE, "Invalid range")
      self.send_response(HTTPStatus.PARTIAL_CONTENT if partial else HTTPStatus.OK)
      if partial:
        self.send_header("Content-Range", f"bytes {start}-{end}/{size}")
      self.send_header("Accept-Ranges", "bytes")
      self.send_header("Content-Type", mimetypes.guess_type(path.name)[0] or "application/octet-stream")
      self.send_header("Content-Length", str(end - start + 1))
      self.send_header("Cache-Control", "no-cache")
      if download:
        self.send_header("Content-Disposition", f"attachment; filename*=UTF-8''{quote(path.name)}")
      self.end_headers()
      if self.command == "HEAD":
        return
      f.seek(start)
      remaining = end - start + 1
      while remaining > 0 and (chunk := f.read(min(remaining, 1 << 18))):
        self.wfile.write(chunk)
        remaining -= len(chunk)
      if remaining:  # shorter than promised
        self.close_connection = True

  # *** routes ***

  def _get(self, path: str, query: dict[str, str]):
    params = Params()
    recordings = self.server.recordings
    if path == "/api/init":
      self._json({"dp_dev_dashy": params.get_bool("dp_dev_dashy"), "isOffroad": params.get_bool("IsOffroad")})
    elif path == "/api/settings":
      language = str(params.get("LanguageSetting", return_default=True)).removeprefix("main_")
      if language != multilang.language and language in multilang.languages.values():
        multilang._language = language
        multilang.setup()
      self._json(settings_config(params))
    elif path.startswith("/api/settings/params/"):
      key = path.rsplit("/", 1)[1]
      if key not in OPTIONS:
        raise HTTPError(HTTPStatus.FORBIDDEN, "Unknown option")
      self._json({"key": key, "value": option_value(params, OPTIONS[key])})
    elif path == "/api/files":
      self._json(list_files(recordings, query.get("path", "/")))
    elif path == "/api/play":
      safe_path(recordings, query.get("file", ""))
      page = (WEB_ROOT / "pages" / "player.html").read_text().replace("{{FILE_PATH}}", quote(query.get("file", ""), safe=""))
      self._send(HTTPStatus.OK, "text/html; charset=utf-8", page.encode())
    elif path == "/api/manifest.m3u8":
      file = safe_path(recordings, query.get("file", "")).relative_to(recordings.resolve()).as_posix()
      manifest = f"#EXTM3U\n#EXT-X-VERSION:3\n#EXT-X-TARGETDURATION:60\n#EXT-X-PLAYLIST-TYPE:VOD\n#EXTINF:60.0,\n/media/{quote(file)}\n#EXT-X-ENDLIST\n"
      self._send(HTTPStatus.OK, "application/vnd.apple.mpegurl", manifest.encode())
    elif path == "/api/ws":
      self._stream()
    elif path.startswith("/api/"):
      raise HTTPError(HTTPStatus.NOT_FOUND, "Not found")
    elif path.startswith(("/media/", "/download/")):
      _, prefix, file = path.split("/", 2)
      self._file(safe_path(recordings, file), download=prefix == "download")
    else:
      self._file(safe_path(WEB_ROOT, "index.html" if path == "/" else path))

  def _post(self, path: str, query: dict[str, str]):
    if self.headers.get_content_type() != "application/json":  # other sites can't send this type
      raise HTTPError(HTTPStatus.UNSUPPORTED_MEDIA_TYPE, "Not JSON")
    try:
      length = int(self.headers.get("Content-Length", ""))
      if not 0 <= length <= MAX_BODY:
        raise HTTPError(HTTPStatus.REQUEST_ENTITY_TOO_LARGE, "Too long")
      value = json.loads(self.rfile.read(length))["value"]
    except (ValueError, KeyError, TypeError) as e:
      raise HTTPError(HTTPStatus.BAD_REQUEST, "Invalid request") from e
    if not path.startswith("/api/settings/params/"):
      raise HTTPError(HTTPStatus.NOT_FOUND, "Not found")
    key = path.rsplit("/", 1)[1]
    set_option(Params(), key, value)
    cloudlog.event("dashy: option changed", key=key, value=value)
    self._json({"status": "success", "key": key, "value": value})

  # *** websocket ***

  def _stream(self):
    key = self.headers.get("Sec-WebSocket-Key")
    if key is None or self.headers.get("Upgrade", "").lower() != "websocket":
      raise HTTPError(HTTPStatus.BAD_REQUEST, "Not a websocket")
    publisher = self.server.publisher
    with publisher.cond:
      if publisher.streams >= MAX_STREAMS:
        raise HTTPError(HTTPStatus.SERVICE_UNAVAILABLE, "Too many viewers")
      publisher.streams += 1
    self.close_connection = True
    try:
      self.send_response(HTTPStatus.SWITCHING_PROTOCOLS)
      self.send_header("Upgrade", "websocket")
      self.send_header("Connection", "Upgrade")
      self.send_header("Sec-WebSocket-Accept", base64.b64encode(hashlib.sha1(key.encode() + WS_GUID).digest()).decode())
      self.end_headers()
      seq = publisher.seq
      while self._read_frames():
        new_seq, payload = publisher.wait(seq, timeout=1.)
        if new_seq != seq:
          seq = new_seq
          self.connection.sendall(ws_frame(payload))
    except OSError:  # the viewer left
      pass
    finally:
      with publisher.cond:
        publisher.streams -= 1

  def _read_frames(self) -> bool:
    """Answers what the browser sent, False once it's closing"""
    while select.select([self.connection], [], [], 0)[0]:
      head = self._read_exact(2)
      opcode, length = head[0] & 0xF, head[1] & 0x7F
      if not head[1] & 0x80 or length > 125:  # nothing but short control frames are expected
        return False
      mask = self._read_exact(4)
      payload = bytes(b ^ mask[i % 4] for i, b in enumerate(self._read_exact(length)))
      if opcode == WS_CLOSE:
        self.connection.sendall(ws_frame(payload, WS_CLOSE))
        return False
      if opcode == WS_PING:
        self.connection.sendall(ws_frame(payload, WS_PONG))
    return True

  def _read_exact(self, n: int) -> bytes:
    data = b""
    while len(data) < n:
      if not (chunk := self.connection.recv(n - len(data))):
        raise ConnectionResetError
      data += chunk
    return data


def main():
  set_core_affinity([0, 1, 2, 3])
  publisher = StatePublisher()
  threading.Thread(target=publisher.run, daemon=True).start()
  Server(("", PORT), publisher, Path(Paths.log_root())).serve_forever()


if __name__ == "__main__":
  main()
