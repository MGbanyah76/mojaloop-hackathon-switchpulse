#!/usr/bin/env python3
"""
SwitchPulse delay proxy for Test B (controlled latency).

Sits in front of YOUR team's payee backend (for example between the payee SDK
scheme adapter and its mojaloop-simulator backend) and adds a configurable delay
to matching requests. Everything else is forwarded unchanged. Only use it on a
DFSP your team controls, with the facilitators' agreement.

  python tools/delay_proxy.py --listen 0.0.0.0:4100 --target http://payee-simulator:3000

Change the delay while it runs (no restart):
  curl -X POST -H "X-Control-Token: $DELAY_PROXY_TOKEN" "http://localhost:4100/__switchpulse/delay?ms=3000"
  curl -X POST -H "X-Control-Token: $DELAY_PROXY_TOKEN" "http://localhost:4100/__switchpulse/delay?ms=0"
  curl http://localhost:4100/__switchpulse/delay        # show current setting
"""
import argparse
import json
import logging
import os
import re
import threading
import time
import urllib.parse
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

import requests

log = logging.getLogger("delay-proxy")
HOP = {"connection", "keep-alive", "proxy-authenticate", "proxy-authorization", "te", "trailers",
       "transfer-encoding", "upgrade", "host", "content-length"}
MAX_DELAY_MS = 30000


class State:
    def __init__(self, target, delay_ms, path_regex, token):
        self.target = target.rstrip("/")
        self.delay_ms = int(delay_ms)
        self.path_re = re.compile(path_regex)
        self.token = token
        self.lock = threading.Lock()
        self.session = requests.Session()


def make_handler(st):
    class Handler(BaseHTTPRequestHandler):
        protocol_version = "HTTP/1.1"

        def log_message(self, fmt, *args):
            log.debug(fmt, *args)

        def _send(self, code, body, ctype="application/json", headers=None):
            data = body if isinstance(body, bytes) else json.dumps(body).encode()
            self.send_response(code)
            for k, v in (headers or {}).items():
                self.send_header(k, v)
            self.send_header("Content-Type", ctype)
            self.send_header("Content-Length", str(len(data)))
            self.end_headers()
            self.wfile.write(data)

        def _control(self):
            u = urllib.parse.urlparse(self.path)
            if self.command == "GET":
                return self._send(200, {"delay_ms": st.delay_ms, "path_regex": st.path_re.pattern})
            if st.token and self.headers.get("X-Control-Token") != st.token:
                return self._send(403, {"error": "bad or missing X-Control-Token"})
            q = urllib.parse.parse_qs(u.query)
            try:
                ms = int(q.get("ms", [""])[0])
            except ValueError:
                return self._send(400, {"error": "ms must be an integer"})
            if not 0 <= ms <= MAX_DELAY_MS:
                return self._send(400, {"error": f"ms must be between 0 and {MAX_DELAY_MS}"})
            with st.lock:
                st.delay_ms = ms
            log.info("delay set to %d ms", ms)
            return self._send(200, {"delay_ms": ms})

        def _proxy(self):
            if self.path.startswith("/__switchpulse/delay"):
                return self._control()
            length = int(self.headers.get("Content-Length") or 0)
            body = self.rfile.read(length) if length else None
            path_only = urllib.parse.urlparse(self.path).path
            delay = st.delay_ms if st.path_re.search(path_only) else 0
            if delay:
                time.sleep(delay / 1000)
            headers = {k: v for k, v in self.headers.items() if k.lower() not in HOP}
            try:
                r = st.session.request(self.command, st.target + self.path, headers=headers, data=body,
                                       timeout=60, allow_redirects=False)
            except requests.RequestException as e:
                log.warning("%s %s -> upstream error %s", self.command, self.path, e)
                return self._send(502, {"error": f"upstream unreachable: {e.__class__.__name__}"})
            log.info("%s %s -> %d (delay %d ms)", self.command, path_only, r.status_code, delay)
            out_h = {k: v for k, v in r.headers.items() if k.lower() not in HOP | {"content-type", "content-encoding"}}
            self._send(r.status_code, r.content, r.headers.get("Content-Type", "application/octet-stream"), out_h)

        do_GET = do_POST = do_PUT = do_PATCH = do_DELETE = do_HEAD = _proxy

    return Handler


def serve(listen, st):
    host, port = listen.rsplit(":", 1)
    srv = ThreadingHTTPServer((host, int(port)), make_handler(st))
    return srv


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--listen", default="0.0.0.0:4100")
    ap.add_argument("--target", required=True, help="the real payee backend URL")
    ap.add_argument("--delay-ms", type=int, default=0)
    ap.add_argument("--path-regex", default=r"^/transfers", help="only delay requests whose path matches")
    a = ap.parse_args(argv)
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")
    token = os.environ.get("DELAY_PROXY_TOKEN")
    if not token:
        log.warning("DELAY_PROXY_TOKEN not set: anyone who can reach this port can change the delay")
    st = State(a.target, a.delay_ms, a.path_regex, token)
    srv = serve(a.listen, st)
    log.info("listening on %s -> %s, delay %d ms on paths matching %s", a.listen, st.target, st.delay_ms, a.path_regex)
    try:
        srv.serve_forever()
    except KeyboardInterrupt:
        pass


if __name__ == "__main__":
    main()
