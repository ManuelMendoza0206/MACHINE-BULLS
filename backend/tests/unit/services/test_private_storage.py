"""Tests de privacidad para almacenamiento de fotos de usuario (`usuarios/`, `humanos/`)."""

from __future__ import annotations

import dataclasses
from pathlib import Path
from typing import Any
from unittest.mock import MagicMock

from fastapi.testclient import TestClient

from config import settings as base_settings
from main import app
from services import storage


def test_private_user_photo_azure_uses_private_container_and_sas_url(
    tmp_path: Path, monkeypatch: Any
) -> None:
    """Las fotos de usuario se suben al contenedor privado sin acceso anonimo y con SAS temporal."""
    mock_blob_client = MagicMock()
    mock_private_container = MagicMock()
    mock_private_container.exists.return_value = False
    mock_private_container.get_blob_client.return_value = mock_blob_client

    mock_service_client = MagicMock()
    mock_service_client.primary_endpoint = "https://stylemestorage.blob.core.windows.net"
    mock_service_client.get_container_client.return_value = mock_private_container

    monkeypatch.setattr(storage, "get_blob_service_client", lambda: mock_service_client)

    cfg = dataclasses.replace(
        base_settings,
        media_dir=tmp_path,
        azure_storage_connection_string=(
            "DefaultEndpointsProtocol=https;AccountName=stylemestorage;"
            "AccountKey=dGVzdC1rZXktMzItYnl0ZXMtZm9yLXNhcw==;EndpointSuffix=core.windows.net"
        ),
        azure_storage_container_name="styleme",
        azure_private_container_name="styleme-private",
        azure_storage_public_url_base=None,
    )
    monkeypatch.setattr(storage, "settings", cfg)

    rel, url = storage.save_image(b"private-user-bytes", "user_photos/u-1/canonical", "jpg")

    assert rel.startswith("usuarios/u-1/canonical/")
    mock_service_client.get_container_client.assert_called_with("styleme-private")
    # El contenedor privado se crea sin `public_access`
    mock_private_container.create_container.assert_called_once_with()
    assert url.startswith("https://stylemestorage.blob.core.windows.net/styleme-private/usuarios/")
    assert "sig=" in url


def test_local_private_media_blocks_direct_static_and_requires_signed_token(
    tmp_path: Path, monkeypatch: Any
) -> None:
    """En modo local, `/media/usuarios/*` y `/media/humanos/*` devuelven 403 y solo sirven con token."""
    cfg = dataclasses.replace(
        base_settings,
        media_dir=tmp_path,
        azure_storage_connection_string=None,
    )
    monkeypatch.setattr(storage, "settings", cfg)

    payload = b"secret-body-photo"
    rel, signed_url = storage.save_image(payload, "user_photos/u-2/canonical", "jpg")

    client = TestClient(app)

    # Acceso directo al disco estatico bloqueado
    assert client.get(f"/media/{rel}").status_code == 403
    assert client.get("/media/humanos/any/pic.jpg").status_code == 403

    # Endpoint firmado sin token o con token invalido rechazado
    api_path = signed_url.split("http://localhost:8000", 1)[-1].split("?", 1)[0]
    assert client.get(f"{api_path}?token=invalido").status_code == 403

    # Con el token firmado valido devuelve los bytes con Cache-Control private
    ok_resp = client.get(signed_url.replace("http://localhost:8000", ""))
    assert ok_resp.status_code == 200
    assert ok_resp.content == payload
    assert "private" in ok_resp.headers.get("cache-control", "")
