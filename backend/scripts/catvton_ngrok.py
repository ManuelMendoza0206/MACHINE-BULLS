#!/usr/bin/env python3
"""CatVTON server + ngrok tunnel launcher.

Starts CatVTON (`server.py` on port 7861 by default) and exposes it via ngrok,
or opens an ngrok tunnel against an already-running CatVTON port (`--only-tunnel`).

Usage:
  uv run --project backend python backend/scripts/catvton_ngrok.py --catvton-dir /ruta/a/CatVTON
  uv run --project backend python backend/scripts/catvton_ngrok.py --only-tunnel
  uv run --project backend python backend/scripts/catvton_ngrok.py --catvton-dir E:\\MACHINEBULLS\\CatVTON --write-env infra/.env.ngrok.local
"""

from __future__ import annotations

import argparse
import os
import signal
import subprocess
import sys
import time
from collections.abc import Sequence
from pathlib import Path
from typing import Any

import httpx

REPO_ROOT = Path(__file__).resolve().parents[2]
DEFAULT_PORT = 7861
DEFAULT_HOST = "0.0.0.0"
DEFAULT_SERVER_SCRIPT = "server.py"


def resolve_catvton_dir(
    explicit: str | None = None,
    *,
    server_script: str = DEFAULT_SERVER_SCRIPT,
    repo_root: Path = REPO_ROOT,
) -> Path | None:
    """Resolve the CatVTON directory containing `server_script`, or return None if absent."""
    candidates: list[Path] = []
    env_dir = os.getenv("CATVTON_DIR")
    if explicit:
        candidates.append(Path(explicit).expanduser())
    elif env_dir:
        candidates.append(Path(env_dir).expanduser())
    else:
        candidates.extend(
            [
                repo_root / "CatVTON",
                repo_root.parent / "CatVTON",
                Path(r"E:\MACHINEBULLS\CatVTON"),
            ]
        )

    for candidate in candidates:
        if (candidate / server_script).is_file():
            return candidate.resolve()
    return None


def resolve_python_executable(catvton_dir: Path | None, explicit: str | None = None) -> str:
    """Choose the Python interpreter for CatVTON: CLI/env override, local venv, or sys.executable."""
    override = explicit or os.getenv("CATVTON_PYTHON")
    if override:
        return override

    if catvton_dir is not None:
        venv_candidates = [
            catvton_dir / "venv" / "Scripts" / "python.exe",
            catvton_dir / ".venv" / "Scripts" / "python.exe",
            catvton_dir / "venv" / "bin" / "python",
            catvton_dir / ".venv" / "bin" / "python",
        ]
        for py_path in venv_candidates:
            if py_path.is_file():
                return str(py_path)

    return sys.executable


def build_catvton_cmd(python_exe: str, server_script: Path) -> list[str]:
    """Build the command list used to start CatVTON's HTTP inference server."""
    return [python_exe, str(server_script)]


def normalize_public_tryon_url(public_url: str) -> str:
    """Convert an ngrok base URL into the full `/tryon` inference endpoint."""
    base = public_url.strip().rstrip("/")
    if base.endswith("/tryon"):
        return base
    return f"{base}/tryon"


def probe_local_catvton(port: int, timeout_s: float = 1.0) -> bool:
    """Return True if a local CatVTON server on `port` responds with HTTP status < 500."""
    base = f"http://127.0.0.1:{port}"
    try:
        with httpx.Client(timeout=timeout_s) as client:
            for path in ("/health", "/"):
                try:
                    resp = client.get(f"{base}{path}")
                    if resp.status_code < 500:
                        return True
                except (httpx.HTTPError, OSError):
                    continue
    except (httpx.HTTPError, OSError):
        return False
    return False


def wait_for_catvton_health(
    port: int,
    proc: subprocess.Popen[Any] | None = None,
    *,
    timeout_s: float = 120.0,
    poll_interval_s: float = 1.0,
) -> bool:
    """Wait until CatVTON responds locally or `proc` exits unexpectedly."""
    deadline = time.monotonic() + timeout_s
    while time.monotonic() < deadline:
        if proc is not None and proc.poll() is not None:
            return False
        if probe_local_catvton(port, timeout_s=min(1.5, poll_interval_s)):
            return True
        time.sleep(poll_interval_s)
    return False


def upsert_env_file(env_path: Path, updates: dict[str, str]) -> None:
    """Insert or update key=value entries in `env_path` while preserving comments and other keys."""
    env_path.parent.mkdir(parents=True, exist_ok=True)
    lines: list[str] = []
    if env_path.exists():
        lines = env_path.read_text(encoding="utf-8").splitlines()

    remaining = dict(updates)
    new_lines: list[str] = []
    for line in lines:
        stripped = line.strip()
        if not stripped or stripped.startswith("#") or "=" not in line:
            new_lines.append(line)
            continue
        key = line.split("=", 1)[0].strip()
        if key in remaining:
            new_lines.append(f"{key}={remaining.pop(key)}")
        else:
            new_lines.append(line)

    for key, value in remaining.items():
        new_lines.append(f"{key}={value}")

    content = "\n".join(new_lines).rstrip("\n") + "\n"
    env_path.write_text(content, encoding="utf-8")


def parse_args(argv: Sequence[str] | None = None) -> argparse.Namespace:
    """Parse CLI arguments for the CatVTON + ngrok launcher."""
    parser = argparse.ArgumentParser(
        description="Inicia el servidor CatVTON (puerto 7861) y lo expone con ngrok."
    )
    parser.add_argument(
        "--catvton-dir",
        default=None,
        help="Ruta al directorio de CatVTON que contiene server.py (env: CATVTON_DIR).",
    )
    parser.add_argument(
        "--python",
        default=None,
        help="Interprete Python/venv para ejecutar server.py (env: CATVTON_PYTHON).",
    )
    parser.add_argument(
        "--server-script",
        default=DEFAULT_SERVER_SCRIPT,
        help=f"Nombre del script dentro de --catvton-dir (default: {DEFAULT_SERVER_SCRIPT}).",
    )
    parser.add_argument(
        "--host",
        default=os.getenv("CATVTON_HOST", DEFAULT_HOST),
        help=f"Host de escucha para CatVTON (default: {DEFAULT_HOST}).",
    )
    parser.add_argument(
        "--port",
        type=int,
        default=int(os.getenv("CATVTON_PORT", str(DEFAULT_PORT))),
        help=f"Puerto HTTP de CatVTON a exponer (default: {DEFAULT_PORT}).",
    )
    parser.add_argument(
        "--domain",
        default=os.getenv("NGROK_DOMAIN"),
        help="Dominio estatico de ngrok opcional (env: NGROK_DOMAIN).",
    )
    parser.add_argument(
        "--token",
        default=os.getenv("NGROK_AUTHTOKEN"),
        help="Token de ngrok opcional; por defecto usa ~/.config/ngrok/ngrok.yml.",
    )
    parser.add_argument(
        "--only-tunnel",
        action="store_true",
        help="Solo abre el tunel ngrok contra --port (asume que CatVTON ya esta corriendo).",
    )
    parser.add_argument(
        "--no-wait-health",
        action="store_true",
        help="No esperar a que /health responda antes de abrir el tunel ngrok.",
    )
    parser.add_argument(
        "--health-timeout",
        type=float,
        default=120.0,
        help="Segundos maximos esperando a que CatVTON levante /health (default: 120).",
    )
    parser.add_argument(
        "--write-env",
        default=None,
        help="Archivo .env opcional donde escribir VTON_PROVIDER y VTON_HTTP_URL automaticamente.",
    )
    return parser.parse_args(argv)


def _open_ngrok_tunnel(port: int, *, token: str | None, domain: str | None) -> tuple[Any, str]:
    """Initialize pyngrok and open an HTTP tunnel pointing to local `port`."""
    try:
        from pyngrok import conf, ngrok  # type: ignore
    except ImportError as exc:
        raise RuntimeError(
            "pyngrok no esta instalado. Ejecuta: uv sync --project backend"
        ) from exc

    if token:
        conf.get_default().auth_token = token
        print(f"> NGROK_AUTHTOKEN aplicado (len={len(token)})")
    else:
        print("> Usando authtoken global de ~/.config/ngrok/ngrok.yml")

    connect_kwargs: dict[str, Any] = {"addr": port, "proto": "http"}
    if domain:
        connect_kwargs["domain"] = domain

    tunnel = ngrok.connect(**connect_kwargs)
    public_url = getattr(tunnel, "public_url", str(tunnel))
    return ngrok, public_url


def _print_connection_banner(public_url: str, tryon_url: str, port: int, wrote_env: Path | None) -> None:
    """Display the public tunnel URL and copy-paste .env snippets for backend and Docker."""
    print("\n" + "=" * 68)
    print(f"[OK] CatVTON publico en: {public_url}")
    print(f"     Healthcheck:        {public_url.rstrip('/')}/health")
    print(f"     Endpoint /tryon:    {tryon_url}")
    print(f"     Local:              http://127.0.0.1:{port}")
    print("-" * 68)
    print("Pega esto en backend/.env (local) o infra/.env.ngrok.local (Docker):")
    print("  VTON_PROVIDER=catvton")
    print(f"  VTON_HTTP_URL={tryon_url}")
    print("  VTON_HTTP_TIMEOUT_S=300")
    if wrote_env is not None:
        print("-" * 68)
        print(f"[OK] Variables guardadas automaticamente en: {wrote_env}")
    print("=" * 68 + "\n")
    print("Presiona Ctrl+C para cerrar el tunel y detener CatVTON...")


def main(argv: Sequence[str] | None = None) -> int:
    """Entrypoint: optionally start CatVTON, expose port via ngrok, and clean up on exit."""
    args = parse_args(argv)
    catvton_proc: subprocess.Popen[Any] | None = None

    if not args.only_tunnel:
        if probe_local_catvton(args.port):
            print(f"> CatVTON ya esta escuchando en 127.0.0.1:{args.port}; solo se abrira el tunel.")
        else:
            catvton_dir = resolve_catvton_dir(args.catvton_dir, server_script=args.server_script)
            if catvton_dir is None:
                print(
                    f"[ERR] No se encontro '{args.server_script}' en --catvton-dir ni en rutas "
                    f"conocidas, y tampoco hay nada escuchando en el puerto {args.port}.\n"
                    "      Pasa --catvton-dir /ruta/a/CatVTON o inicia server.py antes y usa --only-tunnel.",
                    file=sys.stderr,
                )
                return 1

            python_exe = resolve_python_executable(catvton_dir, args.python)
            server_path = catvton_dir / args.server_script
            cmd = build_catvton_cmd(python_exe, server_path)
            proc_env = os.environ.copy()
            proc_env["HOST"] = args.host
            proc_env["PORT"] = str(args.port)

            print(f"> Iniciando CatVTON: {' '.join(cmd)} (cwd={catvton_dir})")
            catvton_proc = subprocess.Popen(cmd, cwd=str(catvton_dir), env=proc_env)

            if not args.no_wait_health:
                print(f"> Esperando a que CatVTON responda en 127.0.0.1:{args.port} (max {int(args.health_timeout)}s)...")
                if not wait_for_catvton_health(args.port, catvton_proc, timeout_s=args.health_timeout):
                    print("[ERR] CatVTON no respondio a tiempo o salio con error.", file=sys.stderr)
                    if catvton_proc.poll() is None:
                        catvton_proc.terminate()
                    return 1
            print(f"[OK] CatVTON activo (PID={catvton_proc.pid})")

    try:
        ngrok_mod, public_url = _open_ngrok_tunnel(
            args.port,
            token=args.token,
            domain=args.domain,
        )
    except Exception as exc:  # noqa: BLE001 - pyngrok raises custom tunnel exceptions
        print(f"[ERR] No se pudo abrir el tunel ngrok: {exc}", file=sys.stderr)
        if catvton_proc is not None and catvton_proc.poll() is None:
            catvton_proc.terminate()
        return 1

    tryon_url = normalize_public_tryon_url(public_url)
    wrote_env: Path | None = None
    if args.write_env:
        wrote_env = Path(args.write_env)
        upsert_env_file(
            wrote_env,
            {
                "VTON_PROVIDER": "catvton",
                "VTON_HTTP_URL": tryon_url,
                "VTON_HTTP_TIMEOUT_S": "300",
            },
        )

    _print_connection_banner(public_url, tryon_url, args.port, wrote_env)

    def shutdown(_signum: int | None, _frame: Any) -> None:
        print("\n> Cerrando tunel ngrok y CatVTON...")
        try:
            ngrok_mod.disconnect(public_url)
        except Exception as exc:  # noqa: BLE001
            print(f"[WARN] No se pudo desconectar ngrok: {exc}", file=sys.stderr)
        try:
            ngrok_mod.kill()
        except Exception as exc:  # noqa: BLE001
            print(f"[WARN] ngrok.kill() fallo: {exc}", file=sys.stderr)
        if catvton_proc is not None and catvton_proc.poll() is None:
            catvton_proc.terminate()
            try:
                catvton_proc.wait(timeout=5)
            except subprocess.TimeoutExpired:
                catvton_proc.kill()
        raise SystemExit(0)

    signal.signal(signal.SIGINT, shutdown)
    signal.signal(signal.SIGTERM, shutdown)

    try:
        if catvton_proc is not None:
            catvton_proc.wait()
        else:
            while True:
                time.sleep(1)
    except KeyboardInterrupt:
        shutdown(None, None)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
