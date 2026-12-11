"""Helpers compartidos para borrado seguro en cascada de outfits y referencias de prendas."""

from __future__ import annotations

from sqlalchemy.orm import Session

from domain.models import (
    GarmentOwnership,
    Outfit,
    OutfitFeedback,
    OutfitGarment,
    OutfitPlan,
    OutfitUsageLog,
    VtonJob,
)


def delete_outfit_with_dependents(session: Session, outfit: Outfit) -> None:
    """Elimina un Outfit desvinculando historial VTON y agenda y borrando dependientes."""
    outfit_id = outfit.id
    session.query(VtonJob).filter(VtonJob.outfit_id == outfit_id).update({VtonJob.outfit_id: None})
    session.query(OutfitPlan).filter(OutfitPlan.outfit_id == outfit_id).update({OutfitPlan.outfit_id: None})
    session.query(OutfitFeedback).filter(OutfitFeedback.outfit_id == outfit_id).delete()
    session.query(OutfitUsageLog).filter(OutfitUsageLog.outfit_id == outfit_id).delete()
    session.delete(outfit)


def cleanup_owned_garment_references(session: Session, user_id: str, garment_id: str) -> None:
    """Limpia referencias en outfits, planes y ownership al eliminar una prenda propia."""
    affected_outfit_ids = {
        row.outfit_id
        for row in session.query(OutfitGarment).filter(OutfitGarment.garment_id == garment_id).all()
    }
    session.query(OutfitGarment).filter(OutfitGarment.garment_id == garment_id).delete()

    for outfit_id in affected_outfit_ids:
        remaining = (
            session.query(OutfitGarment).filter(OutfitGarment.outfit_id == outfit_id).count()
        )
        if remaining == 0:
            outfit = session.get(Outfit, outfit_id)
            if outfit is not None:
                delete_outfit_with_dependents(session, outfit)

    plans = session.query(OutfitPlan).filter(OutfitPlan.user_id == user_id).all()
    for plan in plans:
        ids = list(plan.garment_ids or [])
        if garment_id in ids:
            plan.garment_ids = [gid for gid in ids if gid != garment_id]

    session.query(GarmentOwnership).filter(GarmentOwnership.garment_id == garment_id).delete()
