import html
import http.server
import json
import os
import socketserver
import subprocess
import urllib.parse
import urllib.request

PLAYLIST_FILE = "playlist.m3u"
PORT = 8080
QUALITY = "x720"  # change to "x360" for the lower-bandwidth variant
USER_AGENT = "Mozilla/5.0"


def load_channels(path):
  channels = []
  name = None
  with open(path, "r", encoding="utf-8", errors="replace") as f:
    for raw in f:
      line = raw.strip()
      if not line:
        continue
      if line.startswith("#EXTINF"):
        parts = line.split(",", 1)
        name = parts[1].strip() if len(parts) > 1 else "Channel"
      elif not line.startswith("#"):
        if not name:
          name = line.rstrip("/").split("/")[-1]
        channels.append({"name": name, "url": line})
        name = None
  return channels


def pick_audio(url):
  """Return the index of the first audio track that really has sound."""
  cmd = ["ffprobe", "-v", "error", "-user_agent", USER_AGENT,
         "-select_streams", "a",
         "-show_entries", "stream=index,channels,sample_rate",
         "-of", "json", url]
  out = subprocess.check_output(cmd, timeout=25)
  for st in json.loads(out).get("streams", []):
    if int(st.get("channels") or 0) > 0 and int(st.get("sample_rate") or 0) > 0:
      return st["index"]
  return None


def pick_variant(master_text, base_url):
  lines = [l.strip() for l in master_text.splitlines() if l.strip()]
  variants = []
  for i, line in enumerate(lines):
    if line.startswith("#EXT-X-STREAM-INF") and i + 1 < len(lines):
      nxt = lines[i + 1]
      if not nxt.startswith("#"):
        variants.append((line, urllib.parse.urljoin(base_url, nxt)))
  if not variants:
    return None
  for info, url in variants:
    if QUALITY in info:
      return url
  return variants[0][1]


INDEX_HTML = """<!DOCTYPE html>
<html>
<head>
  <meta charset="utf-8">
  <title>TV Channels</title>
  <style>
    html, body {
      margin: 0; padding: 0; width: 100%; height: 100%;
      background: #000; color: #fff; font-family: sans-serif; overflow: hidden;
    }
    #player { width: 100%; height: 100%; background: #000; }
    #bar {
      position: absolute; left: 0; right: 0; bottom: 0;
      padding: 12px; background: rgba(0, 0, 0, 0.82);
    }
    #now { font-size: 22px; margin-bottom: 8px; }
    #list { white-space: nowrap; overflow: hidden; }
    .ch {
      display: inline-block; margin-right: 8px; padding: 10px 14px;
      font-size: 19px; color: #fff; background: #222; border: 3px solid #555;
    }
    .ch:focus, .ch.active {
      background: #0b6bcb; border-color: #fff; outline: none;
    }
  </style>
</head>
<body>
  <video id="player" autoplay="autoplay" controls="controls"></video>
  <div id="bar">
    <div id="now">Loading...</div>
    <div id="list"></div>
  </div>
  <script>
    var channels = __CHANNELS__;
    var current = 0;
    var video = document.getElementById("player");
    var nowEl = document.getElementById("now");
    var listEl = document.getElementById("list");
    var barEl = document.getElementById("bar");
    var buttons = [];
    var hideTimer = null;

    function showBar() {
      barEl.style.display = "block";
      if (hideTimer) { clearTimeout(hideTimer); }
      hideTimer = setTimeout(function () {
        barEl.style.display = "none";
      }, 6000);
    }

    function playChannel(idx) {
      if (!channels.length) {
        nowEl.innerHTML = "No channels found in playlist.m3u";
        return;
      }
      if (idx < 0) { idx = channels.length - 1; }
      else if (idx >= channels.length) { idx = 0; }
      current = idx;

      for (var i = 0; i < buttons.length; i++) {
        buttons[i].className = (i === current) ? "ch active" : "ch";
      }
      buttons[current].focus();
      buttons[current].scrollIntoView(false);
      nowEl.innerHTML = (current + 1) + ". " + channels[current].name;

      video.src = "/stream?i=" + current + "&t=" + (new Date().getTime());
      video.load();
      var p = video.play();
      if (p && p["catch"]) { p["catch"](function () {}); }
      showBar();
    }

    for (var i = 0; i < channels.length; i++) {
      (function (idx) {
        var btn = document.createElement("button");
        btn.className = "ch";
        btn.innerHTML = (idx + 1) + ". " + channels[idx].name;
        btn.onclick = function () { playChannel(idx); };
        listEl.appendChild(btn);
        buttons.push(btn);
      })(i);
    }

    document.onkeydown = function (e) {
      e = e || window.event;
      var code = e.keyCode || e.which;
      showBar();
      if (code === 37 || code === 428) {
        playChannel(current - 1);
      } else if (code === 39 || code === 427) {
        playChannel(current + 1);
      } else if (code >= 49 && code <= 57) {
        var n = code - 49;
        if (n < channels.length) { playChannel(n); }
      } else if (code === 13 || code === 32) {
        e.preventDefault();
        if (video.paused) { video.play(); } else { video.pause(); }
      }
    };

    // some browsers "click" the focused button when Space is released
    document.onkeyup = function (e) {
      var code = e.keyCode || e.which;
      if (code === 13 || code === 32) { e.preventDefault(); }
    };

    playChannel(0);
  </script>
</body>
</html>
"""


class Handler(http.server.BaseHTTPRequestHandler):

  def log_message(self, fmt, *args):
    return

  def fetch(self, url):
    req = urllib.request.Request(url, headers={"User-Agent": USER_AGENT})
    return urllib.request.urlopen(req, timeout=12)

  def send_bytes(self, code, content_type, data):
    self.send_response(code)
    self.send_header("Content-Type", content_type)
    self.send_header("Content-Length", str(len(data)))
    self.send_header("Cache-Control", "no-store")
    self.end_headers()
    self.wfile.write(data)

  def stream(self, url, audio):
    cmd = ["ffmpeg", "-loglevel", "error", "-user_agent", USER_AGENT,
           "-reconnect", "1", "-reconnect_streamed", "1",
           "-reconnect_delay_max", "2", "-i", url, "-map", "0:v:0"]
    if audio is not None:
      cmd += ["-map", "0:%d" % audio, "-c:a", "aac", "-ac", "2"]
    cmd += ["-c:v", "copy", "-f", "mp4",
            "-movflags", "frag_keyframe+empty_moov+default_base_moof", "pipe:1"]

    self.send_response(200)
    self.send_header("Content-Type", "video/mp4")
    self.send_header("Cache-Control", "no-store")
    self.end_headers()

    proc = subprocess.Popen(cmd, stdout=subprocess.PIPE)
    try:
      while True:
        chunk = proc.stdout.read1(65536)
        if not chunk:
          break
        self.wfile.write(chunk)
    except (BrokenPipeError, ConnectionResetError):
      pass
    finally:
      proc.terminate()
      try:
        proc.wait(timeout=3)
      except subprocess.TimeoutExpired:
        proc.kill()

  def do_GET(self):
    parsed = urllib.parse.urlparse(self.path)
    qs = urllib.parse.parse_qs(parsed.query)

    if parsed.path == "/":
      channels = load_channels(PLAYLIST_FILE)
      safe = [{"name": html.escape(c["name"])} for c in channels]
      page = INDEX_HTML.replace("__CHANNELS__", json.dumps(safe))
      self.send_bytes(200, "text/html; charset=utf-8", page.encode("utf-8"))
      return

    if parsed.path == "/stream":
      try:
        channels = load_channels(PLAYLIST_FILE)
        url = channels[int(qs.get("i", ["0"])[0])]["url"]
        with self.fetch(url) as resp:
          url = resp.geturl()
          head = resp.read(10)
          if b"#EXTM3U" in head:  # a direct live stream never ends, so only read playlists
            body = (head + resp.read()).decode("utf-8", errors="replace")
            url = pick_variant(body, url) or url
        audio = pick_audio(url)
      except Exception as exc:
        print("Channel failed:", exc)
        self.send_bytes(502, "text/plain", str(exc).encode("utf-8"))
        return
      self.stream(url, audio)
      return

    self.send_bytes(404, "text/plain", b"Not found")


class ThreadedServer(socketserver.ThreadingMixIn, http.server.HTTPServer):
  daemon_threads = True


if __name__ == "__main__":
  if not os.path.exists(PLAYLIST_FILE):
    raise SystemExit("Place playlist.m3u in the same folder as tv_proxy.py")
  print(f"Serving on http://0.0.0:{PORT}")
  ThreadedServer(("0.0.0.0", PORT), Handler).serve_forever()
