"""Segmentacion y remocion de fondo para prendas de vestir con rembg.

Utiliza rembg con la sesion 'isnet-general-use' (segmentacion general de objetos
para prendas sueltas, abrigos, calzado y accesorios sin triplicar mascaras) y cae a
'u2net_cloth_seg' con cc='attire' solo si se solicita explicitamente. Devuelve RGBA.

Incluye cache thread-safe de la sesion del modelo y fallback seguro si rembg
o la descarga del modelo fallan.
"""

from __future__ import annotations

import gc
import io
import logging
import os
import threading
from typing import Any

from PIL import Image, ImageChops

logger = logging.getLogger(__name__)

_lock = threading.Lock()
_rembg_sessions: dict[str, Any] = {}
_rembg_available: bool | None = None

APPAREL_POSITIONS = frozenset({"top", "bottom", "dress", "outerwear"})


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
    """Singleton perezoso por modelo de la sesion rembg para prendas de vestir."""
    if model_name not in _rembg_sessions and is_rembg_available():
        with _lock:
            if model_name not in _rembg_sessions:
                try:
                    from rembg import new_session

                    logger.info("Cargando sesion rembg con modelo %s...", model_name)
                    _rembg_sessions[model_name] = new_session(model_name)
                except Exception as exc:  # noqa: BLE001
                    logger.warning(
                        "Fallo al inicializar sesion rembg (%s): %s. Se intentara sin sesion fija.",
                        model_name,
                        exc,
                    )
                    _rembg_sessions[model_name] = False
    cached = _rembg_sessions.get(model_name)
    return cached if cached is not False and cached is not None else None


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


def refine_apparel_background(
    original_image: Image.Image,
    current_rgba: Image.Image,
    position: str | None,
) -> Image.Image:
    """Refina el recorte RGBA de prendas de vestir con `u2net_cloth_seg` (`cc='attire'`) para quitar colgadores.

    Mantiene intacto el resultado de `isnet-general-use` para calzado/bolsos, si `rembg` no
    esta disponible, o si la mascara resultante recorta en exceso (< 45%) o no cambia nada (> 99.5%).
    """
    if position not in APPAREL_POSITIONS or not is_rembg_available():
        return current_rgba
    if os.environ.get("REMBG_REFINE_ENABLED", "1") != "1":
        return current_rgba

    session = None
    try:
        from rembg import remove

        rgba = current_rgba.convert("RGBA")
        white_bg = Image.new("RGB", rgba.size, (255, 255, 255))
        white_bg.paste(rgba, mask=rgba.getchannel("A"))

        session = get_cloth_segmentation_session("u2net_cloth_seg")
        if session is not None:
            result = remove(white_bg, session=session, cc="attire")
        else:
            result = remove(white_bg, cc="attire")

        if isinstance(result, bytes):
            result = Image.open(io.BytesIO(result))

        cloth_rgba = result.convert("RGBA")
        if cloth_rgba.size != rgba.size:
            cloth_rgba = cloth_rgba.resize(rgba.size, Image.Resampling.BILINEAR)

        alpha_current = rgba.getchannel("A")
        alpha_cloth = cloth_rgba.getchannel("A")
        refined_alpha = ImageChops.darker(alpha_current, alpha_cloth)

        orig_area = sum(alpha_current.histogram()[17:])
        if orig_area == 0:
            return current_rgba
        refined_area = sum(refined_alpha.histogram()[17:])
        ratio = refined_area / orig_area
        if ratio < 0.45 or ratio > 0.995:
            return current_rgba

        refined = rgba.copy()
        refined.putalpha(refined_alpha)
        if max(refined.width, refined.height) >= 128:
            return trim_transparent_padding(refined)
        return refined
    except Exception as exc:  # noqa: BLE001
        logger.warning("Error al refinar recorte con u2net_cloth_seg: %s. Manteniendo original.", exc)
        return current_rgba
    finally:
        # Evita retener dos sesiones ONNX pesadas (~1 GB c/u) simultaneamente en 4 GiB RAM.
        with _lock:
            _rembg_sessions.pop("u2net_cloth_seg", None)
        session = None
        gc.collect()
