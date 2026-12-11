"""Tests del proveedor VTON: Replicate (payload, sin red) y mock (composicion).

`ReplicateVtonProvider.try_on` hace HTTP real; aca se stubbea `httpx.Client`
para verificar el payload que sale (version fijada, data-URIs, Prefer: wait)
sin tocar la nube. El mock se prueba de verdad porque corre local.
"""

from __future__ import annotations

import base64
import json
from typing import Any, Self
from unittest.mock import MagicMock, patch

import pytest
from PIL import Image

from services.vton.provider import (
    IDM_VTON_VERSION,
    HttpVtonProvider,
    MockVtonProvider,
    ReplicateVtonProvider,
    _first_output_url,
    build_provider,
)


def _jpg(color: tuple[int, int, int] = (10, 20, 30)) -> bytes:
    img = Image.new("RGB", (32, 32), color)
    import io

    buf = io.BytesIO()
    img.save(buf, format="JPEG")
    return buf.getvalue()


class _FakeResponse:
    def __init__(self, payload: dict, status_code: int = 200, content: bytes | None = None) -> None:
        self._payload = payload
        self.status_code = status_code
        # `content` permite simular la descarga binaria del output (bytes de
        # imagen reales); por defecto es el JSON del payload.
        self.content = content if content is not None else json.dumps(payload).encode()

    def json(self) -> dict:
        return self._payload

    def raise_for_status(self) -> None:
        if self.status_code >= 400:
            raise RuntimeError(f"HTTP {self.status_code}")


class _FakeClient:
    """Captura la ultima peticion POST y devuelve la prediccion succeeded."""

    def __init__(
        self,
        result_url: str = "https://replicate.delivery/x.jpg",
        image_bytes: bytes | None = None,
    ) -> None:
        self.last_post: dict[str, Any] | None = None
        self._result_url = result_url
        self._image_bytes = image_bytes

    def __enter__(self) -> Self:
        return self

    def __exit__(self, *args: object) -> None:
        return None

    def post(self, url: str, json: dict, headers: dict) -> _FakeResponse:
        self.last_post = {"url": url, "json": json, "headers": headers}
        return _FakeResponse(
            {
                "status": "succeeded",
                "output": self._result_url,
                "urls": {"get": "https://api.replicate.com/v1/predictions/abc"},
            }
        )

    def get(self, url: str, headers: dict | None = None) -> _FakeResponse:
        if url.startswith("https://replicate.delivery"):
            # Descarga del output: bytes de imagen reales (no JSON basura),
            # para que el test pueda afirmar el contenido devuelto.
            return _FakeResponse({}, content=self._image_bytes or b"")
        return _FakeResponse({"status": "succeeded", "output": self._result_url})


def test_replicate_payload_correcto(monkeypatch: pytest.MonkeyPatch) -> None:
    """Version fijada, inputs con data-URI y Prefer: wait (para respuesta sincrona)."""
    resultado = _jpg((77, 88, 99))
    fake = _FakeClient(image_bytes=resultado)
    monkeypatch.setattr("services.vton.provider.httpx.Client", lambda **kw: fake)

    p = ReplicateVtonProvider(api_token="tok-abc")
    out = p.try_on(
        human_image=_jpg(),
        garment_image=_jpg((200, 0, 0)),
        garment_description="a red t-shirt",
        category="upper",
    )
    # El retorno es EXACTAMENTE lo descargado del output (antes el fake
    # devolvia bytes arbitrarios y `assert out` pasaba con cualquiera).
    assert out == resultado
    assert out.startswith(b"\xff\xd8")  # es JPEG de verdad

    assert fake.last_post is not None
    body = fake.last_post["json"]
    assert body["version"] == IDM_VTON_VERSION
    entrada = body["input"]
    assert entrada["category"] == "upper"
    assert entrada["garment_des"] == "a red t-shirt"
    assert entrada["garm_img"].startswith("data:image/jpeg;base64,")
    assert entrada["human_img"].startswith("data:image/jpeg;base64,")
    # Los data-URIs decodifican a bytes validos.
    dec = base64.b64decode(entrada["garm_img"].split(",", 1)[1])
    assert dec.startswith(b"\xff\xd8")  # magic JPEG
    # Authorization y Prefer.
    assert fake.last_post["headers"]["Authorization"] == "Bearer tok-abc"
    assert fake.last_post["headers"]["Prefer"] == "wait=60"


def test_replicate_rechaza_categoria_no_soportada() -> None:
    """IDM-VTON solo acepta upper/lower/dresses; footwear/bag deben fallar claro."""
    p = ReplicateVtonProvider(api_token="tok")
    with pytest.raises(ValueError, match="no soportada"):
        p.try_on(
            human_image=_jpg(),
            garment_image=_jpg(),
            garment_description="shoes",
            category="footwear",
        )


def test_replicate_poll_hasta_succeeded(monkeypatch: pytest.MonkeyPatch) -> None:
    """Si `Prefer: wait` no alcanza (status processing), hace polling hasta succeeded."""
    resultado = _jpg((5, 5, 5))

    class _PollingClient(_FakeClient):
        def post(self, url: str, json: dict, headers: dict) -> _FakeResponse:
            self.last_post = {"url": url, "json": json, "headers": headers}
            return _FakeResponse(
                {
                    "status": "processing",
                    "urls": {"get": "https://api.replicate.com/v1/predictions/abc"},
                }
            )

        # get(): la URL de polling devuelve succeeded (clase base) y la
        # descarga de `replicate.delivery` devuelve `image_bytes`.

    fake = _PollingClient(image_bytes=resultado)
    monkeypatch.setattr("services.vton.provider.httpx.Client", lambda **kw: fake)

    p = ReplicateVtonProvider(api_token="tok")
    # Sin dormir los 2s reales del polling.
    with patch("time.sleep"):
        out = p.try_on(_jpg(), _jpg(), "a shirt", "upper")
    assert out == resultado
    assert fake.last_post is not None


def test_mock_composicion_devuelve_jpeg() -> None:
    """El mock pega la prenda sobre la persona y devuelve JPEG valido."""
    out = MockVtonProvider().try_on(
        human_image=_jpg((200, 180, 160)),
        garment_image=_jpg((30, 60, 200)),
        garment_description="a blue shirt",
        category="upper",
    )
    assert out.startswith(b"\xff\xd8")
    img = Image.open(__import__("io").BytesIO(out))
    assert img.size == (32, 32)


def test_first_output_url_formas() -> None:
    """El output de Replicate puede ser str, list o dict."""
    assert _first_output_url("https://a/x.jpg") == "https://a/x.jpg"
    assert _first_output_url(["https://a/x.jpg"]) == "https://a/x.jpg"
    assert _first_output_url({"image": "https://a/x.jpg"}) == "https://a/x.jpg"
    assert _first_output_url({"status": "empty"}) is None  # dict sin URL util
    assert _first_output_url([]) is None
    assert _first_output_url(None) is None


# --- HttpVtonProvider (VM propia) -------------------------------------------


class _FakeHttpResponse:
    def __init__(self, content: bytes, content_type: str = "image/jpeg") -> None:
        self.content = content
        self.headers = {"content-type": content_type}
        self.status_code = 200

    def raise_for_status(self) -> None:
        if self.status_code >= 400:
            raise RuntimeError(f"HTTP {self.status_code}")

    def json(self) -> dict:
        import json as _json

        return _json.loads(self.content)


class _FakeHttpSession:
    def __init__(self, response: _FakeHttpResponse) -> None:
        self.last: dict[str, Any] | None = None
        self._response = response

    def __enter__(self) -> Self:
        return self

    def __exit__(self, *args: object) -> None:
        return None

    def post(self, url: str, json: dict, headers: dict) -> _FakeHttpResponse:
        self.last = {"url": url, "json": json, "headers": headers}
        return self._response


def test_http_provider_devuelve_imagen_cruda(monkeypatch: pytest.MonkeyPatch) -> None:
    """La VM puede devolver bytes de imagen directos (Content-Type: image/*)."""
    resultado = _jpg((9, 9, 9))
    fake = _FakeHttpSession(_FakeHttpResponse(resultado, "image/jpeg"))
    monkeypatch.setattr("services.vton.provider.httpx.Client", lambda **kw: fake)

    p = HttpVtonProvider("http://vm-interna:8000/vton")
    out = p.try_on(
        human_image=_jpg(),
        garment_image=_jpg((200, 0, 0)),
        garment_description="a red t-shirt",
        category="upper",
    )
    assert out == resultado
    assert fake.last is not None
    assert fake.last["url"] == "http://vm-interna:8000/vton"
    assert fake.last["json"]["category"] == "upper"
    assert fake.last["json"]["garm_img"].startswith("data:image/jpeg;base64,")


def test_http_provider_json_con_output(monkeypatch: pytest.MonkeyPatch) -> None:
    """Acepta la alternativa JSON: {"output": "<url>"}."""
    import json as _json

    resultado = _jpg((7, 7, 7))
    resp_json = _FakeHttpResponse(
        _json.dumps({"output": "https://cdn.vm/result.jpg"}).encode(), "application/json"
    )
    delivered = False

    class _Session(_FakeHttpSession):
        def get(self, url: str, headers: dict | None = None) -> _FakeHttpResponse:
            nonlocal delivered
            delivered = True
            return _FakeHttpResponse(resultado, "image/jpeg")

    fake = _Session(resp_json)
    monkeypatch.setattr("services.vton.provider.httpx.Client", lambda **kw: fake)

    p = HttpVtonProvider("http://vm:8000/vton", api_token="sec")
    out = p.try_on(_jpg(), _jpg(), "x", "lower")
    assert out == resultado
    assert delivered  # bajo la URL del output
    assert fake.last is not None
    assert fake.last["headers"]["Authorization"] == "Bearer sec"


def test_http_provider_json_con_output_data_uri(monkeypatch: pytest.MonkeyPatch) -> None:
    """La VM puede embeber el resultado como data-URI en el JSON (sin descarga)."""
    payload = b"decoded-bytes"
    b64_payload = base64.b64encode(payload).decode("ascii")
    resp_json = _FakeHttpResponse(
        json.dumps({"output": f"data:image/png;base64,{b64_payload}"}).encode(),
        "application/json",
    )
    fake = _FakeHttpSession(resp_json)
    monkeypatch.setattr("services.vton.provider.httpx.Client", lambda **kw: fake)

    p = HttpVtonProvider("http://vm:8000/vton")
    out = p.try_on(_jpg(), _jpg(), "x", "upper")
    assert out == payload


def test_http_provider_rechaza_footwear() -> None:
    p = HttpVtonProvider("http://vm:8000/vton")
    with pytest.raises(ValueError, match="no soportada"):
        p.try_on(_jpg(), _jpg(), "shoes", "footwear")


def test_build_provider_seleccion(monkeypatch: pytest.MonkeyPatch) -> None:
    """Orden de prioridad: mock explicito > http explicito > auto(http>replicate>catvton)."""
    import dataclasses

    from config import settings as base

    monkeypatch.setattr("services.vton.provider.is_catvton_server_reachable", lambda url: False)
    actual = base

    def _set(**kwargs: Any) -> None:
        """settings es frozen: se reemplaza el objeto en el modulo del provider."""
        nonlocal actual
        actual = dataclasses.replace(actual, **kwargs)
        monkeypatch.setattr("services.vton.provider.settings", actual)

    # mock explicito gana aunque haya token y url
    _set(vton_provider="mock", vton_http_url="http://vm/v", replicate_api_token="tok")
    assert build_provider().name == "mock"

    # http explicito
    _set(vton_provider="http")
    assert build_provider().name == "http"

    # auto con URL -> http (VM propia antes que Replicate)
    _set(vton_provider="auto")
    assert build_provider().name == "http"

    # auto sin URL pero con token -> replicate
    _set(vton_http_url=None)
    assert build_provider().name == "replicate"

    # auto sin nada -> http (CatVTON GPU por defecto, sin fallback a mock en runtime)
    _set(replicate_api_token=None)
    assert build_provider().name == "http"


@pytest.mark.parametrize(
    ("overrides", "error_match"),
    [
        # http explicito sin endpoint: error claro, no un provider roto.
        ({"vton_provider": "http", "vton_http_url": ""}, "falta VTON_HTTP_URL"),
        # replicate explicito sin token: error claro.
        (
            {"vton_provider": "replicate", "replicate_api_token": ""},
            "falta REPLICATE_API_TOKEN",
        ),
    ],
    ids=["http-sin-url", "replicate-sin-token"],
)
def test_build_provider_config_incompleta_da_error(
    overrides: dict[str, Any], error_match: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Config declarada incompleta falla en build, no al primer try-on."""
    import dataclasses

    from config import settings as base

    actual = dataclasses.replace(base, **overrides)
    monkeypatch.setattr("services.vton.provider.settings", actual)

    with pytest.raises(RuntimeError, match=error_match):
        build_provider()


def test_http_provider_reenvia_mask_type_al_payload(monkeypatch: pytest.MonkeyPatch) -> None:
    """La extension multicapa viaja en el JSON si el caller la provee."""
    fake = _FakeHttpSession(_FakeHttpResponse(_jpg((1, 2, 3)), "image/jpeg"))
    monkeypatch.setattr("services.vton.provider.httpx.Client", lambda **kw: fake)

    p = HttpVtonProvider("http://127.0.0.1:7861/tryon")
    p.try_on(_jpg(), _jpg(), "a red t-shirt", "upper", mask_type="inner")

    assert fake.last is not None
    assert fake.last["json"]["mask_type"] == "inner"


def test_http_provider_sin_mask_no_envia_la_clave(monkeypatch: pytest.MonkeyPatch) -> None:
    """Callers viejos (outfit de una capa) no ensucian el payload."""
    fake = _FakeHttpSession(_FakeHttpResponse(_jpg((1, 2, 3)), "image/jpeg"))
    monkeypatch.setattr("services.vton.provider.httpx.Client", lambda **kw: fake)

    HttpVtonProvider("http://vm:8000/vton").try_on(_jpg(), _jpg(), "x", "lower")

    assert fake.last is not None
    assert "mask_type" not in fake.last["json"]


def test_build_provider_catvton_apunta_a_http(monkeypatch: pytest.MonkeyPatch) -> None:
    """VTON_PROVIDER=catvton == HttpVtonProvider contra VTON_HTTP_URL del server."""
    import dataclasses

    from config import settings as base

    actual = dataclasses.replace(
        base, vton_provider="catvton", vton_http_url="http://127.0.0.1:7861/tryon"
    )
    monkeypatch.setattr("services.vton.provider.settings", actual)

    provider = build_provider()
    assert provider.name == "http"


def test_resolve_catvton_url_defaults(monkeypatch: pytest.MonkeyPatch) -> None:
    """Verifica resolucion automatica de URL local vs contenedor Docker."""
    from services.vton import provider
    from services.vton.provider import resolve_catvton_url

    # Fuera de docker -> 127.0.0.1:7861/tryon
    monkeypatch.setattr(provider, "is_running_in_docker", lambda: False)
    assert resolve_catvton_url() == "http://127.0.0.1:7861/tryon"
    assert resolve_catvton_url(None) == "http://127.0.0.1:7861/tryon"
    assert resolve_catvton_url("") == "http://127.0.0.1:7861/tryon"

    # En docker -> host.docker.internal:7861/tryon
    monkeypatch.setattr(provider, "is_running_in_docker", lambda: True)
    assert resolve_catvton_url() == "http://host.docker.internal:7861/tryon"

    # URL base sin /tryon se normaliza agregando /tryon
    assert resolve_catvton_url("http://127.0.0.1:7861") == "http://127.0.0.1:7861/tryon"
    assert resolve_catvton_url("http://localhost:7861/") == "http://localhost:7861/tryon"
    assert resolve_catvton_url("http://my-gpu:7861/custom") == "http://my-gpu:7861/custom"


def test_is_catvton_server_reachable_paths() -> None:
    """Reachability: URL invalida, server arriba y server caido."""
    from services.vton import provider as vton_provider

    assert vton_provider.is_catvton_server_reachable("not-a-url") is False

    ok_client = MagicMock()
    ok_client.get.return_value = MagicMock(status_code=200)
    ok_cm = MagicMock()
    ok_cm.__enter__.return_value = ok_client
    ok_cm.__exit__.return_value = False
    with patch("services.vton.provider.httpx.Client", return_value=ok_cm):
        assert vton_provider.is_catvton_server_reachable("http://127.0.0.1:7861/tryon") is True

    import httpx as _httpx

    err_client = MagicMock()
    err_client.get.side_effect = _httpx.ConnectError("refused")
    err_cm = MagicMock()
    err_cm.__enter__.return_value = err_client
    err_cm.__exit__.return_value = False
    with patch("services.vton.provider.httpx.Client", return_value=err_cm):
        assert vton_provider.is_catvton_server_reachable("http://127.0.0.1:7861/tryon") is False


def test_build_provider_catvton_sin_url_resuelve_default(monkeypatch: pytest.MonkeyPatch) -> None:
    """Si VTON_PROVIDER=catvton y no hay VTON_HTTP_URL, no rompe y resuelve por defecto."""
    import dataclasses

    from config import settings as base

    actual = dataclasses.replace(base, vton_provider="catvton", vton_http_url=None)
    monkeypatch.setattr("services.vton.provider.settings", actual)

    p = build_provider()
    assert p.name == "http"
    assert isinstance(p, HttpVtonProvider)
    assert "7861/tryon" in p._endpoint


def test_build_provider_auto_detecta_catvton_server(monkeypatch: pytest.MonkeyPatch) -> None:
    """En modo auto sin URL configurada, si el server local 7861 responde, lo usa prioritariamente."""
    import dataclasses

    from config import settings as base
    from services.vton import provider

    actual = dataclasses.replace(
        base, vton_provider="auto", vton_http_url=None, replicate_api_token="tok-replicate"
    )
    monkeypatch.setattr("services.vton.provider.settings", actual)
    monkeypatch.setattr(provider, "is_catvton_server_reachable", lambda url: True)

    p = build_provider()
    assert p.name == "http"
    assert "7861/tryon" in p._endpoint


def test_http_provider_connect_error_mensaje_claro(monkeypatch: pytest.MonkeyPatch) -> None:
    """Si falla la conexion al puerto 7861, lanza mensaje explicativo sobre server.py."""
    import httpx

    def _mock_post(*args: Any, **kwargs: Any) -> Any:
        raise httpx.ConnectError("Connection refused")

    monkeypatch.setattr(httpx.Client, "post", _mock_post)

    p = HttpVtonProvider("http://127.0.0.1:7861/tryon")
    with pytest.raises(RuntimeError) as excinfo:
        p.try_on(_jpg(), _jpg(), "shirt", "upper")
    # Ambas partes del mensaje accionable: que falta el server y donde mirar.
    assert "No se pudo conectar" in str(excinfo.value)
    assert "server.py" in str(excinfo.value)


def test_http_provider_ngrok_offline_no_reintenta(monkeypatch: pytest.MonkeyPatch) -> None:
    """Un tunel ngrok caido (404 HTML) falla rapido como NonRetryableVtonError."""
    import httpx

    from services.vton.circuit_breaker import retry_with_backoff
    from services.vton.provider import NonRetryableVtonError

    req = httpx.Request("POST", "https://ejemplo-test.ngrok-free.dev/tryon")
    resp = httpx.Response(
        404,
        request=req,
        headers={"content-type": "text/html"},
        text="<html><body>ERR_NGROK_3200</body></html>",
    )
    calls = 0

    def _mock_post(*args: Any, **kwargs: Any) -> Any:
        nonlocal calls
        calls += 1
        return resp

    monkeypatch.setattr(httpx.Client, "post", _mock_post)
    p = HttpVtonProvider("https://ejemplo-test.ngrok-free.dev/tryon")

    with pytest.raises(NonRetryableVtonError) as excinfo:
        retry_with_backoff(
            lambda: p.try_on(_jpg(), _jpg(), "shirt", "upper"),
            max_retries=3,
            sleep_fn=lambda _: None,
        )
    assert calls == 1
    assert "ngrok" in str(excinfo.value).lower()
    assert "404" in str(excinfo.value)


