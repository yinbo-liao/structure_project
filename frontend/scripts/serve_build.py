#!/usr/bin/env python3
"""Serve a built CRA bundle locally with SPA history fallback (no Node deps)."""
from __future__ import annotations

import argparse
from functools import partial
from http.server import SimpleHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import urlparse


def build_handler(directory: Path):
    class SPAHandler(SimpleHTTPRequestHandler):
        def send_head(self):
            path = urlparse(self.path).path
            if path != "/":
                candidate = directory / path.lstrip("/")
                if not candidate.exists() and "." not in Path(path).name:
                    self.path = "/index.html"
            return super().send_head()

        def log_message(self, fmt, *args):
            return

    return partial(SPAHandler, directory=str(directory))


def main() -> int:
    parser = argparse.ArgumentParser(description="Serve CRA build with SPA fallback")
    parser.add_argument("--dir", default="build", help="build directory")
    parser.add_argument("--host", default="127.0.0.1")
    parser.add_argument("--port", type=int, default=5000)
    args = parser.parse_args()
    directory = Path(args.dir).resolve()
    if not (directory / "index.html").is_file():
        raise SystemExit(f"index.html not found in {directory}; run `npm run build` first")
    server = ThreadingHTTPServer((args.host, args.port), build_handler(directory))
    print(f"Serving {directory} at http://{args.host}:{args.port}", flush=True)
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        server.server_close()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
