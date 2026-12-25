"""Tiny loopback fixture for testing process changes, chat transport and UI loading."""

import argparse
import gzip
import json
import os
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

parser = argparse.ArgumentParser()
parser.add_argument("--host")
parser.add_argument("--port", type=int)
parser.add_argument("--alias")
args, _ = parser.parse_known_args()


class Handler(BaseHTTPRequestHandler):
    def log_message(self, *_):
        pass

    def send(self, body, mime="application/json", compressed=False):
        self.send_response(200)
        self.send_header("Content-Type", mime)
        if compressed:
            self.send_header("Content-Encoding", "gzip")
            body = gzip.compress(body)
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def do_GET(self):
        if self.path == "/":
            self.send(
                b"<!doctype html><html><head><title>Fixture</title></head><body><main>Native fixture</main></body></html>",
                "text/html",
                True,
            )
        elif self.path == "/props":
            self.send(b'{"role":"MODEL"}')
        else:
            model = "wrong" if args.alias == "bad" else args.alias
            self.send(json.dumps({"data": [{"id": model}]}).encode())

    def do_POST(self):
        body = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
        text = f"{args.alias} pid={os.getpid()} {body['messages'][-1]['content']}"
        payload = {"model": args.alias, "choices": [{"delta": {"content": text}}]}
        self.send(
            ("data: " + json.dumps(payload) + "\n\ndata: [DONE]\n\n").encode(), "text/event-stream"
        )


if __name__ == "__main__":
    ThreadingHTTPServer((args.host, args.port), Handler).serve_forever()
