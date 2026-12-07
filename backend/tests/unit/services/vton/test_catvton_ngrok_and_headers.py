"""Tests unitarios para el lanzador `catvton_ngrok.py` y headers ngrok en `HttpVtonProvider`."""

from __future__ import annotations

import base64
from pathlib import Path
from typing import Any, ClassVar, Self
from unittest.mock import MagicMock, patch

import pytest

from scripts.catvton_ngrok import (
    build_catvton_cmd,
    normalize_public_tryon_url,
    resolve_catvton_dir,
    resolve_python_executable,
    upsert_env_file,
)
from services.vton import provider as vton_provider
from services.vton.provider import HttpVtonProvider


def test_normalize_public_tryon_url() -> None:
    assert normalize_public_tryon_url("https://demo.ngrok-free.dev") == "https://demo.ngrok-free.dev/tryon"
    assert normalize_public_tryon_url("https://demo.ngrok-free.dev/") == "https://demo.ngrok-free.dev/tryon"
    assert (
        normalize_public_tryon_url("https://demo.ngrok-free.dev/tryon")
        == "https://demo.ngrok-free.dev/tryon"
    )


def test_resolve_catvton_dir_and_python(tmp_path: Path) -> None:
    catvton_dir = tmp_path / "CatVTON"
    venv_py = catvton_dir / "venv" / "bin" / "python"
    venv_py.parent.mkdir(parents=True)
    venv_py.write_text("#!/bin/sh\n", encoding="utf-8")
    (catvton_dir / "server.py").write_text("print('ok')\n", encoding="utf-8")

    resolved = resolve_catvton_dir(str(catvton_dir))
    assert resolved == catvton_dir.resolve()
    assert resolve_python_executable(resolved) == str(venv_py.resolve())
    assert build_catvton_cmd(str(venv_py), catvton_dir / "server.py") == [
        str(venv_py),
        str(catvton_dir / "server.py"),
    ]


def test_upsert_env_file_preserves_comments_and_other_keys(tmp_path: Path) -> None:
    env_file = tmp_path / ".env"
    env_file.write_text(
        "# Comentario existente\n"
        "DATABASE_URL=sqlite:///./styleme.db\n"
        "VTON_PROVIDER=mock\n",
        encoding="utf-8",
    )

    upsert_env_file(
        env_file,
        {
            "VTON_PROVIDER": "catvton",
            "VTON_HTTP_URL": "https://abc.ngrok-free.dev/tryon",
        },
    )

    content = env_file.read_text(encoding="utf-8")
    assert "# Comentario existente" in content
    assert "DATABASE_URL=sqlite:///./styleme.db" in content
    assert "VTON_PROVIDER=catvton" in content
    assert "VTON_HTTP_URL=https://abc.ngrok-free.dev/tryon" in content


def test_http_vton_provider_adds_ngrok_skip_warning_header(monkeypatch: pytest.MonkeyPatch) -> None:
    captured_headers: dict[str, str] = {}

    class _FakeResp:
        status_code = 200
        headers: ClassVar[dict[str, str]] = {"content-type": "image/jpeg"}
        content = base64.b64decode("/9j/4AAQSkZJRgABAQAAAQABAAD/2wBDAAEBAQEBAQEBAQEBAQEB")

        def raise_for_status(self) -> None:
            return None

    class _FakeSession:
        def __enter__(self) -> Self:
            return self

        def __exit__(self, *args: object) -> None:
            return None

        def post(self, url: str, json: dict[str, Any], headers: dict[str, str]) -> _FakeResp:
            captured_headers.update(headers)
            return _FakeResp()

    monkeypatch.setattr("services.vton.provider.httpx.Client", lambda **kw: _FakeSession())

    p = HttpVtonProvider("https://abc123.ngrok-free.dev/tryon")
    out = p.try_on(b"human", b"garment", "a shirt", "upper")
    assert len(out) > 0
    assert captured_headers.get("ngrok-skip-browser-warning") == "1"


def test_is_catvton_server_reachable_sends_ngrok_header() -> None:
    ok_client = MagicMock()
    ok_client.get.return_value = MagicMock(status_code=200)
    ok_cm = MagicMock()
    ok_cm.__enter__.return_value = ok_client
    ok_cm.__exit__.return_value = False

    with patch("services.vton.provider.httpx.Client", return_value=ok_cm):
        assert (
            vton_provider.is_catvton_server_reachable("https://abc123.ngrok-free.dev/tryon")
            is True
        )

    ok_client.get.assert_called_with(
        "https://abc123.ngrok-free.dev/health",
        headers={"ngrok-skip-browser-warning": "1"},
    )
