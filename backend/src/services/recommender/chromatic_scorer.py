"""Score de armonia cromatica entre prendas (B3, MVP sin Triplet Loss).

Reglas de color tradicionales aplicadas a los colores dominantes en HSV:

- Neutrales (baja saturacion): combinan con todo, aportan score alto.
- Armonias reales (complementario, analogo, triadic, monocromatico): score
  proporcional a la "cercania" a una armonia canonica.
- Contraste de valor (claro + oscuro): bonus, es lo que hace legible un outfit.

El score final es un promedio ponderado por masa de color de cada prenda
(peso relativo del color dominante sobre los demas). Va en [0,1] porque el
Zod del frontend lo valida asi (`OutfitSchema.chromatic_score`).

Cuando entre el fine-tuning con Triplet Loss (historia por hacer), esta
funcion se reemplaza por el scoring con embedding aprendido; la interfaz
`score_pair` no cambia.
"""

from __future__ import annotations

import colorsys
import math
from typing import Any

# Umbrales de armonia en grados de hue.
_ANALOGO_MAX = 45.0
# Banda complementaria (hue ~180 ± 30) como lista de bandas, igual que _TRIADICO.
_COMPLEMENTARIO = ((150.0, 210.0),)
_TRIADICO = ((90.0, 150.0), (210.0, 270.0))
_SAT_NEUTRO = 20.0  # s < 20% se considera neutral (gris/negro/blanco)


def _distancia_hue(a: float, b: float) -> float:
    """Distancia circular entre dos hues en grados."""
    d = abs(a - b) % 360.0
    return min(d, 360.0 - d)


def _resolve_hsv(color: dict[str, Any]) -> tuple[float, float, float]:
    """Extrae (h, s, v) tolerando entradas legacy con solo hex o rgb."""
    if all(k in color and color[k] is not None for k in ("h", "s", "v")):
        return float(color["h"]), float(color["s"]), float(color["v"])

    rgb = color.get("rgb")
    if isinstance(rgb, (list, tuple)) and len(rgb) == 3:
        r, g, b = (max(0.0, min(255.0, float(c))) for c in rgb)
        h, s, v = colorsys.rgb_to_hsv(r / 255.0, g / 255.0, b / 255.0)
        return h * 360.0, s * 100.0, v * 100.0

    hex_str = color.get("hex")
    if isinstance(hex_str, str) and len(hex_str) == 7 and hex_str.startswith("#"):
        try:
            r = int(hex_str[1:3], 16)
            g = int(hex_str[3:5], 16)
            b = int(hex_str[5:7], 16)
            h, s, v = colorsys.rgb_to_hsv(r / 255.0, g / 255.0, b / 255.0)
            return h * 360.0, s * 100.0, v * 100.0
        except ValueError:
            pass

    return 0.0, 0.0, 50.0


def _color_mass(color: dict[str, Any]) -> float:
    if color.get("mass") is not None:
        return float(color["mass"])
    if color.get("percentage") is not None:
        return max(0.0, min(1.0, float(color["percentage"]) / 100.0))
    return 0.5


def _es_neutral(color: dict[str, Any]) -> bool:
    _, s, _ = _resolve_hsv(color)
    return s < _SAT_NEUTRO


def _armonia_hue(h1: float, h2: float) -> float:
    """Score de armonia entre dos hues puros, en [0,1]."""
    d = _distancia_hue(h1, h2)
    if d <= _ANALOGO_MAX:
        # Analogo: interpolacion lineal, cuanto mas cerca mejor.
        return 1.0 - 0.2 * (d / _ANALOGO_MAX)
    for lo, hi in _COMPLEMENTARIO:
        if lo <= d <= hi:
            # Complementario: ideal ~180, decae hacia los extremos de la banda.
            centro = (lo + hi) / 2.0
            return 0.95 - 0.25 * (abs(d - centro) / (hi - lo) * 2.0)
    for banda in _TRIADICO:
        lo, hi = banda
        if lo <= d <= hi:
            centro = (lo + hi) / 2.0
            return 0.85 - 0.25 * (abs(d - centro) / (hi - lo) * 2.0)
    # Fuera de toda armonia canonica: decae suavemente con la distancia.
    return max(0.3, 0.55 - (d - 270.0) / 360.0)


def _valor_contraste(v1: float, v2: float) -> float:
    """Bonus por diferencia de valor (claro vs oscuro), en [0,1]."""
    diff = abs(v1 - v2) / 100.0
    return 0.5 + 0.5 * diff


def score_pair(
    colors_a: list[dict[str, Any]],
    colors_b: list[dict[str, Any]],
) -> float:
    """Armonia cromatica entre dos prendas, en [0,1].

    Promedia el mejor score entre los colores de A y los de B, ponderado por
    la masa de cada color (el dominante pesa mas). Neutrales en cualquier lado
    tiran el score hacia arriba porque combinan con todo.
    """
    if not colors_a or not colors_b:
        return 0.5  # sin datos cromaticos: neutral, no castiga

    total_peso = 0.0
    acum = 0.0
    for ca in colors_a:
        ha, sa, va = _resolve_hsv(ca)
        ma = _color_mass(ca)
        for cb in colors_b:
            hb, sb, vb = _resolve_hsv(cb)
            peso = ma * _color_mass(cb)
            if sa < _SAT_NEUTRO or sb < _SAT_NEUTRO:
                valor = _valor_contraste(va, vb)
                if sa < _SAT_NEUTRO and sb < _SAT_NEUTRO:
                    sub = 0.56 + 0.32 * valor
                else:
                    sub = 0.60 + 0.28 * valor
            else:
                hue = _armonia_hue(ha, hb)
                valor = _valor_contraste(va, vb)
                sub = 0.75 * hue + 0.25 * valor
            acum += sub * peso
            total_peso += peso
    if total_peso == 0:
        return 0.5
    return min(1.0, max(0.0, acum / total_peso))


def score_outfit(garments: list[dict[str, Any]]) -> float:
    """Armonia global de un outfit: promedio de todos los pares, en [0,1]."""
    if len(garments) < 2:
        return 0.8  # una sola prenda no puede discordar consigo misma
    scores = []
    for i in range(len(garments)):
        for j in range(i + 1, len(garments)):
            scores.append(score_pair(garments[i].get("colors") or [], garments[j].get("colors") or []))
    return min(1.0, max(0.0, sum(scores) / len(scores)))


def embedding_score(embeddings: list[list[float]]) -> float:
    """Similitud coseno promedio entre embeddings CLIP de las prendas, en [0,1].

    CLIP vive en [-1,1]; se desplaza a [0,1] para cumplir el contrato Zod. Es
    el proxy del embedding_score hasta que exista el Triplet Loss entrenado.
    """
    if len(embeddings) < 2:
        return 0.5
    sims = []
    for i in range(len(embeddings)):
        for j in range(i + 1, len(embeddings)):
            sims.append(_cosine(embeddings[i], embeddings[j]))
    prom = sum(sims) / len(sims)
    return min(1.0, max(0.0, (prom + 1.0) / 2.0))


def _cosine(a: list[float], b: list[float]) -> float:
    if not a or not b or len(a) != len(b):
        return 0.0
    dot = sum(x * y for x, y in zip(a, b))
    na = math.sqrt(sum(x * x for x in a))
    nb = math.sqrt(sum(y * y for y in b))
    if na == 0 or nb == 0:
        return 0.0
    return dot / (na * nb)
