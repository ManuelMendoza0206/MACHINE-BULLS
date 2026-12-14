"""Tests unitarios para el servicio de remocion de fondo de prendas (rembg)."""

from __future__ import annotations

from typing import Any
from unittest.mock import MagicMock

from PIL import Image

from services.garment_analysis import background_remover
from services.garment_analysis.background_remover import (
    get_cloth_segmentation_session,
    is_rembg_available,
    refine_apparel_background,
    remove_background,
)


def test_is_rembg_available_devuelve_bool() -> None:
    """Verifica que el estado de disponibilidad sea un valor booleano."""
    disp = is_rembg_available()
    assert isinstance(disp, bool)


def test_remove_background_devuelve_formato_rgba_en_fallback(
    monkeypatch: Any,
) -> None:
    """Si rembg no esta disponible o falla, devuelve la imagen convertida a RGBA sin lanzar excepcion."""
    monkeypatch.setattr(background_remover, "is_rembg_available", lambda: False)

    img_rgb = Image.new("RGB", (64, 64), (100, 150, 200))
    res = remove_background(img_rgb)

    assert isinstance(res, Image.Image)
    assert res.mode == "RGBA"
    assert res.size == (64, 64)


def test_remove_background_con_mock_rembg(monkeypatch: Any) -> None:
    """Simula una sesion exitosa de rembg recortando el fondo a transparente."""
    img_recortada = Image.new("RGBA", (64, 64), (0, 0, 0, 0))
    for x in range(20, 44):
        for y in range(20, 44):
            img_recortada.putpixel((x, y), (255, 100, 50, 255))

    mock_remove = MagicMock(return_value=img_recortada)
    monkeypatch.setattr(background_remover, "is_rembg_available", lambda: True)
    monkeypatch.setattr(
        background_remover, "get_cloth_segmentation_session", lambda *args: MagicMock()
    )

    import rembg

    monkeypatch.setattr(rembg, "remove", mock_remove)

    img_in = Image.new("RGB", (64, 64), (255, 255, 255))
    res = remove_background(img_in)

    assert isinstance(res, Image.Image)
    assert res.mode == "RGBA"
    mock_remove.assert_called_once()
    # Verifica que el pixel central sea opaco y el del borde transparente
    assert res.getpixel((30, 30))[3] == 255
    assert res.getpixel((5, 5))[3] == 0


def test_remove_background_tolerante_a_fallos(monkeypatch: Any) -> None:
    """Si rembg.remove lanza una excepcion inesperada, aplica el fallback seguro a RGBA."""
    monkeypatch.setattr(background_remover, "is_rembg_available", lambda: True)
    monkeypatch.setattr(
        background_remover, "get_cloth_segmentation_session", lambda *args: MagicMock()
    )

    def _failing_remove(*args: Any, **kwargs: Any) -> Any:
        raise RuntimeError("ONNX inference failure")

    import rembg

    monkeypatch.setattr(rembg, "remove", _failing_remove)

    img_in = Image.new("RGB", (50, 50), (200, 50, 50))
    res = remove_background(img_in, fallback_to_original=True)

    assert isinstance(res, Image.Image)
    assert res.mode == "RGBA"


def test_remove_background_recorta_margenes_transparentes_de_captura(monkeypatch: Any) -> None:
    """Recorta capturas altas o con exceso de fondo transparente para encuadrar la prenda."""
    img_recortada = Image.new("RGBA", (500, 1400), (0, 0, 0, 0))
    for x in range(30, 460):
        for y in range(20, 470):
            img_recortada.putpixel((x, y), (20, 20, 25, 255))

    monkeypatch.setattr(background_remover, "is_rembg_available", lambda: True)
    monkeypatch.setattr(
        background_remover, "get_cloth_segmentation_session", lambda *args: MagicMock()
    )

    import rembg

    monkeypatch.setattr(rembg, "remove", MagicMock(return_value=img_recortada))

    img_in = Image.new("RGB", (500, 1400), (245, 245, 245))
    res = remove_background(img_in)

    assert res.width < 500
    assert res.height < 600
    assert abs(res.width - res.height) < 80


def test_remove_background_usa_isnet_por_defecto_y_cc_attire_si_cloth_seg(
    monkeypatch: Any,
) -> None:
    """Usa isnet-general-use por defecto y pasa cc='attire' si se pide u2net_cloth_seg."""
    captured_models: list[str] = []
    monkeypatch.setattr(background_remover, "is_rembg_available", lambda: True)
    monkeypatch.setattr(
        background_remover,
        "get_cloth_segmentation_session",
        lambda m: captured_models.append(m) or MagicMock(),
    )

    import rembg

    mock_remove = MagicMock(return_value=Image.new("RGBA", (64, 64), (10, 20, 30, 255)))
    monkeypatch.setattr(rembg, "remove", mock_remove)

    remove_background(Image.new("RGB", (64, 64), (255, 255, 255)))
    assert captured_models[-1] == "isnet-general-use"
    assert "cc" not in mock_remove.call_args.kwargs

    remove_background(Image.new("RGB", (64, 64), (255, 255, 255)), model_name="u2net_cloth_seg")
    assert captured_models[-1] == "u2net_cloth_seg"
    assert mock_remove.call_args.kwargs["cc"] == "attire"


def test_get_cloth_segmentation_session_caches_per_model(monkeypatch: Any) -> None:
    """Mantiene sesiones separadas en cache para cada modelo de rembg."""
    monkeypatch.setattr(background_remover, "_rembg_sessions", {})
    monkeypatch.setattr(background_remover, "is_rembg_available", lambda: True)

    created: list[str] = []

    def _fake_new_session(model_name: str) -> Any:
        created.append(model_name)
        return {"model": model_name}

    import rembg

    monkeypatch.setattr(rembg, "new_session", _fake_new_session)

    s1 = get_cloth_segmentation_session("isnet-general-use")
    s2 = get_cloth_segmentation_session("u2net_cloth_seg")
    s1_again = get_cloth_segmentation_session("isnet-general-use")

    assert s1 == {"model": "isnet-general-use"}
    assert s2 == {"model": "u2net_cloth_seg"}
    assert s1_again is s1
    assert created == ["isnet-general-use", "u2net_cloth_seg"]


def test_refine_apparel_background_skips_non_apparel(monkeypatch: Any) -> None:
    """No invoca rembg para calzado ni bolsos."""
    monkeypatch.setattr(background_remover, "is_rembg_available", lambda: True)
    import rembg

    mock_remove = MagicMock()
    monkeypatch.setattr(rembg, "remove", mock_remove)

    orig = Image.new("RGB", (64, 64), (255, 255, 255))
    rgba = Image.new("RGBA", (64, 64), (50, 50, 50, 255))

    assert refine_apparel_background(orig, rgba, "footwear") is rgba
    assert refine_apparel_background(orig, rgba, "bag") is rgba
    mock_remove.assert_not_called()


def test_refine_apparel_background_removes_hanger_for_top(monkeypatch: Any) -> None:
    """Elimina la region del colgador manteniendo opaca la prenda."""
    monkeypatch.setattr(background_remover, "is_rembg_available", lambda: True)
    monkeypatch.setattr(
        background_remover, "get_cloth_segmentation_session", lambda *args: MagicMock()
    )

    # Prenda (y=12..60) + colgador arriba (y=2..10), total ~10% extra arriba
    current_rgba = Image.new("RGBA", (64, 64), (0, 0, 0, 0))
    for x in range(28, 36):
        for y in range(2, 12):
            current_rgba.putpixel((x, y), (180, 180, 180, 255))
    for x in range(12, 52):
        for y in range(12, 60):
            current_rgba.putpixel((x, y), (30, 80, 160, 255))

    # u2net_cloth_seg solo conserva la prenda (y=12..60)
    cloth_mask = Image.new("RGBA", (64, 64), (0, 0, 0, 0))
    for x in range(12, 52):
        for y in range(12, 60):
            cloth_mask.putpixel((x, y), (30, 80, 160, 255))

    import rembg

    mock_remove = MagicMock(return_value=cloth_mask)
    monkeypatch.setattr(rembg, "remove", mock_remove)

    orig = Image.new("RGB", (64, 64), (255, 255, 255))
    res = refine_apparel_background(orig, current_rgba, "top")

    assert mock_remove.call_args.kwargs["cc"] == "attire"
    assert res.getpixel((30, 5))[3] == 0
    assert res.getpixel((30, 30))[3] == 255


def test_refine_apparel_background_fallbacks_on_undersegmentation_or_error(
    monkeypatch: Any,
) -> None:
    """Si u2net_cloth_seg recorta demasiado (<45%) o falla, mantiene current_rgba."""
    monkeypatch.setattr(background_remover, "is_rembg_available", lambda: True)
    monkeypatch.setattr(
        background_remover, "get_cloth_segmentation_session", lambda *args: MagicMock()
    )

    current_rgba = Image.new("RGBA", (64, 64), (0, 0, 0, 0))
    for x in range(10, 54):
        for y in range(10, 54):
            current_rgba.putpixel((x, y), (40, 100, 200, 255))

    # Mascara demasiado pequena (< 45% de la original)
    tiny_mask = Image.new("RGBA", (64, 64), (0, 0, 0, 0))
    for x in range(26, 38):
        for y in range(26, 38):
            tiny_mask.putpixel((x, y), (40, 100, 200, 255))

    import rembg

    monkeypatch.setattr(rembg, "remove", MagicMock(return_value=tiny_mask))
    orig = Image.new("RGB", (64, 64), (255, 255, 255))
    assert refine_apparel_background(orig, current_rgba, "top") is current_rgba

    def _boom(*args: Any, **kwargs: Any) -> Any:
        raise RuntimeError("cloth seg error")

    monkeypatch.setattr(rembg, "remove", _boom)
    assert refine_apparel_background(orig, current_rgba, "dress") is current_rgba
