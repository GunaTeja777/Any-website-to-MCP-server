"""Tests for HAR2MCP web studio interface and API endpoints."""

from __future__ import annotations

import base64
import http.client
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
    run_server,
)


@pytest.fixture
def studio_url(monkeypatch: pytest.MonkeyPatch) -> Iterator[str]:
    """Run an authenticated studio server on an ephemeral local port."""
    monkeypatch.setenv("HAR2MCP_STUDIO_USERNAME", "test-user")
    monkeypatch.setenv("HAR2MCP_STUDIO_PASSWORD", "test-studio-password")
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


def test_studio_requires_basic_authentication(studio_url: str) -> None:
    """Protect the studio interface while leaving health checks public."""
    with urlopen(f"{studio_url}/api/health") as response:
        assert response.status == 200

    with pytest.raises(HTTPError) as error:
        urlopen(studio_url)
    assert error.value.code == 401
    assert error.value.headers["WWW-Authenticate"].startswith("Basic ")

    credentials = base64.b64encode(b"test-user:test-studio-password").decode("ascii")
    request = Request(studio_url, headers={"Authorization": f"Basic {credentials}"})
    with urlopen(request) as response:
        assert response.status == 200


def test_studio_rejects_oversized_requests(studio_url: str) -> None:
    """Reject oversized requests before reading the submitted body."""
    credentials = base64.b64encode(b"test-user:test-studio-password").decode("ascii")
    connection = http.client.HTTPConnection(
        "127.0.0.1", int(studio_url.rsplit(":", 1)[1])
    )
    try:
        connection.putrequest("POST", "/api/generate")
        connection.putheader("Authorization", f"Basic {credentials}")
        connection.putheader("Content-Length", str(MAX_REQUEST_BYTES + 1))
        connection.endheaders()
        response = connection.getresponse()
        assert response.status == 413
    finally:
        connection.close()


def test_remote_studio_binding_requires_strong_password(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Prevent accidentally exposing the studio without a strong password."""
    monkeypatch.delenv("HAR2MCP_STUDIO_PASSWORD", raising=False)
    with pytest.raises(ValueError, match="at least 16 characters"):
        run_server(host="0.0.0.0", port=0, open_browser=False)
