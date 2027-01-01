"""Receives Alertmanager webhooks on loopback and prints one JSON line per alert."""

from __future__ import annotations

import json
from http.server import BaseHTTPRequestHandler, HTTPServer


class Handler(BaseHTTPRequestHandler):
    def do_POST(self) -> None:  # noqa: N802
        payload = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
        for alert in payload["alerts"]:
            print(json.dumps({"receiver": payload["receiver"], "status": alert["status"],
                              "labels": alert["labels"]}), flush=True)
        self.send_response(200)
        self.end_headers()

    def log_message(self, format: str, *args) -> None:  # noqa: A002
        return


if __name__ == "__main__":
    HTTPServer(("127.0.0.1", 9095), Handler).serve_forever()
