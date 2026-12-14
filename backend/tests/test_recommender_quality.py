"""Pruebas de calidad del recomendador: contraste en neutros, diversidad Top-K y seleccion multimodal."""

from __future__ import annotations

import math
import time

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


def _realistic_15_wardrobe() -> list[dict]:
    return [
        {"id": "top-white-shirt", "position": "top", "subcategory": "shirt", "aesthetic": "formal", "pattern": "solid", "colors": [_color(0, 0, 96, "#F5F5F5")], "embedding": _unit_vec(10)},
        {"id": "top-navy-tee", "position": "top", "subcategory": "t-shirt", "aesthetic": "casual", "pattern": "solid", "colors": [_color(220, 65, 35, "#1F3459")], "embedding": _unit_vec(35)},
        {"id": "top-olive-tech", "position": "top", "subcategory": "t-shirt", "aesthetic": "gorpcore", "pattern": "solid", "colors": [_color(95, 35, 42, "#556B45")], "embedding": _unit_vec(70)},
        {"id": "top-red-stripe", "position": "top", "subcategory": "sweater", "aesthetic": "streetwear", "pattern": "striped", "colors": [_color(2, 75, 72, "#B82F2C")], "embedding": _unit_vec(105)},
        {"id": "bot-black-pants", "position": "bottom", "subcategory": "pants", "aesthetic": "formal", "pattern": "solid", "colors": [_color(0, 0, 10, "#1A1A1A")], "embedding": _unit_vec(12)},
        {"id": "bot-blue-jeans", "position": "bottom", "subcategory": "jeans", "aesthetic": "casual", "pattern": "solid", "colors": [_color(212, 55, 58, "#436B94")], "embedding": _unit_vec(38)},
        {"id": "bot-cargo-jogger", "position": "bottom", "subcategory": "joggers", "aesthetic": "gorpcore", "pattern": "solid", "colors": [_color(35, 25, 48, "#7A6B5C")], "embedding": _unit_vec(72)},
        {"id": "bot-plaid-trouser", "position": "bottom", "subcategory": "pants", "aesthetic": "starboy", "pattern": "plaid", "colors": [_color(260, 20, 28, "#3E3947")], "embedding": _unit_vec(110)},
        {"id": "out-camel-coat", "position": "outerwear", "subcategory": "coat", "aesthetic": "old money", "pattern": "solid", "colors": [_color(32, 48, 70, "#B38A5C")], "embedding": _unit_vec(15)},
        {"id": "out-black-shell", "position": "outerwear", "subcategory": "jacket", "aesthetic": "gorpcore", "pattern": "solid", "colors": [_color(0, 0, 14, "#242424")], "embedding": _unit_vec(68)},
        {"id": "shoe-white-sneaker", "position": "footwear", "subcategory": "sneakers", "aesthetic": "casual", "pattern": "solid", "colors": [_color(0, 0, 97, "#F7F7F7")], "embedding": _unit_vec(36)},
        {"id": "shoe-brown-loafer", "position": "footwear", "subcategory": "loafers", "aesthetic": "old money", "pattern": "solid", "colors": [_color(24, 52, 34, "#573B2A")], "embedding": _unit_vec(14)},
        {"id": "shoe-trail-boot", "position": "footwear", "subcategory": "boots", "aesthetic": "gorpcore", "pattern": "solid", "colors": [_color(30, 30, 30, "#4D4136")], "embedding": _unit_vec(73)},
        {"id": "bag-black-tote", "position": "bag", "subcategory": "tote", "aesthetic": "formal", "pattern": "solid", "colors": [_color(0, 0, 12, "#1F1F1F")], "embedding": _unit_vec(13)},
        {"id": "bag-olive-sling", "position": "bag", "subcategory": "sling", "aesthetic": "gorpcore", "pattern": "solid", "colors": [_color(92, 32, 38, "#4F6142")], "embedding": _unit_vec(71)},
    ]


def test_no_score_saturation_at_one_under_context_filters() -> None:
    """P0-1: Bonificaciones de ocasion/clima no deben empatar los outfits en 1.0."""
    wardrobe = _realistic_15_wardrobe()
    for occ in ("sport", "work", "party"):
        outfits = recommend_outfits(wardrobe, occasion=occ, weather="cold", limit=6)
        assert len(outfits) >= 2
        scores = [o["_score"] for o in outfits]
        assert all(s < 1.0 for s in scores)
        assert len(set(scores)) >= 2


def test_sport_occasion_excludes_formal_pants_and_tote() -> None:
    """P0-2: En deporte no deben colarse pantalones formales, tote formal ni mocasines."""
    wardrobe = _realistic_15_wardrobe()
    outfits = recommend_outfits(wardrobe, occasion="sport", limit=6)
    assert len(outfits) >= 1
    forbidden_ids = {"bot-black-pants", "bag-black-tote", "shoe-brown-loafer", "out-camel-coat", "top-white-shirt"}
    for o in outfits:
        ids = {g["id"] for g in o["garments"]}
        assert ids.isdisjoint(forbidden_ids)


def test_dislikes_single_garment_and_outfit_core_without_accessory_bypass() -> None:
    """P1-3: Rechazo individual excluye la prenda; rechazo de outfit bloquea su nucleo aunque falte el bolso."""
    wardrobe = _realistic_15_wardrobe()
    # 1. Dislike individual (len == 1)
    res_single = recommend_outfits(wardrobe, disliked_combinations=[{"top-olive-tech"}], limit=6)
    assert all("top-olive-tech" not in {g["id"] for g in o["garments"]} for o in res_single)

    # 2. Dislike de outfit completo no debe reaparecer quitando el bolso
    base = recommend_outfits(wardrobe, limit=6)
    first_ids = {g["id"] for g in base[0]["garments"]}
    first_core = {
        g["id"]
        for g in base[0]["garments"]
        if g["position"] not in ("bag", "footwear")
    }
    res_outfit = recommend_outfits(wardrobe, disliked_combinations=[first_ids], limit=6)
    assert len(res_outfit) >= 1
    for o in res_outfit:
        core = {g["id"] for g in o["garments"] if g["position"] not in ("bag", "footwear")}
        assert core != first_core
    # Las prendas individuales del outfit rechazado siguen disponibles en otras combinaciones
    all_returned_ids = {g["id"] for o in res_outfit for g in o["garments"]}
    assert len(first_core & all_returned_ids) >= 1


def test_visual_mmr_suppresses_near_identical_garment_duplicates() -> None:
    """P1-4: Seis remeras negras casi identicas no deben generar seis alternativas 'distintas'."""
    near_dups = [
        {
            "id": f"dup-top-{i}",
            "position": "top",
            "subcategory": "t-shirt",
            "aesthetic": "casual",
            "colors": [_color(0, 0, 12 + i, "#202020")],
            "embedding": _unit_vec(20 + i * 0.2),
        }
        for i in range(6)
    ] + [
        {
            "id": f"dup-bot-{i}",
            "position": "bottom",
            "subcategory": "jeans",
            "aesthetic": "casual",
            "colors": [_color(215, 50, 45, "#3A5473")],
            "embedding": _unit_vec(21 + i * 0.2),
        }
        for i in range(2)
    ]
    outfits = recommend_outfits(near_dups, limit=6)
    assert 1 <= len(outfits) <= 2


def test_dislike_preserves_visually_similar_alternative() -> None:
    """Rechazar un outfit no debe impedir recomendar otra prenda distinta visualmente parecida."""
    color_c = [_color(0.0, 0.0, 10.0, "#111111")]
    garments = [
        {"id": "top-1", "position": "top", "colors": color_c, "embedding": [0.1, 0.2], "aesthetic": "casual"},
        {"id": "top-2", "position": "top", "colors": color_c, "embedding": [0.2, 0.3], "aesthetic": "casual"},
        {"id": "bot-1", "position": "bottom", "colors": color_c, "embedding": [0.3, 0.4], "aesthetic": "casual"},
    ]
    res = recommend_outfits(garments, disliked_combinations=[{"top-1", "bot-1"}], limit=6)
    combo_ids = [{g["id"] for g in o["garments"]} for o in res]
    assert {"top-1", "bot-1"} not in combo_ids
    assert {"top-2", "bot-1"} in combo_ids


def test_large_wardrobe_latency_under_slo() -> None:
    """Un guardarropa grande (32 prendas) debe responder por debajo del SLO de 500 ms."""
    aes_list = ["casual", "formal", "gorpcore", "streetwear", "old money"]
    wardrobe = []
    idx = 0
    for pos in ("top", "bottom", "outerwear", "footwear"):
        for i in range(8):
            wardrobe.append(
                {
                    "id": f"{pos}-{i}",
                    "position": pos,
                    "aesthetic": aes_list[idx % len(aes_list)],
                    "pattern": "solid",
                    "colors": [_color((idx * 37) % 360, 20 + (idx * 17) % 70, 20 + (idx * 23) % 75)],
                    "embedding": _unit_vec((idx * 29) % 180),
                }
            )
            idx += 1

    t0 = time.perf_counter()
    res = recommend_outfits(wardrobe, limit=6)
    elapsed_ms = (time.perf_counter() - t0) * 1000
    assert len(res) == 6
    assert elapsed_ms < 500.0
