from http.server import ThreadingHTTPServer, BaseHTTPRequestHandler
from pathlib import Path
import html, logging, os, platform, sys

logging.basicConfig(
  format='%(asctime)s %(message)s',
  datefmt='%Y-%m-%d %H:%M:%S',
)
logger = logging.getLogger()
logger.setLevel(logging.INFO)

def read_file(name):
  p = Path(__file__).with_name(name)
  return p.read_text().strip() if p.is_file() else "(missing)"

class handler(BaseHTTPRequestHandler):
  def do_GET(self):
    if self.path == "/healthz":
      self.send_response(200)
      self.send_header("Content-type", "text/plain")
      self.end_headers()
      self.wfile.write(b"ok\n")
      return

    message_file = read_file("landing.txt")
    base_image_file = read_file("base_image.txt")
    message_env = os.environ.get("LANDING_MESSAGE", "(unset)")
    base_image_env = os.environ.get("BASE_IMAGE", "(unset)")

    body = f"""<!doctype html>
<html>
<head><meta charset="utf-8"><title>12-buildargs</title></head>
<body>
<h1>{html.escape(message_file)}</h1>
<table border="1" cellpadding="4">
<tr><th>Source</th><th>BASE_IMAGE</th><th>LANDING_MESSAGE</th></tr>
<tr><td>file (RUN at build)</td><td>{html.escape(base_image_file)}</td><td>{html.escape(message_file)}</td></tr>
<tr><td>ENV</td><td>{html.escape(base_image_env)}</td><td>{html.escape(message_env)}</td></tr>
</table>
<p>Python {html.escape(platform.python_version())} on {html.escape(platform.platform())}</p>
</body>
</html>
"""
    self.send_response(200)
    self.send_header("Content-type", "text/html; charset=utf-8")
    self.end_headers()
    self.wfile.write(body.encode("utf-8"))
    logger.info(f"Handled request: {self.path}")

def main(server_class=ThreadingHTTPServer, handler_class=handler):
  if not 'PORT' in os.environ:
    logger.info("PORT is not specified")
    sys.exit(1)

  port = int(os.environ["PORT"])
  httpd = server_class(('', port), handler_class)
  logger.info(f"Starting server on port {port}")
  logger.info(f"BASE_IMAGE={os.environ.get('BASE_IMAGE')} LANDING_MESSAGE={os.environ.get('LANDING_MESSAGE')}")
  httpd.serve_forever()

if __name__ == '__main__':
  main()
