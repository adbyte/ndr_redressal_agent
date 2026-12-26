"""Readiness and isolated demo check against the public submission origin."""

import argparse
from urllib.parse import urlsplit

import httpx


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("origin")
    origin = parser.parse_args().origin.rstrip("/")
    url = urlsplit(origin)
    if (
        url.scheme != "https"
        or not url.hostname
        or url.path
        or url.query
        or url.fragment
        or url.username
    ):
        parser.error("Use the public HTTPS origin only")
    with httpx.Client(base_url=origin, timeout=120) as client:
        assert "text/html" in client.get("/").raise_for_status().headers["content-type"]
        data = client.get("/health/ready").raise_for_status().json()
        assert data["status"] == "ready" and data["checks"]["tms"]["configured"]
        assert client.get("/api/ops/metrics").status_code in (401, 403)
        assert client.post("/internal/worker/tick").status_code == 404
        replay = client.post("/api/preview").raise_for_status().json()
        assert replay["events"] > 0 and replay["reply"]
        # Validation only. Never send credentials to a deployment probe.
        assert client.post("/api/eval/conversations", json={}).status_code == 422
    print("Public application, readiness, operator protection and isolated preview passed.")
    print("Verify evaluator flag, signed scheduler calls and sandbox write-backs separately.")


if __name__ == "__main__":
    main()
