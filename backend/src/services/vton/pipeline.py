"""Pipeline de jobs VTON (B4).

El flujo del MVP:

1. `create_job` persiste el job en `processing` y devuelve el id (el frontend
   arranca a hacer polling inmediatamente; contrato: status de creacion es
   siempre 'processing').
2. El endpoint lanza `run_job` en un thread de FastAPI `BackgroundTasks` (no
   asyncio: el proveedor Replicate es sincrono y PIL tambien).
3. `run_job` itera las capas del outfit de abajo hacia arriba, encadenando la
   salida de cada try-on como entrada de la siguiente (asi el resultado final
   trae todas las prendas). Guarda cada resultado en storage y actualiza el
   job. Cada capa ademas pide su `mask_type` CatVTON (inner/lower/overall/
   upper) para que el masker proteja las capas ya compuestas.

IDM-VTON/CatVTON no soportan footwear ni bag: esas capas se skipean con log. Si el
outfit quedara sin capas soportables, el job falla con mensaje claro.
"""

from __future__ import annotations

import io
import logging
import traceback

import numpy as np
from PIL import Image

from db.session import SessionLocal
from domain.enums import STAGE_TO_STATUS, VtonJobStatus, VtonStage
from domain.models import Garment, Outfit, OutfitGarment, VtonJob
from services import storage
from services.vton.circuit_breaker import (
    CircuitBreakerOpenError,
    get_circuit_breaker,
    retry_with_backoff,
)
from services.vton.provider import (
    VtonInferenceProvider,
    build_provider,
    get_provider_fallback_chain,
)

logger = logging.getLogger(__name__)

# Posiciones que IDM-VTON puede aplicar (equivalente a VTON_CATEGORY keys).
_SOPORTADAS = {"top", "bottom", "dress", "outerwear"}


def run_job(
    job_id: str,
    human_image_path: str,
    provider: VtonInferenceProvider | None = None,
    num_inference_steps: int | None = None,
    guidance_scale: float | None = None,
    seed: int | None = None,
    layer_mode: str | None = None,
) -> None:
    """Ejecuta el try-on encadenado de todas las capas del job con failover automatico. Corre en background."""
    primary = provider or build_provider()
    providers = get_provider_fallback_chain(primary)
    session = SessionLocal()
    try:
        job = session.get(VtonJob, job_id)
        if job is None:
            logger.error("VTON job %s no existe", job_id)
            return

        last_error = None
        for prov in providers:
            try:
                cb = get_circuit_breaker(prov.name)
                if cb.is_open():
                    raise CircuitBreakerOpenError(
                        f"Circuit breaker abierto para {prov.name}: proveedor temporalmente no disponible"
                    )
                _set_stage(session, job, VtonStage.VALIDATING)
                resultado_path = _procesar(
                    session,
                    job,
                    human_image_path,
                    prov,
                    num_inference_steps=num_inference_steps,
                    guidance_scale=guidance_scale,
                    seed=seed,
                    layer_mode=layer_mode,
                )
                job.result_path = resultado_path
                job.error_message = None
                _set_stage(session, job, VtonStage.COMPLETED)
                session.commit()
                return
            except Exception as exc:  # noqa: BLE001
                last_error = exc
                logger.warning(
                    "Fallo en ejecucion de proveedor VTON '%s' para job %s: %s. Evaluando failover...",
                    prov.name,
                    job_id,
                    exc,
                )
                continue

        logger.error(
            "Todos los proveedores VTON fallaron para job %s: %s\n%s",
            job_id,
            last_error,
            traceback.format_exc(),
        )
        job.status = VtonJobStatus.FAILED.value
        job.stage = VtonStage.FAILED.value
        job.error_message = str(last_error)[:1000] if last_error else "Fallo en proveedores VTON"
        session.commit()
    finally:
        session.close()


def _procesar(
    session,
    job: VtonJob,
    human_image_path: str,
    provider: VtonInferenceProvider,
    num_inference_steps: int | None = None,
    guidance_scale: float | None = None,
    seed: int | None = None,
    layer_mode: str | None = None,
) -> str:
    """Corre las capas encadenadas y devuelve el path relativo del resultado."""
    capas = _capas_del_job(session, job)
    if not capas:
        raise ValueError(
            "el outfit no tiene prendas que el VTON pueda aplicar "
            "(solo soporta top/bottom/dress/outerwear; footwear y bag se omiten)"
        )

    humano = storage.read_bytes(human_image_path)
    resultado = humano
    # 4.1.8: una sola capa = GENERATING; varias = LAYERING (composicion iterativa).
    _set_stage(session, job, VtonStage.LAYERING if len(capas) > 1 else VtonStage.GENERATING)
    for i, (garment, posicion) in enumerate(capas):
        categoria = _categoria_vton(posicion)
        mask_type = _mask_type_para(posicion, capas[i + 1 :])
        prenda_bytes = storage.read_bytes(garment.processed_image_path)
        variante_prenda = "processed"
        if provider.name == "http":
            try:
                original_prenda = storage.read_bytes(garment.image_path)
                if _fondo_blanco_uniforme(original_prenda):
                    prenda_bytes = original_prenda
                    variante_prenda = "original-white-background"
            except FileNotFoundError:
                pass
        descripcion = _descripcion(garment)
        logger.info(
            "VTON job %s: capa %d/%d (%s -> %s, mask=%s, garment=%s) con %s",
            job.id, i + 1, len(capas), posicion, categoria, mask_type, variante_prenda, provider.name,
        )
        cb = get_circuit_breaker(provider.name)
        cb.check_call()
        base_human = humano if layer_mode == "from_original" and i > 0 else resultado
        try:
            resultado = retry_with_backoff(
                lambda r=base_human, p=prenda_bytes, d=descripcion, c=categoria, m=mask_type: provider.try_on(
                    human_image=r,
                    garment_image=p,
                    garment_description=d,
                    category=c,
                    mask_type=m,
                    num_inference_steps=num_inference_steps,
                    guidance_scale=guidance_scale,
                    seed=seed,
                ),
                max_retries=3,
                base_delay=0.1,
                factor=2.0,
            )
            cb.record_success()
        except Exception as exc:
            cb.record_failure(exc)
            raise

    # Guardado del compuesto (subida a la version publicada de la imagen).
    _set_stage(session, job, VtonStage.UPLOADING)
    relativo, _url = storage.save_image(resultado, "vton")
    return relativo


def _fondo_blanco_uniforme(image_bytes: bytes) -> bool:
    """True si los bordes son blancos y uniformes como las referencias oficiales.

    Para esas fotos CatVTON recibe el RGB original y conserva texturas, letras y
    costuras que rembg puede suavizar. En fondos de color o complejos se usa la
    versión segmentada del armario.
    """
    try:
        with Image.open(io.BytesIO(image_bytes)) as source:
            image = source.convert("RGB")
            image.thumbnail((96, 96))
            pixels = np.asarray(image, dtype=np.uint8)
    except (OSError, ValueError):
        return False

    border = max(2, min(pixels.shape[0], pixels.shape[1]) // 20)
    edge_pixels = np.concatenate(
        (
            pixels[:border].reshape(-1, 3),
            pixels[-border:].reshape(-1, 3),
            pixels[:, :border].reshape(-1, 3),
            pixels[:, -border:].reshape(-1, 3),
        ),
        axis=0,
    ).astype(np.float32)
    median = np.median(edge_pixels, axis=0)
    return bool(
        median.mean() >= 220
        and float(median.max() - median.min()) <= 32
        and float(np.abs(edge_pixels - median).mean()) <= 16
    )


def _capas_del_job(session, job: VtonJob) -> list[tuple[Garment, str]]:
    """Prendas del outfit ordenadas de abajo hacia arriba, solo soportables."""
    if not job.outfit_id:
        return []
    filas = (
        session.query(OutfitGarment, Garment)
        .join(Garment, Garment.id == OutfitGarment.garment_id)
        .filter(OutfitGarment.outfit_id == job.outfit_id)
        .all()
    )
    orden = {"bottom": 0, "top": 1, "outerwear": 2, "dress": 1}
    filas = [f for f in filas if f[0].position in _SOPORTADAS]
    filas.sort(key=lambda f: orden.get(f[0].position, 9))
    return [(g, og.position) for og, g in filas]


def _set_stage(session, job: VtonJob, stage: VtonStage) -> None:
    """Persiste el estado fino y deriva el status publico del contrato."""
    job.stage = stage.value
    job.status = STAGE_TO_STATUS[stage.value]
    session.commit()


def _categoria_vton(posicion: str) -> str:
    from domain.enums import VTON_CATEGORY

    return VTON_CATEGORY.get(posicion, "upper")


# Tipos de agnostic-mask que AutoMasker de CatVTON entiende (model/cloth_masker.py):
#   inner  -> vestir region superior PROTEGIENDO la ropa que ya queda por encima
#   lower / overall / upper -> casos de capa clasica
# `outer` existe en CatVTON pero su mascara protege `Upper-clothes`, por lo que
# al aplicarla sobre un compuesto con remera deja casi toda la zona sin inpainting
# (o dispara el safety checker). Para la capa exterior usamos `upper`: reemplaza
# la zona superior y la chaqueta queda visible encima del top anterior.
_ACTUALIZA_TORSO = ("top", "outerwear")


def _mask_type_para(posicion: str, capas_despues: list[tuple[Garment, str]]) -> str:
    """Mascara CatVTON para esta capa dado lo que viene despues en la cadena.

    El compuesto iterativo exige distinguir la prenda interior de la exterior:
    una remera bajo una chaqueta usa `inner` para proteger la futura capa
    exterior (aunque todavia no exista en el compuesto, es inofensivo). La
    chaqueta final usa `upper`: es la mascara clasica que si reemplaza la zona
    superior y deja la prenda exterior visible en el resultado.
    """
    if posicion == "dress":
        return "overall"
    if posicion == "bottom":
        return "lower"
    if posicion == "outerwear":
        return "upper"
    # top: hay capas de torso despues? -> interior; si es el ultimo torso -> upper
    hay_torso_despues = any(pos in _ACTUALIZA_TORSO for _, pos in capas_despues)
    return "inner" if hay_torso_despues else "upper"


def _descripcion(garment: Garment) -> str:
    """Descripcion de prenda para el modelo: color dominante + categoria."""
    color = "clothing"
    if garment.dominant_colors:
        color = _color_name(garment.dominant_colors[0])
    return f"a {color} {garment.category}"


def _color_name(color: dict) -> str:
    """Nombre grueso del color desde HSV, para el prompt del modelo."""
    h, s, v = color.get("h", 0), color.get("s", 0), color.get("v", 100)
    if s < 20:
        return "black" if v < 30 else ("white" if v > 80 else "gray")
    if h < 15 or h >= 345:
        return "red"
    if h < 45:
        return "orange"
    if h < 70:
        return "yellow"
    if h < 160:
        return "green"
    if h < 200:
        return "cyan"
    if h < 260:
        return "blue"
    if h < 300:
        return "purple"
    return "pink"


def estimated_seconds(n_layers: int) -> float:
    """Tiempo estimado para la respuesta de creacion del job."""
    from services.vton.provider import ESTIMATED_SECONDS_PER_LAYER

    return max(1.0, ESTIMATED_SECONDS_PER_LAYER * max(1, n_layers))


def outfit_layer_count(session, outfit_id: str) -> int:
    """Cuantas capas aplicables tiene el outfit (para estimated_time)."""
    filas = (
        session.query(OutfitGarment.position)
        .filter(OutfitGarment.outfit_id == outfit_id)
        .all()
    )
    return sum(1 for (p,) in filas if p in _SOPORTADAS)


def get_outfit(session, outfit_id: str) -> Outfit | None:
    return session.get(Outfit, outfit_id)
