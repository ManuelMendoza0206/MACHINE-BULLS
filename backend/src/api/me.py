"""Router de identidad del MVP.

`GET /api/v1/me` devuelve el usuario autenticado (via Bearer JWT de Supabase)
o el usuario demo si corre sin autenticacion.
"""

from __future__ import annotations

from datetime import UTC, datetime
from typing import Annotated

from fastapi import APIRouter, Depends, Form, HTTPException, Query, UploadFile
from fastapi.responses import Response
from sqlalchemy.orm import Session

from db.session import get_session
from domain.models import User
from domain.schemas import CanonicalPhotoResponse, MeResponse
from services import storage
from services.auth import get_current_user
from services.image_upload import read_validated_image
from services.pose_check import validate_apose

router = APIRouter(prefix="/api/v1", tags=["me"])

SessionDep = Annotated[Session, Depends(get_session)]
UserDep = Annotated[User, Depends(get_current_user)]


def _me_response(user: User) -> MeResponse:
    """Construye MeResponse con la foto canónica/predeterminada privada del usuario."""
    has_photo = bool(getattr(user, "canonical_consent", False) and getattr(user, "canonical_photo_path", None))
    photo_path = user.canonical_photo_path if has_photo else None
    return MeResponse(
        user_id=user.id,
        email=user.email,
        has_default_vton_photo=has_photo,
        default_vton_photo_url=storage.url_for(photo_path) if photo_path else None,
    )


def _store_canonical_photo(user: User, session: Session, upload: UploadFile) -> str:
    """Valida imagen + persona visible, persiste bajo `usuarios/` y registra consentimiento."""
    contenido, _image = read_validated_image(upload, "canonical_photo")
    pose = validate_apose(contenido)
    if not pose.ok:
        raise HTTPException(status_code=422, detail=f"No se pudo validar la foto para el probador: {pose.reason}")

    old_path = user.canonical_photo_path
    rel_path, url = storage.save_image(contenido, f"user_photos/{user.id}/canonical")

    user.canonical_photo_path = rel_path
    user.canonical_consent = True
    user.canonical_consent_at = datetime.now(UTC)
    session.commit()
    session.refresh(user)

    if old_path and old_path != rel_path:
        storage.delete_file(old_path)

    return url


def _remove_canonical_photo(user: User, session: Session) -> None:
    """Elimina la foto canónica física y revoca el consentimiento del usuario."""
    if user.canonical_photo_path:
        storage.delete_file(user.canonical_photo_path)

    user.canonical_photo_path = None
    user.canonical_consent = False
    user.canonical_consent_at = None
    session.commit()
    session.refresh(user)


@router.get("/me", response_model=MeResponse)
def me(user: UserDep) -> MeResponse:
    """Usuario actual autenticado o demo."""
    return _me_response(user)


@router.post("/me/vton-photo", response_model=MeResponse)
async def upload_default_vton_photo(
    user_image: UploadFile,
    session: SessionDep,
    user: UserDep,
) -> MeResponse:
    """Alias simplificado para guardar o reemplazar la foto canónica por defecto tras aceptar consentimiento."""
    _store_canonical_photo(user, session, user_image)
    return _me_response(user)


@router.delete("/me/vton-photo", response_model=MeResponse)
def delete_default_vton_photo(
    session: SessionDep,
    user: UserDep,
) -> MeResponse:
    """Elimina la foto corporal por defecto guardada en el perfil del usuario."""
    _remove_canonical_photo(user, session)
    return _me_response(user)


@router.get("/me/canonical-photo", response_model=CanonicalPhotoResponse)
def get_canonical_photo(user: UserDep) -> CanonicalPhotoResponse:
    """Devuelve el estado de la foto canónica del usuario y su URL si existe."""
    if not user.canonical_consent or not user.canonical_photo_path:
        return CanonicalPhotoResponse(has_canonical=False)

    return CanonicalPhotoResponse(
        has_canonical=True,
        photo_url=storage.url_for(user.canonical_photo_path),
        consent_at=user.canonical_consent_at,
    )


@router.post("/me/canonical-photo", response_model=CanonicalPhotoResponse)
def upload_canonical_photo(
    user: UserDep,
    session: SessionDep,
    file: UploadFile,
    consent: Annotated[bool, Form(...)],
) -> CanonicalPhotoResponse:
    """Sube o actualiza la foto canónica con consentimiento informado explícito."""
    if not consent:
        raise HTTPException(
            status_code=400,
            detail="Debe otorgar consentimiento informado explícito para almacenar su foto canónica.",
        )

    url = _store_canonical_photo(user, session, file)
    return CanonicalPhotoResponse(
        has_canonical=True,
        photo_url=url,
        consent_at=user.canonical_consent_at,
        message="Foto canónica guardada exitosamente con consentimiento informado.",
    )


@router.delete("/me/canonical-photo", response_model=CanonicalPhotoResponse)
def delete_canonical_photo(user: UserDep, session: SessionDep) -> CanonicalPhotoResponse:
    """Elimina la foto canónica física y revoca el consentimiento del usuario."""
    _remove_canonical_photo(user, session)
    return CanonicalPhotoResponse(
        has_canonical=False,
        message="Foto canónica y consentimiento eliminados correctamente.",
    )


@router.post("/me/purge-photos")
@router.post("/auth/purge-photos")
def purge_user_photos(user: UserDep) -> dict:
    """Purga las fotos temporales de pose y silueta del usuario actual."""
    eliminados = storage.purge_user_human_photos(user.id)
    return {
        "status": "ok",
        "purged_count": len(eliminados),
        "message": "Fotos temporales purgadas correctamente por solicitud de privacidad.",
    }


@router.get("/media/private/{relative_path:path}")
def serve_private_media(
    relative_path: str,
    token: Annotated[str, Query(...)],
) -> Response:
    """Sirve fotos privadas de usuarios exclusivamente mediante token HMAC firmado y temporal."""
    if not storage.is_private_path(relative_path) or not storage.verify_private_media_token(relative_path, token):
        raise HTTPException(status_code=403, detail="Acceso no autorizado a media privada.")
    try:
        data = storage.read_bytes(relative_path)
    except FileNotFoundError as exc:
        raise HTTPException(status_code=404, detail="Archivo no encontrado.") from exc
    media_type = "image/png" if relative_path.lower().endswith(".png") else "image/jpeg"
    return Response(
        content=data,
        media_type=media_type,
        headers={"Cache-Control": "private, max-age=300"},
    )
