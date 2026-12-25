"""The page of the Blender Render app: upload a .blend, render it on the GPU, download the video.

One password (RENDER_PASSWORD) guards everything but /health. One render runs at a time and the
others wait. A file, its settings and its frames live in /work/files/<id>, so a restart goes on
with the render it cut off.
"""
import errno
import hashlib
import hmac
import json
import os
import platform
import queue
import re
import secrets
import shutil
import signal
import socket
import subprocess
import threading
import time
import zipfile
from fractions import Fraction
from http.cookies import CookieError, SimpleCookie
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qs, quote, urlsplit

HERE = Path(__file__).resolve().parent
ROOT = Path(os.environ.get("RENDER_WORK", "/work")) / "files"
PASSWORD = os.environ.get("RENDER_PASSWORD", "").strip()
PORT = int(os.environ.get("RENDER_PORT", "8080"))
BLENDER = os.environ.get("RENDER_BLENDER", "blender")
COOKIE = "blender_render"
TOKEN = hmac.new(PASSWORD.encode(), b"blender-render", hashlib.sha256).hexdigest()
# Kept free, so that frames still fit once a file is in.
SPARE = 1 << 30
ACTIVE = ("queued", "rendering", "encoding")


class Refused(Exception):
    """What the person can put right: shown on the page as it is."""

    def __init__(self, text, status=400):
        super().__init__(text)
        self.status = status


def gpu_name():
    try:
        out = subprocess.run(["nvidia-smi", "--query-gpu=name", "--format=csv,noheader"], capture_output=True, text=True, timeout=30)
        return out.stdout.strip().splitlines()[0] if out.returncode == 0 and out.stdout.strip() else None
    except (OSError, subprocess.TimeoutExpired):
        return None


# A Windows PC (WSL) gives a container CUDA but no OpenGL or Vulkan, so only Cycles gets its GPU.
WSL = "microsoft" in platform.release().lower()
MACHINE = {"gpu": gpu_name(), "eevee": not WSL}

lock = threading.RLock()
files = {}
waiting = queue.Queue()
running = {}  # the file being rendered: {"id", "proc"}


def folder(f):
    return ROOT / f["id"]


def save(f):
    path = folder(f) / "file.json"
    path.with_suffix(".tmp").write_text(json.dumps(f))
    path.with_suffix(".tmp").replace(path)


def frames_of(f):
    return sorted((folder(f) / "frames").glob("f_*.png"))


def finished(path):
    """Blender writes a frame straight into its file, so the newest one may be half there."""
    with open(path, "rb") as fh:
        fh.seek(max(0, path.stat().st_size - 12))
        return b"IEND" in fh.read()


def blender(f, script, *args, **popen):
    # --disable-autoexec: scripts inside an uploaded file don't run.
    cmd = [BLENDER, "-b", "--factory-startup", "--disable-autoexec", str(folder(f) / f["blend"]), "--python-exit-code", "9", "--python", str(HERE / script), "--", *args]
    return subprocess.Popen(cmd, stdin=subprocess.DEVNULL, stderr=subprocess.STDOUT, start_new_session=True, **popen)


def kill(proc):
    try:
        os.killpg(proc.pid, signal.SIGKILL)
    except ProcessLookupError:
        pass


# ── A file comes in ──

def unzip(archive, into):
    try:
        with zipfile.ZipFile(archive) as z:
            if sum(i.file_size for i in z.infolist()) + SPARE > shutil.disk_usage(ROOT).free:
                raise Refused("There is not enough disk space to unpack this ZIP.", 507)
            z.extractall(into)
    except (zipfile.BadZipFile, RuntimeError, NotImplementedError, OSError) as e:
        raise Refused("This ZIP could not be opened. Make a new one without a password and try again.") from e
    blends = [p for p in into.rglob("*") if p.suffix.lower() == ".blend" and p.is_file() and "__MACOSX" not in p.parts]
    if not blends:
        raise Refused("There is no .blend file in this ZIP.")
    top = min(len(p.parts) for p in blends)
    blends = [p for p in blends if len(p.parts) == top]
    if len(blends) > 1:
        raise Refused("This ZIP has more than one .blend file. Leave only the one to render.")
    return blends[0]


def add(name, length, body):
    name = os.path.basename(name.replace("\\", "/")).strip()[:200]
    kind = os.path.splitext(name)[1].lower()
    if kind not in (".blend", ".zip"):
        raise Refused("Choose a .blend file, or a ZIP with a .blend and its textures.")
    if length + SPARE > shutil.disk_usage(ROOT).free:
        raise Refused("There is not enough disk space for this file. Delete files you no longer need, then try again.", 507)
    f = {"id": secrets.token_hex(8), "name": name, "added": time.time(), "state": "ready", "error": None, "settings": None}
    here = folder(f)
    try:
        (here / "project").mkdir(parents=True)
        target = here / "project" / "scene.blend" if kind == ".blend" else here / "upload.zip"
        with open(target, "wb") as out:
            left = length
            while left:
                chunk = body.read(min(left, 1 << 20))
                if not chunk:
                    raise ConnectionError("the upload was cut off")
                out.write(chunk)
                left -= len(chunk)
        if kind == ".zip":
            blend = unzip(target, here / "project")
            target.unlink()
            target = blend
        f["blend"] = str(target.relative_to(here))
        f["info"] = look(f)
        with lock:
            files[f["id"]] = f
            save(f)
        return f
    except BaseException:
        shutil.rmtree(here, ignore_errors=True)
        raise


def look(f):
    """What is in the file, read by Blender itself."""
    out = folder(f) / "info.json"
    proc = blender(f, "inspect_file.py", str(out), stdout=subprocess.PIPE, text=True, errors="replace")
    try:
        log, _ = proc.communicate(timeout=600)
    except subprocess.TimeoutExpired:
        kill(proc)
        proc.communicate()
        raise Refused("Blender took too long to open this file.")
    if proc.returncode or not out.exists():
        print(log[-2000:], flush=True)
        raise Refused("Blender could not open this file. Save it again in Blender 5.2 or older, then try once more.")
    return json.loads(out.read_text())


# ── Rendering ──

def whole(d, key, low, high):
    value = d.get(key)
    if not isinstance(value, int) or isinstance(value, bool) or not low <= value <= high:
        raise Refused(f"{key.capitalize()} must be a whole number from {low} to {high}.")
    return value


def start(f, asked):
    info = f["info"]
    if not info["camera"]:
        raise Refused("This file has no camera. Add one in Blender and upload it again.")
    s = {
        "start": whole(asked, "start", 0, 1048574),
        "end": whole(asked, "end", 0, 1048574),
        "step": info["step"],
        "width": whole(asked, "width", 4, 16384),
        "height": whole(asked, "height", 4, 16384),
        "samples": whole(asked, "samples", 1, 65536),
        "engine": "CYCLES" if asked.get("engine") == "CYCLES" else info["engine"],
    }
    if s["end"] < s["start"]:
        raise Refused("The last frame must come after the first.")
    with lock:
        if f["state"] in ACTIVE:
            raise Refused("This file is already rendering.", 409)
        # A Blender that was just stopped must not write into the new render's frames.
        if running.get("id") == f["id"]:
            running["proc"].wait()
        new = {**f, "settings": s, "state": "queued", "run": f.get("run", 0) + 1, "error": None, "device": None, "took": None}
        try:
            # The same settings go on from the frames that are there; others start again.
            if s != f["settings"] or f["state"] == "done":
                shutil.rmtree(folder(f) / "frames", ignore_errors=True)
            (folder(f) / "frames").mkdir(exist_ok=True)
            (folder(f) / "video.mp4").unlink(missing_ok=True)
            save(new)
        except OSError as e:
            raise Refused("The disk is full. Delete files you no longer need, then render again.", 507) from e
        f.update(new)
        waiting.put((f["id"], f["run"]))


def total(s):
    return len(range(s["start"], s["end"] + 1, s["step"]))


def explain(log):
    low = log.lower()
    if "out of memory" in low or "out of gpu memory" in low:
        return "The GPU ran out of memory. Choose a smaller size, or start the app on a GPU with more memory."
    if "no space left" in low:
        return "The disk is full. Delete files you no longer need, then render again."
    return "Blender stopped before the last frame. The log says why. Render again to go on from the last good frame."


def over(f, turn):
    """Whether this render was stopped, deleted, or replaced by a later one of the same file."""
    return files.get(f["id"]) is not f or f["state"] == "stopped" or f["run"] != turn


def run(f, turn, state, make):
    """Starts a process as this render's step, unless the person stopped it first."""
    with lock:
        if over(f, turn):
            return None
        f["state"] = state
        save(f)
        proc = make()
        running.update(id=f["id"], proc=proc)
    code = proc.wait()
    with lock:
        running.clear()
        return None if over(f, turn) else code


def render(f, turn):
    s, here = f["settings"], folder(f)
    began = f["began"] = time.time()
    with open(here / "log.txt", "w") as log:
        # Keeping the scene in memory between frames is faster and takes more of it, so what fails
        # goes on once without.
        for keep in (True, False):
            for path in frames_of(f):
                if not finished(path):
                    path.unlink()
            f["began"], f["had"] = time.time(), len(frames_of(f))
            (here / "render.json").write_text(json.dumps({**s, "keep": keep, "frames": str(here / "frames")}))
            code = run(f, turn, "rendering", lambda: blender(f, "render_file.py", str(here / "render.json"), stdout=log))
            if code is None:
                return
            if code == 0 and len(frames_of(f)) == total(s) and all(finished(p) for p in frames_of(f)):
                break
        else:
            raise Refused(explain((here / "log.txt").read_text(errors="replace")))
        if total(s) > 1:
            fps = Fraction(f["info"]["fps"]).limit_denominator(1001) / s["step"]
            video = here / "video.part.mp4"
            code = run(f, turn, "encoding", lambda: subprocess.Popen(
                ["ffmpeg", "-y", "-v", "warning", "-framerate", str(fps), "-pattern_type", "glob", "-i", str(here / "frames" / "f_*.png"),
                 # H.264 needs even sides; the rest makes players show the colors Blender wrote.
                 "-vf", "pad=ceil(iw/2)*2:ceil(ih/2)*2,scale=out_color_matrix=bt709:out_range=tv", "-c:v", "libx264", "-crf", "16", "-pix_fmt", "yuv420p",
                 "-colorspace", "bt709", "-color_primaries", "bt709", "-color_trc", "bt709", "-movflags", "+faststart", str(video)],
                stdin=subprocess.DEVNULL, stdout=log, stderr=subprocess.STDOUT, start_new_session=True))
            if code is None:
                return
            if code:
                raise Refused("The frames are ready, but the video could not be made. Download the frames instead.")
            video.replace(here / "video.mp4")
    with lock:
        if not over(f, turn):
            f.update(state="done", took=round(time.time() - began))
            save(f)


def worker():
    while True:
        ident, turn = waiting.get()
        f = files.get(ident)
        if not f or over(f, turn):
            continue
        try:
            render(f, turn)
        except Exception as e:  # noqa: BLE001 - one bad file must not end the queue
            if not isinstance(e, Refused):
                print(f"render {f['id']}: {e!r}", flush=True)
            with lock:
                if not over(f, turn):
                    why = str(e) if isinstance(e, Refused) else explain("no space left") if getattr(e, "errno", None) == errno.ENOSPC else "Something went wrong. Render again to go on from the last good frame."
                    f.update(state="failed", error=why)
                    try:
                        save(f)
                    except OSError as e2:  # a full disk: the page still shows it
                        print(f"render {f['id']}: {e2!r}", flush=True)


def stop(f):
    with lock:
        if f["state"] not in ACTIVE:
            return
        f["state"] = "stopped"
        save(f)
        if running.get("id") == f["id"]:
            kill(running["proc"])


def remove(f):
    with lock:
        stop(f)
        files.pop(f["id"], None)
    # Blender may still be on its way out and write one more frame.
    for _ in range(20):
        shutil.rmtree(folder(f), ignore_errors=True)
        if not folder(f).exists():
            return
        time.sleep(0.2)


def shown(f):
    """A file as the page sees it."""
    v = {k: f.get(k) for k in ("id", "name", "added", "state", "error", "settings", "info", "device", "took")}
    s = f["settings"]
    if s:
        have = [p for p in frames_of(f)]
        if have and not finished(have[-1]):
            have.pop()
        v.update(total=total(s), done=len(have), frame=have[-1].stem[2:] if have else None)
        if f["state"] == "rendering":
            if not f.get("device"):
                m = re.search(r"^RENDER_ON (.+)$", (folder(f) / "log.txt").read_text(errors="replace"), re.M)
                f["device"] = v["device"] = m and m[1]
            fresh = len(have) - f["had"]
            if fresh > 0:
                v["left"] = round((time.time() - f["began"]) / fresh * (v["total"] - len(have)))
    v["video"] = (folder(f) / "video.mp4").exists()
    return v


def load():
    ROOT.mkdir(parents=True, exist_ok=True)
    for here in ROOT.iterdir():
        try:
            f = json.loads((here / "file.json").read_text())
        except (OSError, ValueError):
            shutil.rmtree(here, ignore_errors=True)  # an upload the last run never finished
            continue
        files[f["id"]] = f
    for f in sorted(files.values(), key=lambda f: f["added"]):
        if f["state"] in ACTIVE:
            f["state"] = "queued"
            waiting.put((f["id"], f["run"]))


# ── The web side ──

class Chunks:
    """A response of unknown length, in HTTP chunks: what a ZIP made on the way out is written to."""

    def __init__(self, out):
        self.out = out

    def write(self, data):
        if data:
            self.out.write(b"%x\r\n" % len(data) + data + b"\r\n")
        return len(data)

    def flush(self):
        self.out.flush()


class Handler(BaseHTTPRequestHandler):
    protocol_version = "HTTP/1.1"
    server_version = "blender-render"
    sys_version = ""

    def log_message(self, *args):
        pass

    def head(self, status, kind, length=None, extra=()):
        self.answered = True
        self.send_response(status)
        self.send_header("Content-Type", kind)
        if length is None:
            self.send_header("Transfer-Encoding", "chunked")
        else:
            self.send_header("Content-Length", str(length))
        # What is left of a body would be read as the next request.
        if self.unread:
            self.close_connection = True
        if self.close_connection:
            self.send_header("Connection", "close")
        self.send_header("X-Content-Type-Options", "nosniff")
        self.send_header("X-Frame-Options", "DENY")
        self.send_header("Referrer-Policy", "no-referrer")
        if not any(k == "Cache-Control" for k, _ in extra):
            self.send_header("Cache-Control", "no-store")
        for k, v in extra:
            self.send_header(k, v)
        self.end_headers()

    def json(self, value, status=200, extra=()):
        body = json.dumps(value).encode()
        self.head(status, "application/json", len(body), extra)
        if self.command != "HEAD":
            self.wfile.write(body)

    def signed_in(self):
        scheme, _, key = self.headers.get("Authorization", "").partition(" ")
        if scheme.lower() == "bearer" and hmac.compare_digest(key.strip().encode(), PASSWORD.encode()):
            return True
        try:
            cookie = SimpleCookie(self.headers.get("Cookie", "")).get(COOKIE)
        except CookieError:
            return False
        return bool(cookie) and hmac.compare_digest(cookie.value.encode(), TOKEN.encode())

    def body(self, most=1 << 16):
        length = int(self.headers.get("Content-Length") or 0)
        if not 0 <= length <= most:
            self.close_connection = True
            raise Refused("That request is too large.", 413)
        try:
            value = json.loads(self.rfile.read(length) or b"{}")
        except ValueError:
            raise Refused("That request is not valid JSON.")
        finally:
            self.unread = False
        return value if isinstance(value, dict) else {}

    def send_file(self, path, kind, name=None, cache=None):
        """With ranges, which Safari needs to play a video and a download needs to go on."""
        with open(path, "rb") as fh:
            self.send_open(fh, kind, name, cache)

    def send_open(self, fh, kind, name, cache):
        size = os.fstat(fh.fileno()).st_size
        first, last, status = 0, size - 1, 200
        m = re.fullmatch(r"bytes=(\d*)-(\d*)", self.headers.get("Range", ""))
        if m and (m[1] or m[2]) and size:
            if m[1]:
                first, last = int(m[1]), min(int(m[2] or last), last)
            else:
                first = max(0, size - int(m[2]))
            if first > last:
                return self.head(416, kind, 0, [("Content-Range", f"bytes */{size}")])
            status = 206
        extra = [("Accept-Ranges", "bytes")]
        if status == 206:
            extra.append(("Content-Range", f"bytes {first}-{last}/{size}"))
        if name:
            extra.append(self.attachment(name))
        if cache:
            extra.append(("Cache-Control", cache))
        self.head(status, kind, last - first + 1, extra)
        if self.command == "HEAD":
            return
        fh.seek(first)
        left = last - first + 1
        while left > 0 and (chunk := fh.read(min(left, 1 << 20))):
            self.wfile.write(chunk)
            left -= len(chunk)

    @staticmethod
    def attachment(name):
        return ("Content-Disposition", f"attachment; filename*=UTF-8''{quote(name, safe='')}")

    def handle_one(self):
        url = urlsplit(self.path)
        path, method = url.path, "GET" if self.command == "HEAD" else self.command
        if path == "/health":
            return self.json({"ok": True})
        if path == "/" and method == "GET":
            return self.send_file(HERE / "page.html", "text/html; charset=utf-8")
        if path == "/api/sign-in" and method == "POST":
            if not hmac.compare_digest(str(self.body().get("password", "")).strip().encode(), PASSWORD.encode()):
                time.sleep(1)
                raise Refused("That password doesn't work. Copy it again from your app's page in Kinesis.", 401)
            # The app is served over HTTPS only, by the load balancer in front of it.
            return self.json({"ok": True}, extra=[("Set-Cookie", f"{COOKIE}={TOKEN}; Path=/; HttpOnly; Secure; SameSite=Strict; Max-Age=2592000")])
        if not self.signed_in():
            self.close_connection = True
            return self.json({"error": "Sign in first."}, 401)
        if path == "/api/files" and method == "GET":
            with lock:
                listed = [shown(f) for f in sorted(files.values(), key=lambda f: -f["added"])]
            return self.json({"machine": MACHINE, "free": max(0, shutil.disk_usage(ROOT).free - SPARE), "files": listed})
        if path == "/api/files" and method == "PUT":
            length = self.headers.get("Content-Length", "")
            if not length.isdigit():
                raise Refused("The upload must say its size (Content-Length).", 411)
            f = add(parse_qs(url.query).get("name", [""])[0], int(length), self.rfile)
            self.unread = False
            return self.json(shown(f), 201)
        m = re.fullmatch(r"/api/files/([0-9a-f]{16})(?:/(render|stop|video\.mp4|image\.png|frames\.zip|preview\.jpg|log\.txt))?", path)
        f = m and files.get(m[1])
        if not f:
            raise Refused("That file is gone.", 404)
        return self.on_file(f, m[2], method)

    def on_file(self, f, what, method):
        here, stem = folder(f), os.path.splitext(f["name"])[0]
        if method == "DELETE" and not what:
            remove(f)
            return self.json({"ok": True})
        if method == "POST" and what == "render":
            start(f, self.body())
            return self.json(shown(f))
        if method == "POST" and what == "stop":
            self.body()
            stop(f)
            return self.json(shown(f))
        if method != "GET" or what in ("render", "stop"):
            raise Refused("Not a way to use this address.", 405)
        if not what:
            return self.json(shown(f))
        if what == "log.txt" and (here / "log.txt").exists():
            return self.send_file(here / "log.txt", "text/plain; charset=utf-8")
        if what == "video.mp4" and (here / "video.mp4").exists():
            name = f"{stem}.mp4" if "download" in urlsplit(self.path).query else None
            return self.send_file(here / "video.mp4", "video/mp4", name)
        frames = [p for p in frames_of(f) if finished(p)]
        if not frames:
            raise Refused("There is no frame yet.", 404)
        if what == "image.png":
            return self.send_file(frames[-1], "image/png", f"{stem} {frames[-1].stem[2:]}.png")
        if what == "preview.jpg":
            small = here / f"preview_{frames[-1].stem[2:]}.jpg"
            with lock:
                stamp = frames[-1].stat().st_mtime
                if not small.exists() or small.stat().st_mtime < stamp:
                    for old in here.glob("preview_*.jpg"):
                        old.unlink()
                    subprocess.run(["ffmpeg", "-y", "-v", "error", "-i", str(frames[-1]), "-vf", "scale='min(1280,iw)':-2", "-q:v", "3", str(small)], check=True, timeout=60)
            return self.send_file(small, "image/jpeg")
        if what == "frames.zip":
            self.head(200, "application/zip", extra=[self.attachment(f"{stem} frames.zip")])
            if self.command != "HEAD":
                with zipfile.ZipFile(Chunks(self.wfile), "w", zipfile.ZIP_STORED) as z:
                    for p in frames:
                        z.write(p, f"{stem}/{p.name[2:]}")
                # Only a whole ZIP gets its last chunk; without it the browser says the download failed.
                self.wfile.write(b"0\r\n\r\n")
            return None
        raise Refused("There is nothing here yet.", 404)

    def answer(self):
        self.answered = False
        self.unread = self.headers.get("Content-Length", "0") != "0" or "Transfer-Encoding" in self.headers
        try:
            self.handle_one()
        except Refused as e:
            self.json({"error": str(e)}, e.status)
        except (ConnectionError, TimeoutError):
            self.close_connection = True
        except Exception as e:  # noqa: BLE001 - a file deleted mid-download, and the like
            print(f"{self.command} {urlsplit(self.path).path}: {e!r}", flush=True)
            self.close_connection = True
            if self.answered:
                return
            try:
                self.json({"error": "Something went wrong. Try again."}, 500)
            except OSError:
                pass
        if self.unread and self.answered:
            self.linger()

    def linger(self):
        """Closing on someone who still sends can lose them the answer: say it is over, then let them finish."""
        try:
            self.wfile.flush()
            self.connection.shutdown(socket.SHUT_WR)
            self.connection.settimeout(2)
            until = time.time() + 5
            while time.time() < until and self.rfile.read1(1 << 16):
                pass
        except OSError:
            pass

    do_GET = do_HEAD = do_POST = do_PUT = do_DELETE = answer


if __name__ == "__main__":
    if not PASSWORD:
        raise SystemExit("RENDER_PASSWORD must be set: it is what people sign in with")
    signal.signal(signal.SIGTERM, lambda *_: os._exit(0))  # as a container's first process, nothing else ends it
    load()
    threading.Thread(target=worker, daemon=True).start()
    ThreadingHTTPServer.daemon_threads = True
    print(f"ready on port {PORT}, GPU: {MACHINE['gpu'] or 'none'}", flush=True)
    ThreadingHTTPServer(("0.0.0.0", PORT), Handler).serve_forever()
