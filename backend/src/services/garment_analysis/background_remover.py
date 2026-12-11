"""Segmentacion y remocion de fondo para prendas de vestir con rembg.

Utiliza rembg con la sesion 'isnet-general-use' (segmentacion general de objetos
para prendas sueltas, abrigos, calzado y accesorios sin triplicar mascaras) y cae a
'u2net_cloth_seg' con cc='attire' solo si se solicita explicitamente. Devuelve RGBA.

Incluye cache thread-safe de la sesion del modelo y fallback seguro si rembg
o la descarga del modelo fallan.
"""

from __future__ import annotations

import io
import logging
import os
import threading
from typing import Any

from PIL import Image

logger = logging.getLogger(__name__)

_lock = threading.Lock()
_rembg_session: Any = None
_rembg_available: bool | None = None


def is_rembg_available() -> bool:
    """Verifica si rembg y su backend onnxruntime estan disponibles.

    En ejecucion de tests (pytest sin USE_REAL_REMBG=1), se desactiva la descarga
    automatica de modelos pesados (~170MB) manteniendo los tests rapidos y offline.
    """
    global _rembg_available
    if _rembg_available is not None:
        return _rembg_available

    # Evitar descarga pesada de modelos ONNX durante CI/pytest rapido a menos que se solicite
    if os.environ.get("USE_REAL_REMBG") != "1" and (
        os.environ.get("PYTEST_CURRENT_TEST") or os.environ.get("REMBG_DISABLED") == "1"
    ):
        return False

    try:
        import rembg  # noqa: F401

        _rembg_available = True
    except Exception as exc:  # noqa: BLE001
        logger.warning("rembg no disponible: %s", exc)
        _rembg_available = False
    return _rembg_available


def get_cloth_segmentation_session(model_name: str = "isnet-general-use") -> Any:
    """Singleton perezoso de la sesion rembg para prendas de vestir."""
    global _rembg_session
    if _rembg_session is None and is_rembg_available():
        with _lock:
            if _rembg_session is None:
                try:
                    from rembg import new_session

                    logger.info("Cargando sesion rembg con modelo %s...", model_name)
                    _rembg_session = new_session(model_name)
                except Exception as exc:  # noqa: BLE001
                    logger.warning(
                        "Fallo al inicializar sesion rembg (%s): %s. Se intentara sin sesion fija.",
                        model_name,
                        exc,
                    )
                    _rembg_session = False
    return _rembg_session if _rembg_session is not False else None


def trim_transparent_padding(
    image: Image.Image,
    padding_ratio: float = 0.06,
    alpha_threshold: int = 16,
) -> Image.Image:
    """Recorta margenes transparentes sobrantes manteniendo un aire simetrico alrededor de la prenda."""
    rgba = image.convert("RGBA")
    alpha = rgba.getchannel("A")
    clean_alpha = alpha.point(lambda a: a if a > alpha_threshold else 0)
    bbox = clean_alpha.getbbox() or alpha.getbbox()
    if bbox is None:
        return rgba

    bw = bbox[2] - bbox[0]
    bh = bbox[3] - bbox[1]
    if bw < 8 or bh < 8:
        return rgba

    pad = max(8, int(max(bw, bh) * padding_ratio))
    crop_box = (
        max(0, bbox[0] - pad),
        max(0, bbox[1] - pad),
        min(rgba.width, bbox[2] + pad),
        min(rgba.height, bbox[3] + pad),
    )
    if crop_box == (0, 0, rgba.width, rgba.height):
        return rgba
    return rgba.crop(crop_box)


def remove_background(
    image: Image.Image,
    model_name: str = "isnet-general-use",
    fallback_to_original: bool = True,
) -> Image.Image:
    """Elimina el fondo de una prenda y devuelve una imagen RGBA con canal alfa.

    Args:
        image: Imagen de entrada (PIL Image en cualquier modo).
        model_name: Modelo de rembg (por defecto 'isnet-general-use').
        fallback_to_original: Si falla la remocion, devuelve la original en RGBA.

    Returns:
        Image.Image en modo RGBA.
    """
    if not is_rembg_available():
        return image.convert("RGBA")

    try:
        from rembg import remove

        session = get_cloth_segmentation_session(model_name)
        extra_kwargs: dict[str, Any] = {"cc": "attire"} if model_name == "u2net_cloth_seg" else {}
        if session is not None:
            result = remove(image, session=session, **extra_kwargs)
        else:
            result = remove(image, **extra_kwargs)

        if isinstance(result, bytes):
            result = Image.open(io.BytesIO(result))

        rgba = result.convert("RGBA")
        if max(rgba.width, rgba.height) >= 128:
            return trim_transparent_padding(rgba)
        return rgba
    except Exception as exc:
        logger.warning(
            "Error en remocion de fondo con rembg: %s. Aplicando fallback.", exc
        )
        if fallback_to_original:
            return image.convert("RGBA")
        raise
