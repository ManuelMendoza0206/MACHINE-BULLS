"""Pruebas de calidad del recomendador: contraste en neutros, diversidad Top-K y seleccion multimodal."""

from __future__ import annotations

import math

from services.recommender.chromatic_scorer import score_pair
from services.recommender.engine import _mejores_accesorios, recommend_outfits


def _unit_vec(angle_deg: float, dim: int = 128) -> list[float]:
    vec = [0.0] * dim
    rad = math.radians(angle_deg)
    vec[0] = round(math.cos(rad), 6)
    vec[1] = round(math.sin(rad), 6)
    return vec


def _color(h: float, s: float, v: float, hex_code: str = "#808080") -> dict:
    return {"h": h, "s": s, "v": v, "hex": hex_code, "mass": 1.0}


def test_neutral_contrast_differentiation() -> None:
    """Blanco + negro (alto contraste) debe puntuar mas alto que gris plano + gris plano."""
    white = _color(0.0, 0.0, 98.0, "#FAFAFA")
    black = _color(0.0, 0.0, 5.0, "#0D0D0D")
    gray_a = _color(0.0, 5.0, 52.0, "#858585")
    gray_b = _color(0.0, 5.0, 50.0, "#808080")

    high_contrast = score_pair([white], [black])
    flat_gray = score_pair([gray_a], [gray_b])

    assert 0.7 < flat_gray < high_contrast <= 0.9
    assert high_contrast - flat_gray >= 0.10


def test_top_k_diversity_on_realistic_wardrobe() -> None:
    """Escenario 4 tops, 4 bottoms, 2 outerwear, 3 footwear, 2 bags -> Top-6 diverso."""
    wardrobe = [
        # 4 tops
        {"id": "top-1", "position": "top", "aesthetic": "minimalist", "colors": [_color(0, 0, 95)], "embedding": _unit_vec(10)},
        {"id": "top-2", "position": "top", "aesthetic": "casual", "colors": [_color(210, 60, 75)], "embedding": _unit_vec(25)},
        {"id": "top-3", "position": "top", "aesthetic": "old money", "colors": [_color(35, 35, 85)], "embedding": _unit_vec(45)},
        {"id": "top-4", "position": "top", "aesthetic": "streetwear", "colors": [_color(0, 70, 65)], "embedding": _unit_vec(70)},
        # 4 bottoms
        {"id": "bot-1", "position": "bottom", "aesthetic": "minimalist", "colors": [_color(0, 0, 10)], "embedding": _unit_vec(12)},
        {"id": "bot-2", "position": "bottom", "aesthetic": "casual", "colors": [_color(215, 55, 50)], "embedding": _unit_vec(28)},
        {"id": "bot-3", "position": "bottom", "aesthetic": "old money", "colors": [_color(30, 25, 45)], "embedding": _unit_vec(48)},
        {"id": "bot-4", "position": "bottom", "aesthetic": "streetwear", "colors": [_color(0, 0, 35)], "embedding": _unit_vec(72)},
        # 2 outerwear
        {"id": "out-1", "position": "outerwear", "aesthetic": "minimalist", "colors": [_color(0, 0, 20)], "embedding": _unit_vec(14)},
        {"id": "out-2", "position": "outerwear", "aesthetic": "casual", "colors": [_color(120, 35, 40)], "embedding": _unit_vec(65)},
        # 3 footwear
        {"id": "shoe-1", "position": "footwear", "aesthetic": "minimalist", "colors": [_color(0, 0, 96)], "embedding": _unit_vec(11)},
        {"id": "shoe-2", "position": "footwear", "aesthetic": "old money", "colors": [_color(25, 45, 35)], "embedding": _unit_vec(46)},
        {"id": "shoe-3", "position": "footwear", "aesthetic": "streetwear", "colors": [_color(0, 0, 12)], "embedding": _unit_vec(74)},
        # 2 bags
        {"id": "bag-1", "position": "bag", "aesthetic": "minimalist", "colors": [_color(0, 0, 15)], "embedding": _unit_vec(13)},
        {"id": "bag-2", "position": "bag", "aesthetic": "old money", "colors": [_color(32, 40, 50)], "embedding": _unit_vec(47)},
    ]

    outfits = recommend_outfits(wardrobe, limit=6)
    assert len(outfits) == 6

    for o in outfits:
        assert 0.0 <= o["chromatic_score"] <= 1.0
        assert 0.0 <= o["embedding_score"] <= 1.0
        assert 0.0 <= o["_score"] <= 1.0

    # El outfit #1 conserva el mayor score individual
    assert outfits[0]["_score"] >= max(o["_score"] for o in outfits)

    # Diversidad real: >= 8 prendas unicas en Top-6 y Jaccard promedio < 0.55
    outfit_sets = [{g["id"] for g in o["garments"]} for o in outfits]
    unique_ids = set().union(*outfit_sets)
    assert len(unique_ids) >= 8

    pair_jaccards = []
    for i in range(len(outfit_sets)):
        for j in range(i + 1, len(outfit_sets)):
            inter = len(outfit_sets[i] & outfit_sets[j])
            union = len(outfit_sets[i] | outfit_sets[j])
            pair_jaccards.append(inter / union)
    avg_jaccard = sum(pair_jaccards) / len(pair_jaccards)
    assert avg_jaccard < 0.55


def test_accessory_selection_considers_embedding_compatibility() -> None:
    """Con color identico, _mejores_accesorios elige el complemento con mejor embedding."""
    nucleo = [
        {"id": "top-a", "position": "top", "colors": [_color(0, 0, 95)], "embedding": _unit_vec(0)},
        {"id": "bot-a", "position": "bottom", "colors": [_color(0, 0, 10)], "embedding": _unit_vec(0)},
    ]
    shoe_aligned = {
        "id": "shoe-aligned",
        "position": "footwear",
        "colors": [_color(0, 0, 50)],
        "embedding": _unit_vec(2),
    }
    shoe_far = {
        "id": "shoe-far",
        "position": "footwear",
        "colors": [_color(0, 0, 50)],
        "embedding": _unit_vec(170),
    }

    chosen = _mejores_accesorios(nucleo, [shoe_far, shoe_aligned], max_items=1)
    assert len(chosen) == 1
    assert chosen[0] is not None
    assert chosen[0]["id"] == "shoe-aligned"
