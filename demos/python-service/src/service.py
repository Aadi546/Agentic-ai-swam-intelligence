"""Small checkout API used as an original, controlled demonstration service."""
import json
import os
import traceback
import uuid
from datetime import UTC, datetime
from http.server import BaseHTTPRequestHandler, HTTPServer
from urllib.parse import parse_qs, urlparse


def checkout(subtotal, tax_rate=None):
    """Guest checkout has no tax. Explicit rates remain unchanged."""
    if subtotal < 0:
        raise ValueError("subtotal must be nonnegative")
    rate = 0 if tax_rate is None else tax_rate
    return {"subtotal": subtotal, "total": round(subtotal * (1 + rate), 2)}


class Handler(BaseHTTPRequestHandler):
    def do_GET(self):  # noqa: N802 -- standard library callback name
        try:
            query = parse_qs(urlparse(self.path).query)
            subtotal = float(query.get("subtotal", ["100"])[0])
            tax = float(query["tax"][0]) if "tax" in query else None
            body = checkout(subtotal, tax)
            self.send_response(200)
        except (ValueError, TypeError) as exc:
            if os.getenv("DEPLOYMENT_ID"):
                print(json.dumps({"kind": "runtime_event", "event_id": uuid.uuid4().hex,
                    "deployment_id": os.environ["DEPLOYMENT_ID"], "commit": os.environ["SOURCE_COMMIT"],
                    "error_type": type(exc).__name__, "message": str(exc), "stack_trace": traceback.format_exc(),
                    "location": "src/service.py:checkout", "timestamp": datetime.now(UTC).isoformat()}), flush=True)
            body = {"error": str(exc)}
            self.send_response(500)
        self.send_header("Content-Type", "application/json")
        self.end_headers()
        self.wfile.write(json.dumps(body).encode())


if __name__ == "__main__":
    print("Checkout service: http://127.0.0.1:9001/?subtotal=100")
    HTTPServer((os.getenv("BIND_HOST", "127.0.0.1"), 9001), Handler).serve_forever()
