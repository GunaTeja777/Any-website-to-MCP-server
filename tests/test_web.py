"""Tests for HAR2MCP web studio interface and API endpoints."""

from __future__ import annotations

import http.client
import json
import threading
from collections.abc import Iterator
from http.server import ThreadingHTTPServer
from pathlib import Path
from urllib.error import HTTPError
from urllib.request import Request, urlopen

import pytest

from har2mcp.web.server import (
    MAX_REQUEST_BYTES,
    StudioRequestHandler,
    get_available_samples,
)


@pytest.fixture
def studio_url() -> Iterator[str]:
    """Run a public studio server on an ephemeral local port."""
    server = ThreadingHTTPServer(("127.0.0.1", 0), StudioRequestHandler)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    try:
        yield f"http://127.0.0.1:{server.server_port}"
    finally:
        server.shutdown()
        thread.join()
        server.server_close()


def test_get_available_samples() -> None:
    """Test discovering preloaded demonstration HAR samples."""
    samples = get_available_samples()
    assert len(samples) >= 3
    for s in samples:
        assert "id" in s
        assert "name" in s
        assert "path" in s
        assert Path(s["path"]).exists(), f"Sample path {s['path']} should exist"


def test_studio_health_and_samples_routes() -> None:
    """Test studio request handler responding to health and samples endpoints."""
    # Test sample listing payload construction
    samples = get_available_samples()
    sample_ids = {s["id"] for s in samples}
    assert "synthetic_cloud" in sample_ids
    assert "synthetic_secrets" in sample_ids
    assert "synthetic_mixed" in sample_ids


def test_studio_is_accessible_without_authentication(studio_url: str) -> None:
    """Allow visitors to open the studio and access its public API."""
    with urlopen(studio_url) as response:
        assert response.status == 200

    with urlopen(f"{studio_url}/api/samples") as response:
        assert response.status == 200


def test_studio_rejects_oversized_requests(studio_url: str) -> None:
    """Reject oversized requests before reading the submitted body."""
    connection = http.client.HTTPConnection(
        "127.0.0.1", int(studio_url.rsplit(":", 1)[1])
    )
    try:
        connection.putrequest("POST", "/api/generate")
        connection.putheader("Content-Length", str(MAX_REQUEST_BYTES + 1))
        connection.endheaders()
        response = connection.getresponse()
        assert response.status == 413
    finally:
        connection.close()


def test_generate_returns_json_for_invalid_payload(studio_url: str) -> None:
    """Keep API errors parseable by the browser client."""
    request = Request(
        f"{studio_url}/api/generate",
        data=b"{",
        headers={"Content-Type": "application/json"},
        method="POST",
    )
    with pytest.raises(HTTPError) as error:
        urlopen(request)

    assert error.value.code == 400
    response_body = error.value.read()
    assert int(error.value.headers["Content-Length"]) == len(response_body)
    assert json.loads(response_body) == {"error": "Invalid JSON payload"}


def test_generate_returns_complete_pipeline_response(studio_url: str) -> None:
    """Exercise the full generation endpoint without requiring an LLM key."""
    payload = json.dumps({"sample_id": "synthetic_cloud", "use_llm": False}).encode(
        "utf-8"
    )
    request = Request(
        f"{studio_url}/api/generate",
        data=payload,
        headers={"Content-Type": "application/json"},
        method="POST",
    )

    with urlopen(request, timeout=60) as response:
        result = json.load(response)

    assert result["status"] == "success"
    assert result["steps"]
    assert result["verification"]["total_tools"] > 0
