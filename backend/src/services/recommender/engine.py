"""Motor de recomendacion de outfits (B3, MVP).

Arma combinaciones top+bottom+footwear (+outerwear si hay) con las prendas
disponibles del usuario y las ordena por score combinado:

    score = 0.6 * cromatico + 0.4 * embedding

Los pesos estan en `WEIGHTS` y son la decision de diseño del MVP: la armonia
cromatica es lo unico medible de verdad hoy (el embedding es CLIP sin
fine-tuning, que captura tipo de prenda mas que estilo). Cuando entre el
Triplet Loss entrenado, sube el peso del embedding.

Sin train de Triplet Loss ni k-NN sobre catalogo ajeno: eso queda fuera del
MVP y esta registrado en el README.
"""

from __future__ import annotations

import math
from typing import Any

from domain.enums import GarmentPosition
from services.recommender.chromatic_scorer import (
    _cosine,
    _resolve_hsv,
    embedding_score,
    score_outfit,
)

WEIGHTS = {"chromatic": 0.6, "embedding": 0.4}

# Orden de capas de un outfit: de adentro hacia afuera.
LAYER_ORDER = (
    GarmentPosition.BOTTOM,
    GarmentPosition.TOP,
    GarmentPosition.DRESS,
    GarmentPosition.OUTERWEAR,
    GarmentPosition.FOOTWEAR,
    GarmentPosition.BAG,
)

# Cuantas prendas por posicion se consideran en la generacion.
MAX_PER_POSITION = 8


def _por_posicion(garments: list[dict[str, Any]]) -> dict[GarmentPosition, list[dict[str, Any]]]:
    """Agrupa prendas por posicion, descartando las que no tienen posicion valida."""
    agrupadas: dict[GarmentPosition, list[dict[str, Any]]] = {p: [] for p in GarmentPosition}
    for g in garments:
        pos_raw = g.get("position")
        if pos_raw is None:
            continue
        try:
            posicion = (
                pos_raw if isinstance(pos_raw, GarmentPosition) else GarmentPosition(str(pos_raw))
            )
        except ValueError:
            continue
        # Ya vienen ordenadas por created_at desc desde el repo; corto a MAX.
        if len(agrupadas[posicion]) < MAX_PER_POSITION:
            agrupadas[posicion].append(g)
    return agrupadas


def _mejores_accesorios(
    nucleo: list[dict[str, Any]],
    candidatos: list[dict[str, Any]],
    max_items: int,
) -> list[dict[str, Any] | None]:
    """Selecciona los mejores complementos por afinidad multimodal (cromatico + embedding)."""
    if not candidatos:
        return [None]
    if len(candidatos) <= max_items:
        return list(candidatos)

    def _accessory_score(item: dict[str, Any]) -> float:
        combo = [*nucleo, item]
        chroma = score_outfit(combo)
        emb = embedding_score([g["embedding"] for g in combo if g.get("embedding")])
        return WEIGHTS["chromatic"] * chroma + WEIGHTS["embedding"] * emb

    rankeados = sorted(candidatos, key=_accessory_score, reverse=True)
    return list(rankeados[:max_items])


def _acoplar_complementos(
    nucleos: list[list[dict[str, Any]]],
    shoes: list[dict[str, Any]],
    bags: list[dict[str, Any]],
    shoes_fijos: bool = False,
    bags_fijos: bool = False,
) -> list[list[dict[str, Any]]]:
    """Acopla calzado y bolso sobre nucleos de cuerpo evitando explosion combinatoria."""
    combos: list[list[dict[str, Any]]] = []
    for nucleo in nucleos:
        shoes_opt: list[dict[str, Any] | None] = (
            list(shoes) if shoes_fijos and shoes else _mejores_accesorios(nucleo, shoes, max_items=2)
        )
        for shoe in shoes_opt:
            base = [*nucleo, shoe] if shoe is not None else list(nucleo)
            if bags_fijos and bags:
                for bag in bags:
                    combos.append([*base, bag])
            elif bags:
                mejores_bags = _mejores_accesorios(base, bags, max_items=2)
                for bag in mejores_bags:
                    if bag is not None:
                        combos.append([*base, bag])
                if len(combos) < 250:
                    combos.append(base)
            else:
                combos.append(base)
    return combos


def _combinaciones(
    agrupadas: dict[GarmentPosition, list[dict[str, Any]]],
) -> list[list[dict[str, Any]]]:
    """Combina prendas con doble ancla: Top+Bottom o Dress (+Outerwear, Footwear y Bag).

    - Ancla A: bottom + top (+ outerwear opcional).
    - Ancla B: dress (+ outerwear opcional), sin mezclar top/bottom.
    - Calzado y bolso se acoplan sobre los nucleos manteniendo costo acotado.
    """
    tops = agrupadas[GarmentPosition.TOP]
    bottoms = agrupadas[GarmentPosition.BOTTOM]
    dresses = agrupadas[GarmentPosition.DRESS]
    outers: list[dict[str, Any] | None] = (
        [*agrupadas[GarmentPosition.OUTERWEAR], None]
        if agrupadas[GarmentPosition.OUTERWEAR]
        else [None]
    )
    shoes = agrupadas[GarmentPosition.FOOTWEAR]
    bags = agrupadas[GarmentPosition.BAG]

    nucleos: list[list[dict[str, Any]]] = []
    for bottom in bottoms:
        for top in tops:
            for outer in outers:
                capas = [c for c in (bottom, top, outer) if c is not None]
                nucleos.append(capas)

    for dress in dresses:
        for outer in outers:
            capas = [c for c in (dress, outer) if c is not None]
            nucleos.append(capas)

    return _acoplar_complementos(nucleos, shoes=shoes, bags=bags)


def _ordenar_capas(garment_dicts: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """Ordena las prendas del outfit segun LAYER_ORDER para el layering."""

    def clave(g: dict[str, Any]) -> int:
        try:
            return LAYER_ORDER.index(GarmentPosition(g["position"]))
        except ValueError:
            return len(LAYER_ORDER)

    return sorted(garment_dicts, key=clave)


# Caché en memoria para evitar recalcular distancias cromáticas y de embeddings
_COMBO_SCORES_CACHE: dict[tuple[str, ...], tuple[float, float]] = {}

_BUSY_PATTERNS = frozenset({"striped", "plaid", "floral", "graphic"})


def _normalize_aesthetic(value: str | None) -> str:
    """Normaliza estéticas (`Old Money`, `old_money`, `old money`) para comparaciones."""
    return str(value or "").strip().lower().replace("_", " ")


_OCCASION_RULES: dict[str, dict[str, Any]] = {
    "formal": {
        "match": {"formal", "minimalist", "old money", "elegant"},
        "clash": {"sporty", "gorpcore", "y2k", "streetwear"},
        "incompatible_positions": frozenset(),
        "incompatible_subcats": frozenset({"hoodie", "joggers", "shorts", "sweatpants", "tracksuit", "sling"}),
        "label": "trabajo / formal",
    },
    "work": {
        "match": {"formal", "minimalist", "old money", "elegant"},
        "clash": {"sporty", "gorpcore", "y2k", "streetwear"},
        "incompatible_positions": frozenset(),
        "incompatible_subcats": frozenset({"hoodie", "joggers", "shorts", "sweatpants", "tracksuit", "sling"}),
        "label": "trabajo / formal",
    },
    "sport": {
        "match": {"sporty", "gorpcore", "athleisure", "streetwear"},
        "clash": {"formal", "elegant", "old money"},
        "incompatible_positions": frozenset({"dress"}),
        "incompatible_subcats": frozenset(
            {"blazer", "coat", "suit", "heels", "dress shirt", "shirt", "loafers", "tote", "pants"}
        ),
        "label": "deporte",
    },
    "outdoor": {
        "match": {"sporty", "gorpcore", "athleisure", "streetwear"},
        "clash": {"formal", "elegant", "old money"},
        "incompatible_positions": frozenset({"dress"}),
        "incompatible_subcats": frozenset(
            {"blazer", "coat", "suit", "heels", "dress shirt", "shirt", "loafers", "tote", "pants"}
        ),
        "label": "deporte / aire libre",
    },
    "party": {
        "match": {"starboy", "y2k", "streetwear", "elegant"},
        "clash": {"sporty", "gorpcore"},
        "incompatible_positions": frozenset(),
        "incompatible_subcats": frozenset({"joggers", "tracksuit", "sweatpants"}),
        "label": "fiesta",
    },
    "night": {
        "match": {"starboy", "y2k", "streetwear", "elegant"},
        "clash": {"sporty", "gorpcore"},
        "incompatible_positions": frozenset(),
        "incompatible_subcats": frozenset({"joggers", "tracksuit", "sweatpants"}),
        "label": "fiesta / noche",
    },
    "university": {
        "match": {"casual", "vintage", "soft boy", "minimalist", "streetwear"},
        "clash": {"formal", "elegant"},
        "incompatible_positions": frozenset(),
        "incompatible_subcats": frozenset(),
        "label": "universidad",
    },
    "casual": {
        "match": {"casual", "vintage", "soft boy", "minimalist", "streetwear"},
        "clash": {"formal"},
        "incompatible_positions": frozenset(),
        "incompatible_subcats": frozenset(),
        "label": "uso casual",
    },
}

_ACCESSORY_POSITIONS = frozenset({GarmentPosition.BAG.value, GarmentPosition.FOOTWEAR.value})
_VISUAL_DUPLICATE_THRESHOLD = 0.985


def _count_occasion_clashes(capas: list[dict[str, Any]], rules: dict[str, Any]) -> int:
    """Cuenta cuantas prendas individuales chocan con las restricciones de la ocasion."""
    clashes = 0
    incompat_pos = rules["incompatible_positions"]
    incompat_sub = rules["incompatible_subcats"]
    clash_aes = rules["clash"]
    for g in capas:
        g_pos = str(g.get("position") or "").strip().lower()
        g_sub = str(g.get("subcategory") or "").strip().lower()
        g_aes = _normalize_aesthetic(g.get("aesthetic"))
        if g_pos in incompat_pos or g_sub in incompat_sub or (g_aes and g_aes in clash_aes):
            clashes += 1
    return clashes


def _is_disliked_combo(
    capa_ids: set[str],
    disliked_combinations: list[set[str]] | None,
    pos_by_id: dict[str, str],
) -> bool:
    """Distingue rechazo de prenda individual (len=1) vs rechazo de nucleo de outfit (len>=3)."""
    if not disliked_combinations:
        return False
    capa_core = {gid for gid in capa_ids if pos_by_id.get(gid) not in _ACCESSORY_POSITIONS}
    for d_set in disliked_combinations:
        if not d_set:
            continue
        if len(d_set) == 1 and d_set.issubset(capa_ids):
            return True
        if len(d_set) >= 2 and d_set.issubset(capa_ids):
            return True
        if len(d_set) >= 3:
            d_core = {gid for gid in d_set if pos_by_id.get(gid) not in _ACCESSORY_POSITIONS}
            if len(d_core) >= 2 and capa_core == d_core:
                return True
    return False


def _outfit_visual_signature(
    garments: list[dict[str, Any]],
) -> tuple[list[float] | None, list[float]]:
    """Firma visual (embedding promedio + vector HSV promedio) para diversidad visual en MMR."""
    embs = [g["embedding"] for g in garments if g.get("embedding")]
    mean_emb: list[float] | None = None
    if embs and all(len(e) == len(embs[0]) for e in embs):
        dim = len(embs[0])
        summed = [sum(e[d] for e in embs) / len(embs) for d in range(dim)]
        norm = math.sqrt(sum(x * x for x in summed))
        if norm > 0:
            mean_emb = [x / norm for x in summed]

    hsv_vecs: list[list[float]] = []
    for g in garments:
        colors = g.get("colors") or []
        if not colors:
            continue
        h, s, v = _resolve_hsv(colors[0])
        rad = math.radians(h)
        hsv_vecs.append([math.cos(rad), math.sin(rad), s / 100.0, v / 100.0])

    if hsv_vecs:
        mean_hsv = [sum(vec[d] for vec in hsv_vecs) / len(hsv_vecs) for d in range(4)]
        h_norm = math.sqrt(sum(x * x for x in mean_hsv))
        if h_norm > 0:
            mean_hsv = [x / h_norm for x in mean_hsv]
    else:
        mean_hsv = [0.0, 0.0, 0.0, 0.0]

    return mean_emb, mean_hsv


def _visual_similarity(
    sig_a: tuple[list[float] | None, list[float]],
    sig_b: tuple[list[float] | None, list[float]],
) -> tuple[float, bool]:
    """Devuelve (similitud_visual en [0,1], tiene_embeddings)."""
    emb_a, hsv_a = sig_a
    emb_b, hsv_b = sig_b
    color_sim = max(0.0, min(1.0, _cosine(hsv_a, hsv_b))) if any(hsv_a) and any(hsv_b) else 0.0
    if emb_a is not None and emb_b is not None:
        emb_sim = max(0.0, min(1.0, _cosine(emb_a, emb_b)))
        return 0.65 * emb_sim + 0.35 * color_sim, True
    return color_sim, False


def _seleccionar_con_diversidad(
    rankeados: list[dict[str, Any]],
    limit: int,
    diversity_weight: float = 0.35,
) -> list[dict[str, Any]]:
    """Re-ranking voraz tipo MMR que combina solapamiento por ID y similitud visual."""
    if len(rankeados) <= 1 or limit <= 1:
        return rankeados[:limit]

    signatures = [_outfit_visual_signature(r.get("garments", [])) for r in rankeados]
    garment_sets = [{g["id"] for g in r.get("garments", []) if "id" in g} for r in rankeados]
    core_shapes = [
        (
            _normalize_aesthetic(r.get("aesthetic")),
            frozenset(
                str(g.get("position") or "")
                for g in r.get("garments", [])
                if g.get("position") not in _ACCESSORY_POSITIONS
            ),
        )
        for r in rankeados
    ]

    selected_indices: list[int] = [0]
    used_garments: set[str] = set(garment_sets[0])
    remaining = list(range(1, len(rankeados)))

    while remaining and len(selected_indices) < limit:
        best_pos: int | None = None
        best_mmr = float("-inf")
        for pos, idx in enumerate(remaining):
            cand_ids = garment_sets[idx]
            if cand_ids:
                max_jaccard = max(
                    len(cand_ids & garment_sets[s]) / len(cand_ids | garment_sets[s])
                    for s in selected_indices
                    if (cand_ids | garment_sets[s])
                )
                used_ratio = len(cand_ids & used_garments) / len(cand_ids)
            else:
                max_jaccard = 0.0
                used_ratio = 0.0

            id_redundancy = 0.7 * max_jaccard + 0.3 * used_ratio

            max_vis = 0.0
            is_visual_dup = False
            for s in selected_indices:
                vis_sim, has_embs = _visual_similarity(signatures[idx], signatures[s])
                max_vis = max(max_vis, vis_sim)
                if has_embs and vis_sim >= _VISUAL_DUPLICATE_THRESHOLD and core_shapes[idx] == core_shapes[s]:
                    is_visual_dup = True
                    break

            if is_visual_dup:
                continue

            combined_redundancy = 0.55 * id_redundancy + 0.45 * max_vis
            mmr = (1.0 - diversity_weight) * rankeados[idx]["_score"] - diversity_weight * combined_redundancy
            if mmr > best_mmr:
                best_mmr = mmr
                best_pos = pos

        if best_pos is None:
            break

        chosen_idx = remaining.pop(best_pos)
        selected_indices.append(chosen_idx)
        used_garments.update(garment_sets[chosen_idx])

    return [rankeados[i] for i in selected_indices]


def _rankear_y_explicar_combos(
    combos: list[list[dict[str, Any]]],
    disliked_combinations: list[set[str]] | None = None,
    preferred_aesthetics: list[str] | None = None,
    occasion: str | None = None,
    weather: str | None = None,
    limit: int = 6,
) -> list[dict[str, Any]]:
    """Aplica scoring multimodal (cromático + embedding + contexto + feedback) y explicabilidad."""
    pos_by_id = {
        g["id"]: str(g.get("position") or "").strip().lower()
        for capas in combos
        for g in capas
        if "id" in g
    }
    rankeados: list[dict[str, Any]] = []
    for capas in combos:
        capa_ids = {g["id"] for g in capas if "id" in g}
        if _is_disliked_combo(capa_ids, disliked_combinations, pos_by_id):
            continue

        cache_key = tuple(sorted(capa_ids))
        if cache_key in _COMBO_SCORES_CACHE:
            chroma, emb = _COMBO_SCORES_CACHE[cache_key]
        else:
            chroma = score_outfit(capas)
            emb = embedding_score([g["embedding"] for g in capas if g.get("embedding")])
            if len(_COMBO_SCORES_CACHE) > 5000:
                _COMBO_SCORES_CACHE.clear()
            _COMBO_SCORES_CACHE[cache_key] = (chroma, emb)

        raw_score = WEIGHTS["chromatic"] * chroma + WEIGHTS["embedding"] * emb
        delta = 0.0
        max_bonus = 0.0

        capas_ordenadas = _ordenar_capas(capas)
        estetica = _estetica_dominante(capas_ordenadas)
        estetica_norm = _normalize_aesthetic(estetica)
        preferred_norm = {_normalize_aesthetic(a) for a in (preferred_aesthetics or [])}

        # 1. Modulación por feedback previo (Memoria de estilo)
        if preferred_norm:
            max_bonus += 0.10
            if estetica_norm in preferred_norm:
                delta += 0.10

        # 2. Modulación por contexto térmico (Clima)
        has_outer = any(
            g.get("position") in (GarmentPosition.OUTERWEAR.value, GarmentPosition.OUTERWEAR)
            for g in capas
        )
        if weather == "cold":
            max_bonus += 0.12
            delta += 0.12 if has_outer else -0.15
        elif weather == "warm":
            max_bonus += 0.08
            delta += -0.20 if has_outer else 0.08

        # 3. Modulación por ocasión (validada por prenda individual + estética dominante)
        occasion_match = False
        occasion_label = occasion
        if occasion:
            occ_lower = occasion.strip().lower()
            rules = _OCCASION_RULES.get(occ_lower)
            if rules:
                occasion_label = str(rules["label"])
                occ_bonus = 0.18 if occ_lower not in ("university", "casual") else 0.10
                max_bonus += occ_bonus
                clashes = _count_occasion_clashes(capas, rules)
                if clashes > 0:
                    delta -= 0.22 * clashes
                elif estetica_norm in rules["match"]:
                    occasion_match = True
                    delta += occ_bonus
                else:
                    delta -= 0.10

        # 4. Modulación por estampados (pattern clash vs equilibrio con piezas lisas)
        patrones = [
            str(g.get("pattern")).strip().lower()
            for g in capas
            if g.get("pattern")
        ]
        busy_count = sum(1 for p in patrones if p in _BUSY_PATTERNS)
        solid_count = sum(1 for p in patrones if p == "solid")
        pattern_note: str | None = None
        if patrones:
            max_bonus += 0.04
        if busy_count >= 2:
            delta -= 0.14
        elif busy_count == 1 and solid_count >= 1:
            delta += 0.04
            pattern_note = "equilibrio entre estampado y piezas lisas"

        # Proyección monótona en [0, 1] sin clamping prematuro por cada regla
        score = max(0.0, min(1.0, (raw_score + delta) / (1.0 + max_bonus)))

        # Generación de explicación explicable para el usuario
        explicacion_partes = []
        if chroma >= 0.75:
            explicacion_partes.append(f"Alta armonía de color ({round(chroma * 100)}%)")
        else:
            explicacion_partes.append(f"Contraste tonal equilibrado ({round(chroma * 100)}%)")

        if pattern_note:
            explicacion_partes.append(pattern_note)

        if weather == "cold" and has_outer:
            explicacion_partes.append("capa exterior térmica para bajas temperaturas")
        elif weather == "warm" and not has_outer:
            explicacion_partes.append("composición ligera y fresca para clima cálido")

        if occasion:
            if occasion_match:
                explicacion_partes.append(f"adecuado para {occasion_label}")
            else:
                explicacion_partes.append(
                    f"sin prendas específicas de {occasion_label} en tu armario; opción más adaptable"
                )
        else:
            explicacion_partes.append(f"estilo {estetica}")

        reason = ", ".join(explicacion_partes).capitalize() + "."

        rankeados.append(
            {
                "aesthetic": estetica,
                "garments": capas_ordenadas,
                "chromatic_score": round(chroma, 4),
                "embedding_score": round(emb, 4),
                "occasion": occasion,
                "weather": weather,
                "reason": reason,
                "_score": round(score, 4),
                "_occasion_match": occasion_match,
            }
        )

    if occasion and any(r["_occasion_match"] for r in rankeados):
        rankeados = [r for r in rankeados if r["_occasion_match"]]

    for r in rankeados:
        r.pop("_occasion_match", None)

    rankeados.sort(key=lambda r: -r["_score"])
    return _seleccionar_con_diversidad(rankeados, limit)


def recommend_outfits(
    garments: list[dict[str, Any]],
    target_aesthetic: str | None = None,
    limit: int = 6,
    disliked_combinations: list[set[str]] | None = None,
    preferred_aesthetics: list[str] | None = None,
    occasion: str | None = None,
    weather: str | None = None,
) -> list[dict[str, Any]]:
    """Devuelve los mejores outfits armados con `garments`, aplicando personalizacion y contexto.

    Descarta automáticamente prendas cuyo status sea diferente de 'AVAILABLE'.
    """
    # Excluir prendas en lavandería, reparación o inactivas
    disponibles = [g for g in garments if g.get("status", "AVAILABLE") == "AVAILABLE"]
    if not disponibles:
        return []

    if target_aesthetic:
        target_norm = _normalize_aesthetic(target_aesthetic)
        filtradas = [g for g in disponibles if _normalize_aesthetic(g.get("aesthetic")) == target_norm]
        if filtradas:
            disponibles = filtradas

    agrupadas = _por_posicion(disponibles)
    combos = _combinaciones(agrupadas)
    return _rankear_y_explicar_combos(
        combos,
        disliked_combinations=disliked_combinations,
        preferred_aesthetics=preferred_aesthetics,
        occasion=occasion,
        weather=weather,
        limit=limit,
    )


def remix_outfit(
    garments: list[dict[str, Any]],
    pinned_garment_ids: list[str],
    target_aesthetic: str | None = None,
    limit: int = 6,
    disliked_combinations: list[set[str]] | None = None,
    preferred_aesthetics: list[str] | None = None,
    occasion: str | None = None,
    weather: str | None = None,
) -> list[dict[str, Any]]:
    """Genera alternativas de outfit anclando estrictamente las prendas fijadas en `pinned_garment_ids`.

    Las prendas no ancladas se completan con prendas del guardarropa que estén 'AVAILABLE'.
    """
    pinned_set = set(pinned_garment_ids)
    pinned_garments = [g for g in garments if g.get("id") in pinned_set]
    if not pinned_garments:
        return recommend_outfits(
            garments,
            target_aesthetic=target_aesthetic,
            limit=limit,
            disliked_combinations=disliked_combinations,
            preferred_aesthetics=preferred_aesthetics,
            occasion=occasion,
            weather=weather,
        )

    # Identificar prendas ancladas por posición
    pinned_by_pos: dict[str, dict[str, Any]] = {}
    for g in pinned_garments:
        pos = g.get("position")
        if pos:
            # Si pos es un enum, extraer .value
            pos_str = pos.value if hasattr(pos, "value") else str(pos)
            pinned_by_pos[pos_str] = g

    # Prendas disponibles para las posiciones restantes
    libres = [
        g for g in garments
        if g.get("id") not in pinned_set and g.get("status", "AVAILABLE") == "AVAILABLE"
    ]
    if target_aesthetic:
        target_norm = _normalize_aesthetic(target_aesthetic)
        filtradas = [g for g in libres if _normalize_aesthetic(g.get("aesthetic")) == target_norm]
        if filtradas:
            libres = filtradas

    agrupadas = _por_posicion(libres)

    # Armado condicional de capas respetando las fijadas (doble ancla: top+bottom o dress)
    outers: list[dict[str, Any] | None]
    if GarmentPosition.OUTERWEAR.value in pinned_by_pos:
        outers = [pinned_by_pos[GarmentPosition.OUTERWEAR.value]]
    elif agrupadas[GarmentPosition.OUTERWEAR]:
        outers = [*agrupadas[GarmentPosition.OUTERWEAR], None]
    else:
        outers = [None]

    shoes_fijos = GarmentPosition.FOOTWEAR.value in pinned_by_pos
    shoes = (
        [pinned_by_pos[GarmentPosition.FOOTWEAR.value]]
        if shoes_fijos
        else agrupadas[GarmentPosition.FOOTWEAR]
    )

    bags_fijos = GarmentPosition.BAG.value in pinned_by_pos
    bags = (
        [pinned_by_pos[GarmentPosition.BAG.value]]
        if bags_fijos
        else agrupadas[GarmentPosition.BAG]
    )

    nucleos: list[list[dict[str, Any]]] = []
    has_pinned_dress = GarmentPosition.DRESS.value in pinned_by_pos
    has_pinned_split = (
        GarmentPosition.TOP.value in pinned_by_pos
        or GarmentPosition.BOTTOM.value in pinned_by_pos
    )

    if has_pinned_dress:
        dress = pinned_by_pos[GarmentPosition.DRESS.value]
        for outer in outers:
            nucleos.append([c for c in (dress, outer) if c is not None])
    else:
        tops = (
            [pinned_by_pos[GarmentPosition.TOP.value]]
            if GarmentPosition.TOP.value in pinned_by_pos
            else agrupadas[GarmentPosition.TOP]
        )
        bottoms = (
            [pinned_by_pos[GarmentPosition.BOTTOM.value]]
            if GarmentPosition.BOTTOM.value in pinned_by_pos
            else agrupadas[GarmentPosition.BOTTOM]
        )
        for bottom in bottoms:
            for top in tops:
                for outer in outers:
                    nucleos.append([c for c in (bottom, top, outer) if c is not None])

        if not has_pinned_split:
            for dress in agrupadas[GarmentPosition.DRESS]:
                for outer in outers:
                    nucleos.append([c for c in (dress, outer) if c is not None])

    combos = [
        capas
        for capas in _acoplar_complementos(
            nucleos,
            shoes=shoes,
            bags=bags,
            shoes_fijos=shoes_fijos,
            bags_fijos=bags_fijos,
        )
        if pinned_set.issubset({g["id"] for g in capas if "id" in g})
    ]

    return _rankear_y_explicar_combos(
        combos,
        disliked_combinations=disliked_combinations,
        preferred_aesthetics=preferred_aesthetics,
        occasion=occasion,
        weather=weather,
        limit=limit,
    )


def evaluate_manual_combo(
    garments: list[dict[str, Any]],
    occasion: str | None = None,
    weather: str | None = None,
) -> dict[str, Any]:
    """Evalúa una combinación elegida manualmente por el usuario."""
    resultados = _rankear_y_explicar_combos(
        [garments],
        occasion=occasion,
        weather=weather,
        limit=1,
    )
    return resultados[0]


def _estetica_dominante(capas: list[dict[str, Any]]) -> str:
    """Estetica mas repetida entre las prendas; empate -> top o dress."""
    conteo: dict[str, int] = {}
    for g in capas:
        a = g.get("aesthetic") or "casual"
        conteo[a] = conteo.get(a, 0) + 1
    ancla = next(
        (
            g
            for g in capas
            if g["position"] in (GarmentPosition.TOP.value, GarmentPosition.DRESS.value)
        ),
        None,
    )
    if ancla and (ancla.get("aesthetic") or "casual") in conteo:
        return ancla["aesthetic"] or "casual"
    return max(conteo.items(), key=lambda kv: kv[1])[0]
