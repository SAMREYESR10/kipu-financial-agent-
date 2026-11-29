"""Run this on the user's computer, not inside GitHub Codespaces.

It receives Belo's localhost OAuth redirect and forwards only code/state to
an authenticated, temporary HTTPS endpoint in the user's Codespace.
"""
from __future__ import annotations

import argparse
import json
from http.server import BaseHTTPRequestHandler, HTTPServer
from urllib.error import URLError, HTTPError
from urllib.request import Request, urlopen
from urllib.parse import urlparse, parse_qs


class CallbackHandler(BaseHTTPRequestHandler):
    remote_url = ""
    bridge_token = ""

    def do_GET(self):
        parsed = urlparse(self.path)
        if parsed.path != "/callback":
            self.send_error(404)
            return
        params = parse_qs(parsed.query)
        code = params.get("code", [None])[0]
        state = params.get("state", [None])[0]
        error = params.get("error", [None])[0]
        if not error and (not code or not state):
            self.send_error(400, "Missing OAuth code/state")
            return

        payload = json.dumps({"code": code, "state": state, "error": error}).encode("utf-8")
        request = Request(
            self.remote_url,
            data=payload,
            headers={
                "Content-Type": "application/json",
                "Authorization": f"Bearer {self.bridge_token}",
            },
            method="POST",
        )
        try:
            with urlopen(request, timeout=20) as response:
                result = json.loads(response.read().decode("utf-8"))
                if response.status != 200 or not result.get("ok"):
                    raise RuntimeError("Codespaces bridge rejected the callback")
            message = (
                "Belo authorization callback forwarded successfully. "
                "You can return to the Kipu terminal."
            )
            status = 200
        except (HTTPError, URLError, TimeoutError, RuntimeError, ValueError) as exc:
            message = f"Could not forward the OAuth callback: {exc}"
            status = 502

        body = message.encode("utf-8")
        self.send_response(status)
        self.send_header("Content-Type", "text/plain; charset=utf-8")
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store")
        self.end_headers()
        self.wfile.write(body)

    def log_message(self, fmt, *args):
        # Avoid logging OAuth query strings, which contain the authorization code.
        print("Local OAuth bridge: callback request received.")


def main():
    parser = argparse.ArgumentParser(description="Forward Belo localhost OAuth callback to Kipu in Codespaces.")
    parser.add_argument("--remote-url", required=True, help="Temporary HTTPS Codespaces bridge endpoint.")
    parser.add_argument("--token", required=True, help="One-time bridge token printed by the Codespaces script.")
    args = parser.parse_args()

    parsed = urlparse(args.remote_url)
    if parsed.scheme != "https" or not parsed.hostname or not parsed.path.endswith("/oauth/callback"):
        raise SystemExit("remote-url must be the HTTPS Codespaces /oauth/callback endpoint.")

    CallbackHandler.remote_url = args.remote_url
    CallbackHandler.bridge_token = args.token
    server = HTTPServer(("127.0.0.1", 33418), CallbackHandler)
    print("Local OAuth bridge listening at http://localhost:33418/callback")
    print("Now open the Belo authorization URL from the Codespaces terminal.")
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        print("\\nStopping local OAuth bridge.")
    finally:
        server.server_close()


if __name__ == "__main__":
    main()
