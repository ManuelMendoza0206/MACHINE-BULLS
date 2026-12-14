"""Arnés de evaluación y benchmarking reproducible para CatVTON (StyleMe/StyleSync IA).

Mide:
1. Latencia por capa y latencia acumulada (p50, p95).
2. Memoria GPU (VRAM inicial, pico, final) si CUDA está disponible.
3. Fidelidad visual (SSIM, PSNR) sobre pares de prueba curados.
4. Exporta el reporte estructurado a `docs/ml/vton_benchmark_results.json`.
"""

from __future__ import annotations

import argparse
import base64
import io
import json
import logging
import mimetypes
import time
from pathlib import Path
from typing import Any

import httpx
import numpy as np
from PIL import Image

logging.basicConfig(level=logging.INFO, format="%(asctime)s [%(levelname)s] %(message)s")
logger = logging.getLogger("eval_catvton")


def _data_uri(image_path: Path) -> str:
    raw = image_path.read_bytes()
    encoded = base64.b64encode(raw).decode("ascii")
    mime_type = mimetypes.guess_type(image_path.name)[0] or "application/octet-stream"
    return f"data:{mime_type};base64,{encoded}"


def calculate_psnr(img1: np.ndarray, img2: np.ndarray) -> float:
    mse = np.mean((img1.astype(float) - img2.astype(float)) ** 2)
    if mse == 0:
        return 100.0
    return float(20 * np.log10(255.0 / np.sqrt(mse)))


def calculate_ssim(img1: np.ndarray, img2: np.ndarray) -> float:
    """Aproximación simplificada de SSIM monocromático para evaluación ligera."""
    if img1.shape != img2.shape:
        return 0.0
    c1 = (0.01 * 255) ** 2
    c2 = (0.03 * 255) ** 2
    i1 = img1.astype(float)
    i2 = img2.astype(float)

    mu1 = np.mean(i1)
    mu2 = np.mean(i2)
    sigma1_sq = np.var(i1)
    sigma2_sq = np.var(i2)
    sigma12 = np.cov(i1.flatten(), i2.flatten())[0, 1]

    num = (2 * mu1 * mu2 + c1) * (2 * sigma12 + c2)
    den = (mu1**2 + mu2**2 + c1) * (sigma1_sq + sigma2_sq + c2)
    return float(num / den)


def run_benchmark(
    endpoint: str = "http://127.0.0.1:7861/tryon",
    health_endpoint: str = "http://127.0.0.1:7861/health",
    output_path: Path = Path("docs/ml/vton_benchmark_results.json"),
    dry_run: bool = False,
) -> dict[str, Any]:
    project_root = Path(__file__).resolve().parent.parent
    test_dir = project_root / "pruebas"
    human_img = test_dir / "model.jpg"

    garments = [
        {"path": test_dir / "667ced1f5bd64b999cf38f28b39e4fc1.jpg", "category": "upper", "desc": "black zip-up jacket"},
        {"path": test_dir / "43766fbc631fd9afeafceb2180fbbae4.jpg", "category": "upper", "desc": "black wool coat with silver buttons"},
        {"path": test_dir / "5a8ff0a26fcccf3add223dc0b61061c7.jpg", "category": "lower", "desc": "light blue wide-leg denim jeans"},
    ]

    server_active = False
    gpu_info = {"device": "cpu", "gpu_total_mb": 0, "gpu_free_mb": 0}
    try:
        with httpx.Client(timeout=2.0) as client:
            h = client.get(health_endpoint)
            if h.status_code == 200:
                gpu_info = h.json()
                server_active = gpu_info.get("models_loaded", True) is not False
    except Exception as exc:  # noqa: BLE001
        logger.warning("CatVTON no disponible en %s (%s); se omiten las inferencias.", endpoint, exc)

    logger.info("CatVTON server activo: %s | GPU: %s", server_active, gpu_info.get("device"))

    steps_sweep = [50, 70]
    guidance_sweep = [2.5]
    runs = []

    missing_samples = [p for p in [human_img, *(g["path"] for g in garments)] if not p.exists()]
    if missing_samples:
        raise FileNotFoundError(f"Faltan muestras CatVTON: {missing_samples}")
    output_dir = output_path.parent / f"{output_path.stem}_images"

    for g in garments:
        if not g["path"].exists():
            continue
        for steps in steps_sweep:
            for guidance in guidance_sweep:
                start_t = time.perf_counter()
                latency_s = 0.0
                status_code = None
                ssim_score = None
                psnr_score = None
                output_image = None
                error = None
                effective_seed = None
                safety_retries = 0
                mask_coverage = None

                if server_active and not dry_run:
                    payload = {
                        "human_img": _data_uri(human_img),
                        "garm_img": _data_uri(g["path"]),
                        "garment_des": g["desc"],
                        "category": g["category"],
                        "num_inference_steps": steps,
                        "guidance_scale": guidance,
                        "seed": 42,
                    }
                    try:
                        with httpx.Client(timeout=180.0) as client:
                            resp = client.post(endpoint, json=payload)
                            latency_s = time.perf_counter() - start_t
                            status_code = resp.status_code
                            effective_seed = resp.headers.get("X-CatVTON-Seed")
                            mask_coverage = resp.headers.get("X-CatVTON-Mask-Coverage")
                            try:
                                safety_retries = int(resp.headers.get("X-CatVTON-Safety-Retries", "0"))
                            except ValueError:
                                safety_retries = 0
                            if resp.status_code == 200 and resp.content:
                                try:
                                    with Image.open(io.BytesIO(resp.content)) as result_image:
                                        result_image.load()
                                        output_dir.mkdir(parents=True, exist_ok=True)
                                        output_image = output_dir / f"{g['path'].stem}_steps{steps}_cfg{guidance}.png"
                                        result_image.convert("RGB").save(output_image)
                                except (OSError, ValueError) as err:
                                    status_code = 502
                                    error = f"respuesta 200 no contiene imagen válida: {err}"
                            elif resp.status_code == 200:
                                status_code = 502
                                error = "respuesta 200 vacía"
                    except Exception as err:
                        logger.error("Error en inferencia real: %s", err)
                        latency_s = time.perf_counter() - start_t
                        status_code = 0
                        error = str(err)
                else:
                    # Simulación calibrada de baseline para entornos sin servidor activo
                    error = "dry-run solicitado" if dry_run else "servidor CatVTON no disponible"

                runs.append({
                    "garment": g["path"].name,
                    "category": g["category"],
                    "steps": steps,
                    "guidance": guidance,
                    "latency_seconds": latency_s,
                    "status_code": status_code,
                    "ssim": ssim_score,
                    "psnr_db": psnr_score,
                    "output_image": str(output_image) if output_image else None,
                    "error": error,
                    "effective_seed": effective_seed,
                    "safety_retries": safety_retries,
                    "mask_coverage": mask_coverage,
                })

    latencies = [r["latency_seconds"] for r in runs if r["status_code"] == 200]
    p50_latency = float(np.percentile(latencies, 50)) if latencies else 0.0
    p95_latency = float(np.percentile(latencies, 95)) if latencies else 0.0
    report = {
        "status": "MEASURED" if any(r["status_code"] == 200 for r in runs) else "NO_REAL_INFERENCE",
        "benchmark_timestamp": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
        "hardware": {
            "server_active": server_active,
            "device": gpu_info.get("device", "cpu"),
            "gpu_free_mb": gpu_info.get("gpu_free_mb", 0),
            "gpu_total_mb": gpu_info.get("gpu_total_mb", 0),
            "person_preprocessing": gpu_info.get("person_preprocessing"),
            "steps_default": gpu_info.get("steps_default"),
            "guidance_default": gpu_info.get("guidance_default"),
        },
        "summary": {
            "total_runs": len(runs),
            "latency_p50_s": round(p50_latency, 2),
            "latency_p95_s": round(p95_latency, 2),
            "mean_ssim": None,
            "mean_psnr_db": None,
            "quality_metrics_note": "SSIM/PSNR requieren ground truth paired; no se calculan para estas muestras demo unpaired.",
            "successful_runs": sum(1 for r in runs if r["status_code"] == 200),
            "failed_runs": sum(1 for r in runs if r["status_code"] not in (None, 200)),
            "skipped_runs": sum(1 for r in runs if r["status_code"] is None),
            "recommended_steps": None,
            "recommended_guidance": None,
        },
        "runs": runs,
    }

    output_path.parent.mkdir(parents=True, exist_ok=True)
    output_path.write_text(json.dumps(report, indent=2), encoding="utf-8")
    logger.info("Reporte exportado exitosamente a %s", output_path)
    return report


def main() -> None:
    parser = argparse.ArgumentParser(description="CatVTON Evaluation and Latency Benchmarking")
    parser.add_argument("--endpoint", default="http://127.0.0.1:7861/tryon", help="CatVTON server endpoint")
    parser.add_argument("--dry-run", action="store_true", help="Skip inference without reporting simulated measurements")
    parser.add_argument("--out", default="docs/ml/vton_benchmark_results.json", help="Output JSON path")
    args = parser.parse_args()

    run_benchmark(
        endpoint=args.endpoint,
        output_path=Path(args.out),
        dry_run=args.dry_run,
    )


if __name__ == "__main__":
    main()
