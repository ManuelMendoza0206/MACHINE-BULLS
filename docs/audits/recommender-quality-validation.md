# Validación de Calidad del Recomendador StyleMe

- **Línea base evaluada:** commit `271751e` (`backend/src/services/recommender/engine.py`, `backend/src/services/recommender/chromatic_scorer.py`)
- **Fecha de ejecución:** 2026-12-14
- **Estado del código:** solo diagnóstico (sin modificaciones a pesos, umbrales, modelos ni reglas durante esta fase).

> **Distinción metodológica (crítica para la defensa):**
> Todas las pruebas ejecutadas en este informe son **pruebas automatizadas de comportamiento, invariantes y métricas proxy** (armonía HSV, similitud coseno de embeddings, solapamiento Jaccard y cumplimiento de restricciones). **Que un outfit apruebe estas métricas NO demuestra por sí mismo que sea estéticamente bueno ante criterio humano** — la evaluación estética real requiere juicio visual humano sobre prendas reales.

---

## 1. Escenario reproducible y suite automatizada

Además de los **34 tests** existentes (`pytest tests/test_chromatic_scorer.py tests/test_recommender_quality.py tests/test_context_and_analytics.py tests/test_phase3_and_4.py tests/test_seed_coverage.py -q`), se ejecutó un script de auditoría controlada sobre un guardarropa sintético de **15 prendas** (`4` tops, `4` bottoms, `2` outerwear, `3` footwear, `2` bags) más **7 escenarios límite**:

- **Tops:** `top-white-shirt` (formal, solid), `top-navy-tee` (casual, solid), `top-olive-tech` (gorpcore, solid), `top-red-stripe` (streetwear, striped).
- **Bottoms:** `bot-black-pants` (formal, solid), `bot-blue-jeans` (casual, solid), `bot-cargo-jogger` (gorpcore, solid), `bot-plaid-trouser` (starboy, plaid).
- **Outerwear:** `out-camel-coat` (old money, solid), `out-black-shell` (gorpcore, solid).
- **Footwear:** `shoe-white-sneaker` (casual), `shoe-brown-loafer` (old money), `shoe-trail-boot` (gorpcore).
- **Bags:** `bag-black-tote` (formal), `bag-olive-sling` (gorpcore).

---

## 2. Resultados y métricas observadas por dimensión

### 2.1 Calidad de combinaciones y diversidad del Top-6 (Base sin filtros)
- **Latencia observada:** `38.36 ms`
- **Cobertura de prendas únicas en Top-6:** `15 / 15` (`100%` del armario aparece al menos una vez)
- **Pares `top + bottom` únicos:** `6 / 6`
- **Solapamiento Jaccard entre pares del Top-6:** promedio `0.0824` (máximo `0.2000`)
- **Rango de scores:** `chromatic_score` `[0.7543, 0.9479]`, `embedding_score` `[0.8312, 0.9997]`, `_score` `[0.8400, 0.9686]`
- **Distribución de estéticas:** `gorpcore: 2`, `casual: 2`, `formal: 1`, `streetwear: 1`

| Posición | `_score` | `chroma` | `emb` | Estética | Prendas |
| :--- | :---: | :---: | :---: | :--- | :--- |
| `#1` | `0.9686` | `0.9479` | `0.9997` | `gorpcore` | `bot-cargo-jogger`, `top-olive-tech`, `shoe-trail-boot`, `bag-olive-sling` |
| `#2` | `0.8996` | `0.8328` | `0.9996` | `casual` | `bot-blue-jeans`, `top-navy-tee`, `shoe-white-sneaker` |
| `#3` | `0.8949` | `0.8253` | `0.9993` | `formal` | `bot-black-pants`, `top-white-shirt`, `out-camel-coat`, `shoe-brown-loafer` |
| `#4` | `0.8545` | `0.8034` | `0.8312` | `streetwear` | `bot-cargo-jogger`, `top-red-stripe`, `out-black-shell`, `shoe-white-sneaker`, `bag-black-tote` |
| `#5` | `0.8400` | `0.7543` | `0.8686` | `casual` | `bot-plaid-trouser`, `top-navy-tee`, `out-black-shell`, `shoe-trail-boot` |
| `#6` | `0.8634` | `0.8478` | `0.8868` | `gorpcore` | `bot-blue-jeans`, `top-olive-tech`, `shoe-brown-loafer` |

### 2.2 Contexto (Ocasión, Clima y Estética Objetivo)

| Contexto | Resultados | Únicos / Pares T+B | Jaccard prom. | Rango `_score` | Observación |
| :--- | :---: | :---: | :---: | :---: | :--- |
| `occasion="work"` | `6` (`formal: 6`) | `11` / `3` | `0.2579` | `[0.9660, 1.0000]` | Clamping a `1.0` comprime diferencias arriba |
| `occasion="casual"` | `6` (`streetwear: 3, casual: 3`) | `13` / `6` | `0.1566` | `[0.9400, 1.0000]` | Coincide exactamente con `university` |
| `occasion="university"` | `6` (`streetwear: 3, casual: 3`) | `13` / `6` | `0.1566` | `[0.9400, 1.0000]` | Misma salida que `casual` |
| `occasion="party"` | `6` (`streetwear: 6`) | `11` / `3` | `0.2738` | `[0.9912, 1.0000]` | Saturado en `[0.99, 1.0]` |
| `occasion="sport"` | `6` (`gorpcore: 3, streetwear: 3`) | `12` / `6` | `0.1451` | `[1.0000, 1.0000]` | **Los 6 empatan en `1.0000`**; incluye `bot-black-pants` y `bag-black-tote` |
| `weather="cold"` | `6` | — | — | `#1 = 1.0` | `6 / 6` incluyen `outerwear` |
| `weather="mild"` | `6` | — | — | `#1 = 0.9686` | `3 / 6` incluyen `outerwear` |
| `weather="warm"` | `6` | — | — | `#1 = 1.0` | `0 / 6` incluyen `outerwear` |
| `target_aesthetic="formal"` | `2` | — | — | — | Solo `formal: 2` |
| `target_aesthetic="gorpcore"` | `4` | — | — | — | Solo `gorpcore: 4` |
| `target_aesthetic="y2k_nonexistent"` | `6` | — | — | — | Fallback silencioso a todo el armario |

### 2.3 Disponibilidad
- Con `top-white-shirt` y `bot-black-pants` en `LAUNDRY`, `out-camel-coat` en `REPAIR`, y `shoe-brown-loafer` en `INACTIVE`:
  - `outfits=6`, `leaked_unavailable=[]` (**0% de fugas**, cumplimiento 100%).

### 2.4 Contribución de accesorios (Calzado y Bolsos)
Delta al agregar `footwear` / `bag` respecto al núcleo (`top + bottom (+ outerwear)`):

| Outfit | `chroma_delta` | `emb_delta` | Accesorios añadidos |
| :--- | :---: | :---: | :--- |
| `#1` | `-0.0346` | `+0.0001` | `shoe-trail-boot`, `bag-olive-sling` |
| `#2` | `-0.0443` | `+0.0003` | `shoe-white-sneaker` |
| `#3` | `+0.0060` | `+0.0002` | `shoe-brown-loafer` |
| `#4` | `+0.0021` | `-0.1079` | `shoe-white-sneaker`, `bag-black-tote` |
| `#5` | `-0.0055` | `+0.0619` | `shoe-trail-boot` |
| `#6` | `+0.0840` | `-0.0372` | `shoe-brown-loafer` |

**Lectura crítica:** en 4 de 6 casos los accesorios bajaron ligeramente la armonía cromática o el embedding (`-0.1079` en `#4` porque el núcleo `streetwear` se combinó con `shoe-white-sneaker` + `bag-black-tote`, cuya estética/embedding no coincide). Al ser obligatorio incluir `footwear` cuando existe en el armario, el motor acopla un zapato aunque empeore el conjunto.

### 2.5 Personalización (Likes y Dislikes)
- **Like / preferencia (`preferred_aesthetics=["gorpcore"]`):** el `#1` pasó de `0.9686` a `1.0` (`['bot-blue-jeans', 'top-olive-tech', 'out-camel-coat', 'shoe-trail-boot', 'bag-olive-sling']`). Nótese que al sumar `+0.10`, el algoritmo cambió el `#1` hacia una combinación que mezcla `out-camel-coat` (`old money`) con `top-olive-tech` (`gorpcore`).
- **Dislike exacto sobre `#1`:** `still_present=False`, pero el nuevo `#1` fue `['bot-cargo-jogger', 'top-olive-tech', 'shoe-trail-boot']` — **exactamente el mismo outfit sin el bolso `bag-olive-sling`**.
- **Dislike de subconjunto (`{"top-white-shirt", "bot-black-pants"}`):** `subset_present=False` (ningún outfit volvió a juntar ambas prendas).
- **Dislike de 1 sola prenda (`{"top-white-shirt"}`):** `top-white-shirt_still_in=True` porque la condición en `engine.py` exige `len(d_set) > 1` para bloquear subconjuntos.

### 2.6 Casos límite

| Caso límite | Resultado observado | Estado |
| :--- | :--- | :--- |
| `7a` Guardarropa mínimo (`1 top, 1 bottom`) | `1` outfit válido | OK |
| `7b` Solo tops (`0 bottoms, 0 dresses`) | `0` outfits (sin crash) | OK |
| `7c` Todas en `LAUNDRY` | `0` outfits (sin crash) | OK |
| `7d` 6 remeras negras casi idénticas + 2 jeans iguales | `6` outfits, `8` IDs únicos, `avg_jaccard=0.2222`, `score=[0.8675, 0.8717]` | **Limitación**: distintos IDs, pero **visualmente repetidos** |
| `7e` Vestido + tops/bottoms (`dress isolation`) | `5` outfits, `mixed_violation=False` | OK |
| `7f` Dislike de 1 prenda (`len == 1`) | Sigue recomendando la prenda | **Limitación** |
| `7g` Clima `warm` con `outerwear` en armario | `0 / 6` outfits con `outerwear` | OK (pero ver nota: fue excluido por penalización `-0.20` cuando había alternativas sin abrigo) |

---

## 3. Ejemplos concretos observados

### Recomendaciones correctas
1. **Base `#1` (`score=0.9686`):** `bot-cargo-jogger` + `top-olive-tech` + `shoe-trail-boot` + `bag-olive-sling` (`gorpcore`). Coherencia de estética, color tierra/oliva y accesorios consistentes.
2. **Base `#3` (`score=0.8949`):** `bot-black-pants` + `top-white-shirt` + `out-camel-coat` + `shoe-brown-loafer` (`formal`). Buen contraste blanco/negro, capa exterior y calzado acordes.
3. **`occasion="work"` `#1` (`score=1.0`):** `bot-black-pants` + `top-white-shirt` + `out-camel-coat` + `shoe-brown-loafer` + `bag-black-tote`. Conjunto formal completo sin filtración de prendas deportivas.

### Recomendaciones problemáticas
1. **`occasion="sport"` `#1` (`score=1.0`):** `bot-black-pants` (pantalón formal) + `top-olive-tech` + `out-black-shell` + `shoe-white-sneaker` + `bag-black-tote` (bolso formal). Aunque las otras piezas son deportivas/casual, `bot-black-pants` y `bag-black-tote` no corresponden a deporte; entraron porque solo se validó `estetica_norm` dominante y no la coherencia individual de cada prenda con `sport`.
2. **Saturación de scores en `occasion="sport"`:** los **6** outfits del Top-6 empataron exactamente en `_score = 1.0`, anulando la capacidad de ordenar del mejor al peor y dejando el orden final únicamente a MMR.
3. **`preferred_aesthetics=["gorpcore"]` `#1`:** devolvió `bot-blue-jeans` + `top-olive-tech` + `out-camel-coat` (`old money`) + `shoe-trail-boot` + `bag-olive-sling`, mezclando un abrigo camel formal/old-money dentro de un outfit `gorpcore` porque el bonus `+0.10` saturó el score en `1.0`.
4. **Bypass trivial del dislike (`#1`):** al marcar dislike sobre `#1` (`bot-cargo-jogger`, `top-olive-tech`, `shoe-trail-boot`, `bag-olive-sling`), el motor devolvió exactamente el mismo trio (`bot-cargo-jogger`, `top-olive-tech`, `shoe-trail-boot`) quitando el bolso.
5. **Caso `7d` (prendas casi idénticas):** `6` remeras negras casi iguales producen `6` outfits con `avg_jaccard = 0.2222` en IDs, aunque ante un usuario humano son prácticamente el mismo outfit repetido 6 veces.

---

## 4. Fallos y limitaciones identificados

1. **Saturación (`clamping` a `1.0`) tras bonificaciones aditivas:** el score base (`~0.85–0.96`) más los bonus de ocasión (`+0.18`), clima (`+0.12`) y preferencia (`+0.10`) superan `1.0` y se recortan a `1.0`. En `occasion="sport"`, todos los candidatos quedan empatados en `1.0` y se pierde la señal de calidad relativa.
2. **Coherencia por estética dominante, no por prenda individual:** en `_rankear_y_explicar_combos`, se evalúa si la estética dominante del outfit coincide con la ocasión, pero puede colarse un pantalón formal o un bolso formal dentro de `sport` (o un abrigo `old money` en `gorpcore`) si las demás piezas inclinan la mayoría.
3. **MMR ciego a similitud visual (`7d`):** MMR mide solapamiento solo por `garment_id` (Jaccard). Si el usuario tiene varias prendas visualmente muy parecidas (por ejemplo 4 jeans azules o 5 remeras negras), el Top-6 sigue pareciendo repetitivo aunque no repita IDs.
4. **Evasión de dislike al quitar/cambiar un accesorio:** comparar `capa_ids == d_set` permite que el mismo núcleo `top + bottom + shoe` reaparezca quitando solo el `bag`.
5. **Fallback silencioso en `target_aesthetic`:** si el usuario pide una estética inexistente en su armario (`y2k_nonexistent`), el motor devuelve todo el armario sin avisar en `reason` que no había prendas de esa estética.
6. **`casual` y `university` idénticos:** en `_OCCASION_RULES`, ambas ocasiones tienen exactamente el mismo conjunto `match` (`casual`, `vintage`, `soft boy`, `minimalist`, `streetwear`), diferenciándose solo en `clash`.
7. **Accesorios con delta negativo forzado:** cuando la única opción de bolso/zapato empeora el embedding (`-0.1079`) o la armonía cromática (`-0.0443`), igual puede quedar en el outfit recomendado.

---

## 5. Propuestas de mejora priorizadas por impacto

| Prioridad | Mejora propuesta | Problema que resuelve | Impacto esperado |
| :---: | :--- | :--- | :--- |
| **P0** | **Normalizar / re-escalar bonificaciones sin truncar prematuramente en `1.0`** (o usar suma ponderada acotada / ordenación por puntuación sin clamp previo al ranking) | Empates masivos en `1.0` (`sport`, `work`, `party`) | Recupera diferenciación real entre el #1 y el #6 cuando hay filtros activos |
| **P0** | **Validar compatibilidad de ocasión por prenda (no solo estética mayoritaria)** — por ejemplo, excluir o penalizar fuerte prendas `formal`/`old money` (`pants` de vestir, `tote`, `loafers`) en `sport` | Pantalón formal y tote formal colándose en `occasion="sport"` | Coherencia real de ocasión en todo el conjunto |
| **P1** | **Dislike por núcleo (`top + bottom` / `dress + outer`) además de set exacto** | Mismo outfit reapareciendo tras quitar solo el bolso | Respeta la intención real del usuario al dar dislike |
| **P1** | **Penalización por similitud visual (embedding + color) en MMR, no solo por ID** | Caso `7d` (prendas casi iguales con distinto ID) | Evita 6 variaciones visualmente idénticas aunque tengan IDs distintos |
| **P2** | **Aviso explícito en `reason` cuando `target_aesthetic` cae en fallback** + **diferenciar reglas de `university` vs `casual`** | Fallback silencioso y duplicación de comportamiento entre `casual` y `university` | Mayor transparencia e interpretabilidad para el usuario |
| **P2** | **Evaluación humana acotada (blind A/B sobre 15–20 fotos reales del catálogo)** | Brecha entre métricas proxy y criterio estético humano | Evidencia empírica directa para la defensa del proyecto |

---

## 6. Resultados Post-Corrección P0 y P1 (Antes vs. Después)

Las cuatro mejoras priorizadas (**P0-1**, **P0-2**, **P1-3**, **P1-4**) fueron implementadas sobre `backend/src/services/recommender/engine.py` y verificadas con **38 tests** (`pytest tests/test_chromatic_scorer.py tests/test_recommender_quality.py tests/test_context_and_analytics.py tests/test_phase3_and_4.py tests/test_seed_coverage.py -q`, `0` fallos) más la re-ejecución completa de la auditoría de 7 dimensiones.

### 6.1 Comparativa Antes vs. Después (`271751e` vs. P0 + P1)

| Criterio evaluado | Antes (`271751e`) | Después (P0 + P1) | Veredicto |
| :--- | :--- | :--- | :--- |
| **Saturación de score (`sport`)** | `[1.0000, 1.0000]` (**6 empates en `1.0`**) | `[0.8470, 0.9415]` (**sin empates artificiales**) | Resuelto |
| **Saturación de score (`work` / `party`)** | `work [0.9660, 1.0000]`, `party [0.9912, 1.0000]` | `work [0.8601, 0.8810]`, `party [0.6522, 0.8412]` | Resuelto |
| **Saturación en clima (`cold` / `warm` `#1`)** | `cold=1.0`, `warm=1.0` | `cold=0.9086`, `warm=0.9363` | Resuelto |
| **Preferencia `gorpcore` (`#1`)** | `1.0` mezclando abrigo `out-camel-coat` (`old money`) | `0.9374` (`bot-cargo-jogger`, `top-olive-tech`, `shoe-trail-boot`, `bag-olive-sling`) | Resuelto |
| **Coherencia `occasion="sport"` (`#1`)** | Incluía `bot-black-pants` (formal) y `bag-black-tote` (formal) | `['bot-cargo-jogger', 'top-olive-tech', 'shoe-trail-boot', 'bag-olive-sling']` (`0` prendas formales) | Resuelto |
| **Dislike de 1 prenda (`{"top-olive-tech"}`)** | Ignorado (`len == 1` seguía apareciendo) | Excluida (`0` apariciones en Top-6) | Resuelto |
| **Dislike de outfit (`#1` completo)** | Reaparecía el mismo núcleo sin el bolso | Nuevo `#1` distinto (`streetwear`: `bot-cargo-jogger` + `top-red-stripe` + `shoe-trail-boot` + `bag-olive-sling`) | Resuelto |
| **Caso `7d`: 6 remeras negras casi idénticas + 2 jeans iguales** | `6` outfits distintos por ID (`avg_jaccard=0.2222`) | `1` outfit representativo (duplicados visuales suprimidos cuando `vis_sim >= 0.985`) | Resuelto |
| **Diversidad base (`limit=6`)** | `15/15` prendas únicas, `avg_jaccard=0.0824`, `38.36 ms` | `14/15` prendas únicas, `6/6` pares `T+B`, `avg_jaccard=0.0825`, `max_jaccard=0.1667`, `94.71 ms` | Mantenida |
| **Disponibilidad (`LAUNDRY`/`REPAIR`/`INACTIVE`)** | `0` fugas | `0` fugas | Mantenida |
| **Clima (`with_outer`)** | `cold 6/6`, `mild 3/6`, `warm 0/6` | `cold 6/6`, `mild 3/6`, `warm 0/6` | Mantenida |

### 6.2 Limitaciones restantes (fuera de alcance P0/P1 o pendientes de P2)
1. **Reglas de `casual` y `university` idénticas (P2):** siguen produciendo el mismo ranking (`score [0.8181, 0.9070]`, `avg_jaccard=0.1743`), diferenciándose solo en la etiqueta de `reason` y el `clash` con `elegant`.
2. **Fallback silencioso de `target_aesthetic` (P2):** si una estética solicitada no existe en el guardarropa, continúa devolviendo el resto del armario sin nota explícita en `reason`.
3. **Accesorios obligatorios con delta negativo:** si el usuario solo tiene un zapato/bolso incompatible en color o embedding para cierto núcleo, sigue acoplándolo al outfit.
4. **Evaluación estética humana pendiente (P2):** aunque los tests automatizados y métricas proxy muestran mejoras consistentes, la calidad estética percibida debe validarse con evaluación ciega humana sobre prendas reales del catálogo.

---

## 7. Cierre de Validación Técnica (Commit `2e4418f`)

Validación técnica ejecutada sobre el estado exacto del commit `2e4418f` **sin modificar la lógica, pesos ni reglas del recomendador**.

### 7.1 Regresión sobre la suite completa del backend (`uv run pytest -q`)
- **Resultado global:** `377 passed, 1 failed` en `57.50 s` (`378` tests totales ejecutados).
- **Regresión detectada:** `tests/test_outfit_feedback.py::test_recommender_disliked_combination_is_excluded` falló al verificar la presencia previa de `{"top-1", "bot-1"}` junto a `{"top-2", "bot-1"}`.
  - **Causa exacta:** el fixture del test define `top-1` (`[0.1, 0.2]`) y `top-2` (`[0.2, 0.3]`) ambos con el mismo color `#111111` y estética `"casual"`. Como su similitud coseno es `0.9923` y el color es idéntico (`vis_sim = 0.995 >= _VISUAL_DUPLICATE_THRESHOLD`), la supresión de duplicados visuales de P1-4 descartó `{"top-1", "bot-1"}` antes incluso de aplicar el `dislike`.

### 7.2 Comportamiento del Top-K y prendas compartidas
| Escenario de prueba (`limit=6`) | Resultado observado | Conclusión |
| :--- | :--- | :--- |
| **`2a` 1 pantalón × 4 tops visualmente distintos** (`bot-black` compartido) | `4 / 4` outfits devueltos (`top-white`, `top-red`, `top-olive`, `top-navy`) | Compartir una prenda **no** penaliza ni elimina alternativas visualmente distintas. |
| **`2b` 2 clústeres de tops con 4 duplicados c/u × 2 bottoms distintos** | `4` outfits devueltos (`white-shirt+slacks`, `black-tee+jeans`, `white-shirt+jeans`, `black-tee+slacks`) | Coherente con la decisión de producto: devuelve las `4` combinaciones visualmente diferenciadas sin rellenar hasta `6` con duplicados. |
| **`2c` 3 looks distintos únicos** | `3 / 3` outfits devueltos | No recorta de más cuando no hay duplicados. |

### 7.3 Rendimiento y profiling por tamaño de guardarropa

Medición con caché `_COMBO_SCORES_CACHE` fría (`cold`) y caliente (`warm`):

| Tamaño de guardarropa | Combos | `gen` (ms) | `rank+mmr` fría (ms) | Total fría (ms) | Total caliente (ms) |
| :--- | :---: | :---: | :---: | :---: | :---: |
| **Small** (`8`: 3T/3B/1O/1S/0Bg) | `18` | `0.01` | `4.47` | `4.48` | `3.34` |
| **Medium** (`15`: 4T/4B/2O/3S/2Bg) | `275` | `9.46` | `88.15` | `97.61` | `70.86` |
| **Large** (`32`: 8T/8B/8O/8S/0Bg) | `1,152` | `318.91` | `384.38` | **`703.31`** | **`577.79`** |
| **XLarge** (`40`: 8T/8B/8O/8S/8Bg) | `2,387` | `1,379.35` | `806.09` | **`2,185.47`** | **`1,860.19`** |

**Causa raíz del cuello de botella (`cProfile` sobre `XLarge`, `8.579 s` bajo profiler, `77.19 M` llamadas):**
1. **`79.5%` del tiempo total (`6.823 s`)** ocurre en `_cosine()` (`207,996` llamadas y `22.4 M` iteraciones en generadores Python puros), porque `_mejores_accesorios` invoca `embedding_score` dentro de `_combinaciones` (explicando los `1,379 ms` de `gen` en `40` prendas) y `rank` vuelve a recalcularlo para cada combo.
2. `_seleccionar_con_diversidad` calcula `_outfit_visual_signature` para los `2,387` combos completos (`0.386 s` bajo profiler) en lugar de acotar el pool a los mejores candidatos ya ordenados.
3. Con `>= 32` prendas activas, el endpoint supera el umbral SLO de `500 ms` configurado en `MetricsMiddleware`.

### 7.4 Recomendaciones técnicas pendientes (justificadas por mediciones)
1. **Corregir la regresión de `test_outfit_feedback.py` (prioritario antes de Etapa 2):** evitar que la supresión estricta de duplicados visuales (`>= 0.985`) se dispare en vectores de baja dimensión (`dim < 8`) o cuando existen menos candidatos totales que `limit`, manteniendo intacta la supresión en embeddings reales (`128-D` / `512-D`).
2. **Optimización de latencia (justificada para `>= 30` prendas):**
   - Precomputar una sola vez por request la matriz de similitud coseno entre pares de prendas (`N <= 48` → como máximo `1,128` productos punto frente a `207,996` llamadas actuales) y la de colores `score_pair`.
   - Calcular `_outfit_visual_signature` solo sobre un pool acotado de candidatos top (por ejemplo `rankeados[:max(limit * 10, 60)]`) en vez de los `2,387` combos.
3. **Etapa 2 (P2):** diferenciar `casual` vs `university`, informar fallback de `target_aesthetic` en `reason` y permitir omitir el accesorio único si empeora compatibilidad.
4. **Etapa 3 (Evaluación humana):** evaluación ciega con `15–20` prendas reales para validar calidad estética percibida.

---

## 8. Corrección de Regresión y Optimización de Rendimiento (Post-`914f497`)

### 8.1 Regresión de feedback resuelta sin debilitar la detección de duplicados
- **Causa corregida:** en lugar de desactivar la supresión para embeddings cortos o pocos combos, `_is_visual_near_duplicate` ahora evalúa únicamente las prendas **que difieren en la misma posición** (`cos_sim >= 0.998` y `color_sim >= 0.98`) dentro de outfits con igual estética y estructura.
- **Resultado:** `test_recommender_disliked_combination_is_excluded` vuelve a pasar (`{"top-1", "bot-1"}` excluido y `{"top-2", "bot-1"}` conservado), `test_dislike_preserves_visually_similar_alternative` verifica la prioridad del feedback sobre la similitud visual, y el caso `7d` (6 remeras negras casi idénticas) sigue suprimiendo duplicados reales (`1` outfit representativo).
- **Suite completa del backend (`uv run pytest -q`):** **`380 passed, 0 failed`** en `60.33 s`.

### 8.2 Comparativa de latencia (Antes vs. Después)

Con precomputación única por request (`_build_garment_similarity_tables`: `pair_chroma`, `pair_emb`, `pair_cos`, `pair_color_sim`) + firmas visuales cacheadas sobre un pool acotado `max(limit * 10, 60)`:

| Tamaño de guardarropa | Antes fría (ms) | Después fría (ms) | Después caliente (ms) | Aceleración (fría) | Prendas únicas / `avg_jaccard` |
| :--- | :---: | :---: | :---: | :---: | :---: |
| **Small** (`8`: 3T/3B/1O/1S/0Bg) | `4.48` | **`3.75`** | **`3.35`** | `1.2×` | `8` / `0.3200` |
| **Medium** (`15`: 4T/4B/2O/3S/2Bg) | `97.61` | **`15.77`** | **`14.70`** | **`6.2×`** | `14` / `0.1314` |
| **Large** (`32`: 8T/8B/8O/8S/0Bg) | `703.31` | **`37.93`** | **`33.94`** | **`18.5×`** | `20` / `0.0000` (SLO `< 500 ms` cumplido) |
| **XLarge** (`40`: 8T/8B/8O/8S/8Bg) | `2,185.47` | **`89.00`** | **`78.59`** | **`24.5×`** | `24` / `0.0179` (`< 100 ms`) |

- **Escenario realista 15 prendas:** `16.12 ms` (fría), `14/15` prendas únicas, `avg_jaccard = 0.1083`, scores `[0.8452, 0.9314]`.

### 8.3 Riesgo / Limitación del pool acotado (`pool_size = max(limit * 10, 60)`)
- En guardarropas grandes (`>= 32` prendas, `1,152–2,387` combos), acotar MMR a los `60` primeros candidatos por `_score` mantiene la latencia bajo `90 ms` sin pérdida de diversidad en armarios balanceados (`24` prendas únicas en `XLarge`).
- **Escenario límite identificado:** si un armario muy sesgado tiene `>= 60` combinaciones de muy alto score concentradas en 2–3 prendas neutras idénticas o de la misma estética, una combinación minoritaria pero visualmente distinta ubicada por debajo del puesto `#60` no entraría al pool de MMR. Mitigarlo en el futuro requeriría deduplicar núcleos idénticos antes de cortar el pool, si el caso aparece en datos reales.
