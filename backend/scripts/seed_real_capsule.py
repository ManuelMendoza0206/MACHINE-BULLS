"""Seed del catálogo cápsula usando fotos reales en `backend/media/capsule/`.

Procesa cada imagen real con el pipeline de producción:
1. Remoción de fondo (`remove_background` con rembg).
2. Análisis visual (`analyze_garment` con FashionCLIP + colores dominantes + embedding 128-D).
3. Copia local en `settings.media_dir` y subida a Azure Blob Storage.
4. Reemplazo seguro en base de datos de las prendas cápsula (`owner_id=NULL`) no referenciadas.
"""

from __future__ import annotations

import io
import re
import sys
from pathlib import Path

from PIL import Image, ImageOps

_BACKEND_DIR = Path(__file__).resolve().parent.parent
_SRC_DIR = _BACKEND_DIR / "src"
if str(_SRC_DIR) not in sys.path:
    sys.path.insert(0, str(_SRC_DIR))

from config import settings
from db.session import SessionLocal
from domain.models import Garment, GarmentOwnership, OutfitGarment, new_uuid
from services import storage
from services.garment_analysis.analyzer import analyze_garment
from services.garment_analysis.background_remover import remove_background

IMAGE_EXTENSIONS = {".jpg", ".jpeg", ".png", ".webp"}


def _slugify(stem: str) -> str:
    """Convierte el nombre base de archivo en un slug seguro para rutas y URLs."""
    slug = re.sub(r"[^a-z0-9]+", "-", stem.lower()).strip("-")
    return slug or "item"


def _discover_source_images(capsule_dir: Path) -> list[Path]:
    """Lista las fotos reales fuente dentro de `capsule_dir`, ignorando outputs generados."""
    if not capsule_dir.is_dir():
        raise FileNotFoundError(f"No existe el directorio de cápsula: {capsule_dir}")

    sources: list[Path] = []
    for path in sorted(capsule_dir.iterdir()):
        if not path.is_file():
            continue
        if path.suffix.lower() not in IMAGE_EXTENSIONS:
            continue
        name = path.name
        if name.endswith("_proc.png") or name.startswith(("capsule-", "real-")):
            continue
        sources.append(path)
    return sources


def _content_type_for_ext(ext: str) -> str:
    lower = ext.lower()
    if lower == ".png":
        return "image/png"
    if lower == ".webp":
        return "image/webp"
    return "image/jpeg"


def _upload_pair_to_azure(
    container: object | None,
    orig_rel: str,
    orig_bytes: bytes,
    orig_ext: str,
    proc_rel: str,
    proc_bytes: bytes,
) -> int:
    """Guarda localmente ambos archivos y los sube a Azure Blob Storage si está configurado."""
    for rel_path, data in ((orig_rel, orig_bytes), (proc_rel, proc_bytes)):
        local_file = settings.media_dir / rel_path
        local_file.parent.mkdir(parents=True, exist_ok=True)
        local_file.write_bytes(data)

    if container is None:
        return 0

    from azure.storage.blob import ContentSettings

    uploaded = 0
    for rel_path, data, ctype in (
        (orig_rel, orig_bytes, _content_type_for_ext(orig_ext)),
        (proc_rel, proc_bytes, "image/png"),
    ):
        blob_client = container.get_blob_client(rel_path)
        blob_client.upload_blob(
            data,
            overwrite=True,
            content_settings=ContentSettings(content_type=ctype),
        )
        uploaded += 1
    return uploaded


def sync_real_capsule() -> int:
    """Procesa fotos reales de cápsula, sube assets y sincroniza `garments` (owner_id=NULL)."""
    capsule_dir = settings.media_dir / "capsule"
    sources = _discover_source_images(capsule_dir)
    if not sources:
        print(f"[ERR] No se encontraron imágenes fuente en {capsule_dir}", file=sys.stderr)
        return 1

    container = None
    if settings.azure_storage_connection_string:
        container = storage.ensure_azure_container()

    prepared: list[dict] = []
    used_slugs: set[str] = set()

    print(f"[INFO] Procesando {len(sources)} imágenes reales en {capsule_dir}...")
    for src_path in sources:
        base_slug = _slugify(src_path.stem)
        slug = base_slug
        suffix_num = 2
        while slug in used_slugs:
            slug = f"{base_slug}-{suffix_num}"
            suffix_num += 1
        used_slugs.add(slug)

        ext = src_path.suffix.lower()
        orig_rel = f"capsule/real-{slug}{ext}"
        proc_rel = f"capsule/real-{slug}_proc.png"

        orig_bytes = src_path.read_bytes()
        with Image.open(src_path) as raw_img:
            imagen = ImageOps.exif_transpose(raw_img).convert("RGB")

        imagen_procesada = remove_background(imagen)
        buf_proc = io.BytesIO()
        imagen_procesada.save(buf_proc, format="PNG")
        proc_bytes = buf_proc.getvalue()

        analisis = analyze_garment(imagen_procesada)
        _upload_pair_to_azure(
            container,
            orig_rel,
            orig_bytes,
            ext,
            proc_rel,
            proc_bytes,
        )

        prepared.append(
            {
                "slug": slug,
                "source": src_path.name,
                "image_path": orig_rel,
                "processed_image_path": proc_rel,
                "category": analisis["category"],
                "subcategory": analisis.get("subcategory"),
                "position": analisis["position"],
                "pattern": analisis.get("pattern"),
                "dominant_colors": analisis["dominant_colors"],
                "top_aesthetics": analisis["top_aesthetics"],
                "embedding": analisis["embedding"],
            }
        )

    new_image_paths = {item["image_path"] for item in prepared}

    with SessionLocal() as session:
        existing_capsule = (
            session.query(Garment).filter(Garment.owner_id.is_(None)).all()
        )
        existing_ids = [g.id for g in existing_capsule]

        referenced_ids: set[str] = set()
        if existing_ids:
            referenced_ids.update(
                row[0]
                for row in session.query(GarmentOwnership.garment_id)
                .filter(GarmentOwnership.garment_id.in_(existing_ids))
                .all()
            )
            referenced_ids.update(
                row[0]
                for row in session.query(OutfitGarment.garment_id)
                .filter(OutfitGarment.garment_id.in_(existing_ids))
                .all()
            )

        deleted = 0
        kept_referenced = 0
        existing_by_path: dict[str, Garment] = {}
        for g in existing_capsule:
            if g.image_path not in new_image_paths:
                if g.id in referenced_ids:
                    kept_referenced += 1
                    continue
                session.delete(g)
                deleted += 1
            else:
                existing_by_path[g.image_path] = g

        inserted = 0
        updated = 0
        for item in prepared:
            garment = existing_by_path.get(item["image_path"])
            if garment is None:
                garment = Garment(
                    id=new_uuid(),
                    owner_id=None,
                    category=item["category"],
                    subcategory=item["subcategory"],
                    position=item["position"],
                    pattern=item["pattern"],
                    image_path=item["image_path"],
                    processed_image_path=item["processed_image_path"],
                    dominant_colors=item["dominant_colors"],
                    top_aesthetics=item["top_aesthetics"],
                    embedding=item["embedding"],
                    is_candidate=False,
                    status="AVAILABLE",
                )
                session.add(garment)
                inserted += 1
            else:
                garment.category = item["category"]
                garment.subcategory = item["subcategory"]
                garment.position = item["position"]
                garment.pattern = item["pattern"]
                garment.processed_image_path = item["processed_image_path"]
                garment.dominant_colors = item["dominant_colors"]
                garment.top_aesthetics = item["top_aesthetics"]
                garment.embedding = item["embedding"]
                garment.is_candidate = False
                garment.status = "AVAILABLE"
                updated += 1

        session.commit()

    print(
        f"\n[OK] Catálogo cápsula sincronizado: {inserted} insertadas, {updated} actualizadas, "
        f"{deleted} eliminadas (referenciadas conservadas: {kept_referenced})."
    )
    print("\nResumen de prendas cargadas:")
    for item in prepared:
        dom_aes = (
            item["top_aesthetics"][0]["aesthetic"]
            if item["top_aesthetics"]
            else "Casual"
        )
        print(
            f"  - {item['slug']} | cat={item['category']} | sub={item['subcategory']} | "
            f"pos={item['position']} | estetica={dom_aes} | url={storage.url_for(item['processed_image_path'])}"
        )
    return 0


if __name__ == "__main__":
    raise SystemExit(sync_real_capsule())
