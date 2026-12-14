"""Almacenamiento de imagenes en Azure Blob Storage con fallback local.

Soporta dos modos de operacion:
1. Modo Azure Blob Storage (produccion / suscripcion Azure de estudiantes):
   Guarda en un contenedor unico (`styleme`) bajo carpetas virtuales en espanol:
   - `prendas/`: imagenes crudas subidas y PNGs recortados sin fondo.
   - `probador/`: imagenes generadas por la IA CatVTON.
   - `humanos/`: fotos de usuarios en A-Pose.
   Las URLs publicas devueltas apuntan a Azure Blob Storage o Azure CDN.
2. Modo Local (desarrollo rapido, tests unitarios y CI):
   Si `AZURE_STORAGE_CONNECTION_STRING` no esta seteada, guarda en `settings.media_dir`
   y sirve via StaticFiles de FastAPI.
"""

from __future__ import annotations

import hashlib
import hmac
import logging
import time
import uuid
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any

from config import settings

logger = logging.getLogger(__name__)

# Mapeo de subcarpetas en ingles heredadas del MVP a prefijos en espanol limpios
FOLDER_MAP: dict[str, str] = {
    "garments": "prendas",
    "humans": "humanos",
    "user_photos": "usuarios",
    "vton": "probador",
}
_PRIVATE_PREFIXES = ("usuarios/", "humanos/")
_DEV_MEDIA_SIGNING_SECRET = "styleme-private-media-dev-only-key-32bytes!!"

_blob_service_client: Any = None
_azure_cors_configured = False


def is_private_path(relative_path: str) -> bool:
    """Devuelve True para rutas sensibles de usuario (`usuarios/`, `humanos/`)."""
    normalized = relative_path.lstrip("/")
    return normalized.startswith(_PRIVATE_PREFIXES)


def _signing_key() -> bytes:
    """Secreto HMAC para firmar URLs temporales de fotos privadas locales."""
    if settings.vton_share_secret and len(settings.vton_share_secret) >= 32:
        return settings.vton_share_secret.encode("utf-8")
    if settings.supabase_jwt_secret and len(settings.supabase_jwt_secret) >= 32:
        return settings.supabase_jwt_secret.encode("utf-8")
    if settings.environment.lower() in {"production", "prod"}:
        raise RuntimeError(
            "VTON_SHARE_SECRET o SUPABASE_JWT_SECRET (>=32 caracteres) requerido en produccion."
        )
    return _DEV_MEDIA_SIGNING_SECRET.encode("utf-8")


def _bucket_expiry(bucket_seconds: int = 3600) -> int:
    """Expira en 1-2h pero estable dentro de la misma ventana horaria para evitar drift en respuestas."""
    now = int(time.time())
    return ((now // bucket_seconds) + 2) * bucket_seconds


def sign_private_media_token(relative_path: str, *, bucket_seconds: int = 3600) -> str:
    """Firma `{exp}.{hmac_sha256}` ligada al path relativo exacto."""
    norm = relative_path.lstrip("/")
    exp = _bucket_expiry(bucket_seconds)
    msg = f"{norm}:{exp}".encode()
    sig = hmac.new(_signing_key(), msg, hashlib.sha256).hexdigest()
    return f"{exp}.{sig}"


def verify_private_media_token(relative_path: str, token: str) -> bool:
    """Verifica firma HMAC y vigencia temporal del token para media privada."""
    if not token or "." not in token:
        return False
    exp_str, provided_sig = token.split(".", 1)
    try:
        exp = int(exp_str)
    except ValueError:
        return False
    if exp < int(time.time()):
        return False
    norm = relative_path.lstrip("/")
    expected_sig = hmac.new(_signing_key(), f"{norm}:{exp}".encode(), hashlib.sha256).hexdigest()
    return hmac.compare_digest(provided_sig, expected_sig)


def _parse_conn_kv(conn_str: str) -> dict[str, str]:
    pairs: dict[str, str] = {}
    for part in conn_str.split(";"):
        if "=" in part:
            k, v = part.split("=", 1)
            pairs[k.strip()] = v.strip()
    return pairs


def get_blob_service_client() -> Any:
    """Singleton perezoso del cliente de Azure Blob Storage."""
    global _blob_service_client
    if _blob_service_client is None and settings.azure_storage_connection_string:
        try:
            from azure.storage.blob import BlobServiceClient

            _blob_service_client = BlobServiceClient.from_connection_string(
                settings.azure_storage_connection_string
            )
        except Exception as exc:  # noqa: BLE001
            logger.warning("No se pudo inicializar Azure BlobServiceClient: %s", exc)
            return None
    return _blob_service_client


def ensure_azure_cors(client: Any | None = None) -> bool:
    """Configura CORS en Azure Blob Storage para permitir edicion de recortes en canvas."""
    global _azure_cors_configured
    if _azure_cors_configured:
        return True
    service_client = client or get_blob_service_client()
    if service_client is None:
        return False
    try:
        from azure.storage.blob import CorsRule

        service_client.set_service_properties(
            cors=[
                CorsRule(
                    allowed_origins=["*"],
                    allowed_methods=["GET", "HEAD", "OPTIONS"],
                    allowed_headers=["*"],
                    exposed_headers=["*"],
                    max_age_in_seconds=86400,
                )
            ]
        )
        _azure_cors_configured = True
        return True
    except Exception as exc:  # noqa: BLE001
        logger.warning("Fallo al configurar CORS en Azure Blob Storage: %s", exc)
        return False


def ensure_azure_container(container_name: str | None = None, *, public: bool | None = None) -> Any:
    """Asegura la existencia del contenedor en Azure (publico para prendas/VTON, privado para usuarios)."""
    client = get_blob_service_client()
    if client is None:
        return None
    ensure_azure_cors(client)
    name = container_name or settings.azure_storage_container_name
    is_public = (name != settings.azure_private_container_name) if public is None else public
    container_client = client.get_container_client(name)
    try:
        if not container_client.exists():
            if is_public:
                from azure.storage.blob import PublicAccess

                container_client.create_container(public_access=PublicAccess.Blob)
                logger.info("Contenedor Azure creado con acceso publico a blobs: %s", name)
            else:
                container_client.create_container()
                logger.info("Contenedor Azure privado creado (sin acceso anonimo): %s", name)
    except Exception as exc:  # noqa: BLE001
        logger.warning("Fallo al verificar/crear contenedor Azure (%s): %s", name, exc)
    return container_client


def _resolve_azure_container(container_name: str, *, public: bool) -> Any:
    """Invoca ensure_azure_container conservando compatibilidad con mocks sin argumentos."""
    if container_name == settings.azure_storage_container_name and public:
        return ensure_azure_container()
    try:
        return ensure_azure_container(container_name, public=public)
    except TypeError:
        return ensure_azure_container()


def save_image(content: bytes, subfolder: str, ext: str = "jpg") -> tuple[str, str]:
    """Guarda bytes y devuelve (path_relativo, url_publica).

    Guarda copia en cache local de disco y, si Azure esta configurado, sube
    el blob al contenedor configurado con su Content-Type correcto.
    """
    parts = subfolder.split("/", 1)
    carpeta = FOLDER_MAP.get(parts[0], parts[0])
    if len(parts) == 2:
        carpeta = f"{carpeta}/{parts[1]}"
    nombre = f"{uuid.uuid4().hex}.{ext}"
    relativo = f"{carpeta}/{nombre}"

    # Cache local en disco
    destino_dir = settings.media_dir / carpeta
    destino_dir.mkdir(parents=True, exist_ok=True)
    destino = destino_dir / nombre
    destino.write_bytes(content)

    # Subida a Azure Blob Storage si esta disponible (contenedor privado para fotos humanas/usuarios)
    if settings.azure_storage_connection_string:
        try:
            from azure.storage.blob import ContentSettings

            target_container = (
                settings.azure_private_container_name
                if is_private_path(relativo)
                else settings.azure_storage_container_name
            )
            container = _resolve_azure_container(
                target_container,
                public=not is_private_path(relativo),
            )
            if container is not None:
                blob_client = container.get_blob_client(relativo)
                mime = "image/png" if ext.lower() == "png" else "image/jpeg"
                cache_ctrl = (
                    "private, max-age=300"
                    if is_private_path(relativo)
                    else "public, max-age=31536000, immutable"
                )
                blob_client.upload_blob(
                    content,
                    overwrite=True,
                    content_settings=ContentSettings(
                        content_type=mime,
                        cache_control=cache_ctrl,
                    ),
                )
                url = url_for(relativo)
                return relativo, url
        except Exception as exc:  # noqa: BLE001
            logger.warning(
                "Fallo al subir blob a Azure (%s): %s. Usando fallback local.",
                relativo,
                exc,
            )

    return relativo, url_for(relativo)


def url_for(relative_path: str) -> str:
    """URL publica o firmada segun sensibilidad de la ruta."""
    norm = relative_path.lstrip("/")
    if is_private_path(norm):
        if settings.azure_storage_connection_string:
            kv = _parse_conn_kv(settings.azure_storage_connection_string)
            account_name = kv.get("AccountName")
            account_key = kv.get("AccountKey")
            client = get_blob_service_client()
            if account_name and account_key and client is not None:
                try:
                    from azure.storage.blob import BlobSasPermissions, generate_blob_sas

                    exp_dt = datetime.fromtimestamp(_bucket_expiry(3600), tz=UTC)
                    sas = generate_blob_sas(
                        account_name=account_name,
                        container_name=settings.azure_private_container_name,
                        blob_name=norm,
                        account_key=account_key,
                        permission=BlobSasPermissions(read=True),
                        expiry=exp_dt,
                        start=datetime.now(UTC) - timedelta(minutes=5),
                    )
                    endpoint = client.primary_endpoint.rstrip("/")
                    return f"{endpoint}/{settings.azure_private_container_name}/{norm}?{sas}"
                except Exception as exc:  # noqa: BLE001
                    logger.warning("No se pudo generar SAS privado para %s: %s", norm, exc)

        token = sign_private_media_token(norm)
        return f"{settings.public_base_url.rstrip('/')}/api/v1/media/private/{norm}?token={token}"

    # Si hay un CDN o custom domain configurado (ej. Azure CDN)
    if settings.azure_storage_public_url_base:
        return f"{settings.azure_storage_public_url_base.rstrip('/')}/{norm}"

    # Si hay Azure Storage configurado directamente
    if settings.azure_storage_connection_string:
        client = get_blob_service_client()
        if client is not None:
            container = settings.azure_storage_container_name
            endpoint = client.primary_endpoint.rstrip("/")
            return f"{endpoint}/{container}/{norm}"

    # Fallback local via backend FastAPI /media
    return f"{settings.media_url_base}/{relative_path}"


def absolute_path(relative_path: str) -> Path:
    """Path absoluto en disco local del archivo."""
    return settings.media_dir / relative_path


def delete_file(relative_path: str) -> bool:
    """Elimina el archivo del almacenamiento local y Azure si existe."""
    if not relative_path:
        return False
    deleted = False
    media_root = settings.media_dir.resolve()
    local = (settings.media_dir / relative_path).resolve()
    if local.is_relative_to(media_root) and local.is_file():
        try:
            local.unlink()
            deleted = True
        except OSError as exc:
            logger.warning("Fallo al eliminar archivo local (%s): %s", local, exc)

    if settings.azure_storage_connection_string:
        containers = (
            (settings.azure_private_container_name, settings.azure_storage_container_name)
            if is_private_path(relative_path)
            else (settings.azure_storage_container_name,)
        )
        for cname in dict.fromkeys(containers):
            try:
                container = _resolve_azure_container(
                    cname,
                    public=(cname != settings.azure_private_container_name),
                )
                if container is not None:
                    container.delete_blob(relative_path)
                    deleted = True
            except Exception as exc:  # noqa: BLE001
                logger.warning("Fallo al eliminar blob en Azure (%s/%s): %s", cname, relative_path, exc)
    return deleted


delete_image = delete_file


def read_bytes(relative_path: str) -> bytes:
    """Lee los bytes del archivo desde cache local o descargando de Azure."""
    local = absolute_path(relative_path)
    if local.is_file():
        return local.read_bytes()

    if settings.azure_storage_connection_string:
        containers = (
            (settings.azure_private_container_name, settings.azure_storage_container_name)
            if is_private_path(relative_path)
            else (settings.azure_storage_container_name,)
        )
        for cname in dict.fromkeys(containers):
            try:
                container = _resolve_azure_container(
                    cname,
                    public=(cname != settings.azure_private_container_name),
                )
                if container is not None:
                    blob_client = container.get_blob_client(relative_path)
                    data = blob_client.download_blob().readall()
                    local.parent.mkdir(parents=True, exist_ok=True)
                    local.write_bytes(data)
                    return data
            except Exception as exc:  # noqa: BLE001
                logger.warning("Fallo al descargar blob de Azure (%s/%s): %s", cname, relative_path, exc)

    raise FileNotFoundError(f"Archivo no encontrado en storage: {relative_path}")


def _purge_azure_human_blobs(
    carpeta: str,
    max_age_seconds: float | None = None,
) -> list[str]:
    """Elimina blobs en Azure bajo `carpeta/` en contenedor privado y legado publico."""
    if not settings.azure_storage_connection_string:
        return []

    eliminados: list[str] = []
    containers = dict.fromkeys((settings.azure_private_container_name, settings.azure_storage_container_name))
    ahora = datetime.now(UTC)
    prefix = f"{carpeta.rstrip('/')}/"
    seen_container_ids: set[int] = set()
    for cname in containers:
        try:
            container = _resolve_azure_container(
                cname,
                public=(cname != settings.azure_private_container_name),
            )
            if container is None or id(container) in seen_container_ids:
                continue
            seen_container_ids.add(id(container))

            for blob in container.list_blobs(name_starts_with=prefix):
                nombre = getattr(blob, "name", None) or blob["name"]
                if max_age_seconds is not None:
                    last_modified = getattr(blob, "last_modified", None) or blob.get("last_modified")
                    if last_modified is None:
                        continue
                    if last_modified.tzinfo is None:
                        last_modified = last_modified.replace(tzinfo=UTC)
                    if (ahora - last_modified).total_seconds() < max_age_seconds:
                        continue
                container.delete_blob(nombre)
                short = nombre.rsplit("/", 1)[-1]
                if short not in eliminados:
                    eliminados.append(short)
        except Exception as exc:  # noqa: BLE001
            logger.warning("Fallo al purgar blobs humanos en Azure (%s/%s): %s", cname, carpeta, exc)

    return eliminados


def purge_expired_human_photos(
    max_age_hours: float = 24.0,
    base_dir: Path | None = None,
) -> list[str]:
    """Elimina del almacenamiento local y Azure las fotos de usuarios con mas de `max_age_hours`.

    Garantiza el cumplimiento estricto de la politica de privacidad de 24 horas:
    las fotos de personas en pose ('humanos') no deben persistir mas alla de su ventana
    autorizada de procesamiento.
    """
    media_path = base_dir if base_dir is not None else settings.media_dir
    carpeta = FOLDER_MAP.get("humans", "humanos")
    humanos_dir = media_path / carpeta
    limite_segundos = max_age_hours * 3600.0
    eliminados: list[str] = []

    if humanos_dir.exists() and humanos_dir.is_dir():
        ahora = time.time()
        for archivo in sorted(humanos_dir.rglob("*")):
            if not archivo.is_file():
                continue
            try:
                mtime = archivo.stat().st_mtime
                if (ahora - mtime) >= limite_segundos:
                    archivo.unlink(missing_ok=True)
                    eliminados.append(archivo.name)
                    logger.info(
                        "Foto humana expirada purgada (>%sh): %s",
                        max_age_hours,
                        archivo.name,
                    )
            except OSError as exc:
                logger.warning("No se pudo purgar archivo expirado %s: %s", archivo.name, exc)

    if base_dir is None:
        for nombre in _purge_azure_human_blobs(carpeta, max_age_seconds=limite_segundos):
            if nombre not in eliminados:
                eliminados.append(nombre)

    logger.info("Purga de fotos humanas completada: %d archivo(s) eliminados.", len(eliminados))
    return eliminados


def purge_all_human_photos(base_dir: Path | None = None) -> list[str]:
    """Elimina inmediatamente todas las fotos temporales de usuarios en local y Azure."""
    media_path = base_dir if base_dir is not None else settings.media_dir
    carpeta = FOLDER_MAP.get("humans", "humanos")
    humanos_dir = media_path / carpeta
    eliminados: list[str] = []

    if humanos_dir.exists() and humanos_dir.is_dir():
        for archivo in sorted(humanos_dir.rglob("*")):
            if not archivo.is_file():
                continue
            try:
                archivo.unlink(missing_ok=True)
                eliminados.append(archivo.name)
                logger.info("Foto humana purgada bajo demanda: %s", archivo.name)
            except OSError as exc:
                logger.warning("No se pudo purgar archivo %s: %s", archivo.name, exc)

    if base_dir is None:
        for nombre in _purge_azure_human_blobs(carpeta, max_age_seconds=None):
            if nombre not in eliminados:
                eliminados.append(nombre)

    return eliminados


def purge_user_human_photos(user_id: str, base_dir: Path | None = None) -> list[str]:
    """Delete only the temporary human photos stored under one user's prefix."""
    if not user_id or "/" in user_id or "\\" in user_id or user_id in {".", ".."}:
        raise ValueError("user_id inválido")
    media_path = base_dir if base_dir is not None else settings.media_dir
    relative_folder = Path(FOLDER_MAP["humans"]) / user_id
    local_folder = media_path / relative_folder
    deleted: list[str] = []
    if local_folder.exists():
        for path in local_folder.rglob("*"):
            if path.is_file():
                try:
                    path.unlink()
                    deleted.append(path.name)
                except OSError as exc:
                    logger.warning("No se pudo purgar foto temporal %s: %s", path, exc)
        try:
            local_folder.rmdir()
        except OSError:
            pass
    if base_dir is None and settings.azure_storage_connection_string:
        deleted.extend(_purge_azure_human_blobs(str(relative_folder), max_age_seconds=None))
    return deleted


