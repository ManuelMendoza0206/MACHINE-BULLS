"""Pruebas de Cobertura de Seed del Catálogo Cápsula (domain-and-database spec §2.3 + §Requirement)."""

from __future__ import annotations

import sys
from pathlib import Path

import pytest
from sqlalchemy import create_engine
from sqlalchemy.orm import Session

# Permitir importar scripts directamente
_SCRIPTS_DIR = Path(__file__).resolve().parent.parent / "scripts"
if str(_SCRIPTS_DIR) not in sys.path:
    sys.path.insert(0, str(_SCRIPTS_DIR))

from seed_capsule_catalog import (
    AESTHETICS,
    POSITIONS,
    SeedCoverageError,
    build_seed_rows,
    run,
    verify_coverage,
)

from domain.models import Base, Garment


def test_positions_and_aesthetics_expected() -> None:
    """Verifica que las constantes cumplan exactamente la especificacion de dominio."""
    assert set(POSITIONS) == {"top", "bottom", "footwear", "outerwear"}
    assert set(AESTHETICS) == {"Old Money", "Streetwear", "Soft Boy", "Starboy", "Gorpcore"}


def test_build_seed_rows_generates_50_items() -> None:
    """Verifica que el generador produzca exactamente 50 prendas."""
    rows = build_seed_rows(seed=42)
    assert len(rows) == 50


def test_verify_coverage_passes_on_full_catalog() -> None:
    """Verifica que el catalogo generado cumpla toda la cobertura posicional y estetica."""
    rows = build_seed_rows(seed=42)
    # No debe lanzar SeedCoverageError
    verify_coverage(rows)


def test_verify_coverage_aborts_on_missing_position() -> None:
    """Verifica que falte una posicion aborte el seed con SeedCoverageError."""
    rows = [r for r in build_seed_rows() if r["_position"] != "footwear"]
    with pytest.raises(SeedCoverageError) as exc_info:
        verify_coverage(rows)
    assert "footwear" in str(exc_info.value)


def test_verify_coverage_aborts_on_missing_aesthetic() -> None:
    """Verifica que falte una estetica aborte el seed con SeedCoverageError."""
    rows = [r for r in build_seed_rows() if r["_aesthetic"] != "Gorpcore"]
    with pytest.raises(SeedCoverageError) as exc_info:
        verify_coverage(rows)
    assert "Gorpcore" in str(exc_info.value)


def test_seed_execution_persists_in_database() -> None:
    """Verifica ejecucion del seed en base de datos con session aislada."""
    engine = create_engine("sqlite:///:memory:", future=True)
    Base.metadata.create_all(bind=engine)

    with Session(engine) as session:
        inserted = run(session=session)
        assert inserted == 50

        total_garments = session.query(Garment).count()
        assert total_garments == 50

        # Todas las prendas capsula deben tener owner_id = None
        capsule_garments = session.query(Garment).filter(Garment.owner_id.is_(None)).all()
        assert len(capsule_garments) == 50

        # Verificar presencia de las 4 posiciones en la BD
        positions_in_db = {g.position for g in capsule_garments}
        assert positions_in_db == {"top", "bottom", "footwear", "outerwear"}


def test_seed_rows_are_compatible_with_recommender_and_schema() -> None:
    """Verifica que las prendas seedeadas tengan HSV, embedding 128-D y funcionen en recommend_outfits."""
    from services.recommender.engine import recommend_outfits

    rows = build_seed_rows(seed=42)
    assert len(rows[0]["embedding"]) == 128
    for row in rows:
        color = row["dominant_colors"][0]
        assert 0.0 <= color["h"] <= 360.0
        assert 0.0 <= color["s"] <= 100.0
        assert 0.0 <= color["v"] <= 100.0
        assert 0.0 < color["mass"] <= 1.0

    garments_for_engine = [
        {
            "id": row["id"],
            "position": row["position"],
            "colors": row["dominant_colors"],
            "embedding": row["embedding"],
            "aesthetic": row["top_aesthetics"][0]["aesthetic"],
        }
        for row in rows
    ]
    outfits = recommend_outfits(garments_for_engine, target_aesthetic="old_money", limit=3)
    assert len(outfits) >= 1
    assert all(0.0 <= o["chromatic_score"] <= 1.0 for o in outfits)
    assert all("old" in o["aesthetic"].lower() for o in outfits)


def test_seed_refresh_upgrades_legacy_512d_rows_preserving_ids() -> None:
    """refresh_stale=True actualiza embeddings 512-D y colores legacy sin cambiar UUIDs."""
    rows = build_seed_rows(seed=42)
    target = rows[0]

    engine = create_engine("sqlite:///:memory:", future=True)
    Base.metadata.create_all(bind=engine)
    with Session(engine) as session:
        legacy = Garment(
            id="legacy-fixed-id",
            owner_id=None,
            category=target["category"],
            position=target["position"],
            image_path=target["image_path"],
            processed_image_path=target["processed_image_path"],
            dominant_colors=[{"hex": "#111111"}],
            top_aesthetics=[{"aesthetic": "Old Money", "confidence": 0.9}],
            embedding=[0.01] * 512,
        )
        session.add(legacy)
        session.commit()

        inserted = run(session=session, refresh_stale=True)
        assert inserted == 49

        refreshed = session.get(Garment, "legacy-fixed-id")
        assert refreshed is not None
        assert len(refreshed.embedding) == 128
        assert "h" in refreshed.dominant_colors[0]
        assert "mass" in refreshed.dominant_colors[0]


def test_seed_refresh_skips_asset_upload_when_catalog_already_current(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Cuando las 50 prendas ya estan al dia, --refresh no re-verifica assets en Azure."""
    import seed_capsule_catalog

    calls: list[int] = []

    def fake_upload(changed_rows: list[dict]) -> int:
        calls.append(len(changed_rows))
        return 0

    monkeypatch.setattr(seed_capsule_catalog, "_upload_capsule_assets", fake_upload)

    engine = create_engine("sqlite:///:memory:", future=True)
    Base.metadata.create_all(bind=engine)
    with Session(engine) as session:
        assert run(session=session, upload_assets=True) == 50
        assert calls == [50]

        calls.clear()
        assert run(session=session, refresh_stale=True, upload_assets=True) == 0
        assert calls == []
