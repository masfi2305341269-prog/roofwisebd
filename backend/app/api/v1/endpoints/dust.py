import os
import shutil
from pathlib import Path
from typing import Optional
from urllib.parse import urlsplit, urlunsplit
from fastapi import APIRouter, UploadFile, File, Form, HTTPException, status
from app.core.config import settings
from app.core.image_utils import (
    DISALLOWED_NON_IMAGE_EXTENSIONS,
    MAX_UPLOAD_BYTES,
    has_disallowed_magic,
    supported_formats_description,
)
from app.schemas.dust import DustPredictionResponse, DustReadinessResponse
from app.services.dust_rules_store import record_dust_inspection
from app.services.dust_service import enrich_dust_response_with_rules

router = APIRouter()

TRANSIENT_PROXY_STATUSES = {502, 503, 504}


def _build_dust_predict_url(configured_url: str) -> str:
    parts = urlsplit(configured_url.strip())
    path = parts.path.rstrip("/")
    if not path.endswith("/dust/predict"):
        path = f"{path}/dust/predict" if path.endswith("/api/v1") else f"{path}/api/v1/dust/predict"
    return urlunsplit((parts.scheme, parts.netloc, path, "", ""))


def _build_dust_health_url(configured_url: str) -> str:
    parts = urlsplit(configured_url.strip())
    path = parts.path.rstrip("/")
    if path.endswith("/api/v1/dust/predict"):
        path = f"{path[:-len('/dust/predict')]}/health"
    elif path.endswith("/dust/predict"):
        path = f"{path[:-len('/dust/predict')]}/health"
    elif path.endswith("/api/v1"):
        path = f"{path}/health"
    else:
        path = f"{path}/api/v1/health"
    return urlunsplit((parts.scheme, parts.netloc, path, "", ""))


def _is_html_payload(text: str) -> bool:
    sample = (text or "").lstrip().lower()
    return sample.startswith("<!doctype") or sample.startswith("<html") or "<html" in sample[:256]


def _extract_safe_upstream_error(resp) -> str:
    """Never pass raw Render HTML error pages back to browser clients."""
    if resp.status_code in TRANSIENT_PROXY_STATUSES or _is_html_payload(resp.text):
        return "AI Engine Temporarily Unavailable. The inspection service is starting up or busy. Please retry your analysis."
    try:
        payload = resp.json()
        detail = payload.get("detail") or payload.get("message")
        if isinstance(detail, str) and detail.strip() and not _is_html_payload(detail):
            return detail.strip()
    except Exception:
        pass
    if resp.status_code in (401, 403):
        return "AI Engine Temporarily Unavailable due to gateway authorization failure. Please retry shortly."
    return f"Dust inspection request failed (HTTP {resp.status_code}). Please retry your analysis."


@router.get("/dust/readiness", response_model=DustReadinessResponse, summary="Check Dust AI Microservice Readiness")
async def check_dust_readiness():
    """
    Lightweight readiness endpoint called by the frontend to wake up both Core
    and Dust Render services automatically and report which layer is pending or failed
    without exposing internal secrets or raw HTML error pages.
    """
    if settings.DUST_SERVICE_URL:
        if settings.ENVIRONMENT == "production" and not settings.INTERNAL_GATEWAY_SECRET:
            return DustReadinessResponse(
                status="unavailable",
                service="roofwise-core-api",
                ml2_loaded=False,
                core_ready=True,
                dust_reachable=False,
                failed_service="auth",
                message="Core API online, but INTERNAL_GATEWAY_SECRET is missing for Dust service authentication.",
            )

        import httpx
        health_url = _build_dust_health_url(settings.DUST_SERVICE_URL)
        timeout = httpx.Timeout(connect=10.0, read=12.0, write=10.0, pool=10.0)
        try:
            async with httpx.AsyncClient(timeout=timeout, follow_redirects=False) as client:
                resp = await client.get(health_url)
            if resp.status_code == 200 and not _is_html_payload(resp.text):
                data = resp.json()
                ml2_ready = bool(data.get("ml2_loaded"))
                svc_name = str(data.get("service") or "roofwise-dust-api")
                if ml2_ready:
                    return DustReadinessResponse(
                        status="ready",
                        service=svc_name,
                        ml2_loaded=True,
                        core_ready=True,
                        dust_reachable=True,
                        failed_service=None,
                        message="Core API and Dust ML2 engine are loaded and ready.",
                    )
                return DustReadinessResponse(
                    status="starting",
                    service=svc_name,
                    ml2_loaded=False,
                    core_ready=True,
                    dust_reachable=True,
                    failed_service="ml2",
                    message="Core API and Dust service are online, waiting for ML2 models to load (ml2_loaded=false).",
                )
            if resp.status_code in TRANSIENT_PROXY_STATUSES or _is_html_payload(resp.text):
                return DustReadinessResponse(
                    status="starting",
                    service="roofwise-dust-api",
                    ml2_loaded=False,
                    core_ready=True,
                    dust_reachable=False,
                    failed_service="dust",
                    message=f"Core API online; Dust microservice is waking up (upstream HTTP {resp.status_code}).",
                )
            if resp.status_code in (401, 403):
                return DustReadinessResponse(
                    status="unavailable",
                    service="roofwise-dust-api",
                    ml2_loaded=False,
                    core_ready=True,
                    dust_reachable=True,
                    failed_service="auth",
                    message=f"Core API online, but Dust microservice rejected gateway auth (HTTP {resp.status_code}).",
                )
            return DustReadinessResponse(
                status="unavailable",
                service="roofwise-dust-api",
                ml2_loaded=False,
                core_ready=True,
                dust_reachable=False,
                failed_service="dust",
                message=f"Core API online, but Dust microservice health check returned HTTP {resp.status_code}.",
            )
        except (httpx.RequestError, ValueError):
            # Connection refused / timeout while Render Free cold-starts Dust container
            return DustReadinessResponse(
                status="starting",
                service="roofwise-dust-api",
                ml2_loaded=False,
                core_ready=True,
                dust_reachable=False,
                failed_service="dust",
                message="Core API online; waiting for Dust microservice to start and respond.",
            )

    # Local / monolithic fallback when DUST_SERVICE_URL is not configured
    from app.core import ml_models
    gate, soiling = ml_models.get_ml2_models()
    if gate is not None and soiling is not None:
        return DustReadinessResponse(
            status="ready",
            service="roofwise-dust-api",
            ml2_loaded=True,
            core_ready=True,
            dust_reachable=True,
            failed_service=None,
            message="Core API and local ML2 engine are loaded and ready.",
        )
    return DustReadinessResponse(
        status="unavailable",
        service="roofwise-dust-api",
        ml2_loaded=False,
        core_ready=True,
        dust_reachable=True,
        failed_service="ml2",
        message="Core API online in standalone mode, but local ML2 model weights are not loaded (ml2_loaded=false).",
    )


def _record_dust_result(result: DustPredictionResponse) -> None:
    energy_summary = None
    if isinstance(result.estimated_energy_loss, dict):
        energy_summary = result.estimated_energy_loss.get("summary")
    notes = result.uncertainty_reason or ("; ".join(result.quality_warnings) if result.quality_warnings else None)
    record_dust_inspection(
        filename=result.filename,
        is_solar_panel=result.is_solar_panel,
        gatekeeper_confidence=result.gatekeeper_confidence,
        dust_level=result.dust_level,
        classification=result.classification,
        confidence=result.confidence if result.confidence is not None else result.model_score,
        estimated_loss_pct_min=result.estimated_loss_pct_min,
        estimated_loss_pct_max=result.estimated_loss_pct_max,
        estimated_loss_summary=result.estimated_loss_summary,
        estimated_energy_loss_summary=energy_summary,
        urgency=result.urgency,
        model_status=result.model_status,
        notes=notes,
    )


async def _handle_dust_prediction(
    file: UploadFile,
    expected_generation_kwh: Optional[float] = None,
    system_capacity_kwp: Optional[float] = None,
) -> DustPredictionResponse:
    if expected_generation_kwh is not None and expected_generation_kwh < 0:
        raise HTTPException(status_code=422, detail="expected_generation_kwh must be non-negative.")
    if system_capacity_kwp is not None and system_capacity_kwp < 0:
        raise HTTPException(status_code=422, detail="system_capacity_kwp must be non-negative.")

    suffix = Path(file.filename or "").suffix.lower()
    if suffix in DISALLOWED_NON_IMAGE_EXTENSIONS:
        raise HTTPException(
            status_code=400,
            detail=f"Unsupported file type '{suffix}'. Accepted image formats: {supported_formats_description()}."
        )

    # Zero-RAM header + size check before streaming upstream
    await file.seek(0)
    header = file.file.read(64)
    if not header:
        raise HTTPException(status_code=400, detail="Uploaded image file is empty.")
    if has_disallowed_magic(header):
        raise HTTPException(
            status_code=400,
            detail=f"Unsupported or non-image file content. Accepted image formats: {supported_formats_description()}."
        )

    file.file.seek(0, os.SEEK_END)
    total_size = file.file.tell()
    if total_size > MAX_UPLOAD_BYTES:
        raise HTTPException(
            status_code=status.HTTP_413_REQUEST_ENTITY_TOO_LARGE,
            detail="Image file is too large. Maximum supported size is 15 MB."
        )
    await file.seek(0)

    # 1. Reverse-proxy to dedicated Dust API microservice if configured
    if settings.DUST_SERVICE_URL:
        import httpx
        target_url = _build_dust_predict_url(settings.DUST_SERVICE_URL)

        headers = {}
        if settings.INTERNAL_GATEWAY_SECRET:
            headers["X-Internal-Gateway-Secret"] = settings.INTERNAL_GATEWAY_SECRET

        # Stream file without buffering entire image into Python RAM
        files = {
            "file": (
                Path(file.filename or "panel.jpg").name,
                file.file,
                file.content_type or "application/octet-stream"
            )
        }

        timeout = httpx.Timeout(connect=15.0, read=120.0, write=30.0, pool=15.0)
        try:
            async with httpx.AsyncClient(timeout=timeout, follow_redirects=False) as client:
                resp = await client.post(target_url, files=files, headers=headers)
            if resp.status_code != 200 or _is_html_payload(resp.text):
                out_status = (
                    status.HTTP_503_SERVICE_UNAVAILABLE
                    if resp.status_code in TRANSIENT_PROXY_STATUSES or _is_html_payload(resp.text)
                    else resp.status_code
                )
                raise HTTPException(
                    status_code=out_status,
                    detail=_extract_safe_upstream_error(resp)
                )
            parsed = DustPredictionResponse(**resp.json())
            parsed.filename = Path(file.filename or parsed.filename or "panel.jpg").name
            enriched = enrich_dust_response_with_rules(
                parsed,
                expected_generation_kwh=expected_generation_kwh,
                system_capacity_kwp=system_capacity_kwp,
            )
            _record_dust_result(enriched)
            return enriched
        except HTTPException:
            raise
        except (httpx.TimeoutException, httpx.RequestError, ValueError):
            # Never auto-retry POST inference on timeout/502; return clean JSON so user controls retry
            raise HTTPException(
                status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
                detail="AI Engine Temporarily Unavailable. The inspection service is still initializing or timed out. Please retry your analysis."
            )

    # 2. Local fallback for development/testing when DUST_SERVICE_URL is not set
    from PIL import UnidentifiedImageError
    from app.core.image_utils import normalize_and_prescale_image
    from app.services.dust_service import analyze_panel_image

    safe_name = Path(file.filename or "temp.jpg").name
    save_path = settings.UPLOAD_DIR / f"panel_{safe_name}"
    try:
        with open(save_path, "wb") as buffer:
            shutil.copyfileobj(file.file, buffer)

        normalize_and_prescale_image(save_path, max_dim=1024)
        result = analyze_panel_image(
            save_path,
            expected_generation_kwh=expected_generation_kwh,
            system_capacity_kwp=system_capacity_kwp,
        )
        result.filename = safe_name
        _record_dust_result(result)
        return result
    except UnidentifiedImageError as img_err:
        raise HTTPException(status_code=400, detail=str(img_err))
    except OSError as img_err:
        raise HTTPException(
            status_code=400,
            detail=f"Invalid or corrupted image file: {str(img_err)}"
        )
    except Exception as e:
        raise HTTPException(status_code=500, detail=f"Image analysis error: {str(e)}")
    finally:
        if save_path.exists():
            try:
                save_path.unlink()
            except OSError:
                pass


@router.post("/dust/predict", response_model=DustPredictionResponse, summary="Predict Solar Panel Dust Accumulation")
async def predict_dust(
    file: UploadFile = File(...),
    expected_generation_kwh: Optional[float] = Form(None),
    system_capacity_kwp: Optional[float] = Form(None),
):
    return await _handle_dust_prediction(
        file,
        expected_generation_kwh=expected_generation_kwh,
        system_capacity_kwp=system_capacity_kwp,
    )


@router.post(
    "/dust/predict-image",
    response_model=DustPredictionResponse,
    summary="Inspect Solar Panel Dust, Power Loss & Maintenance",
)
async def predict_dust_image(
    file: UploadFile = File(...),
    expected_generation_kwh: Optional[float] = Form(None),
    system_capacity_kwp: Optional[float] = Form(None),
):
    return await _handle_dust_prediction(
        file,
        expected_generation_kwh=expected_generation_kwh,
        system_capacity_kwp=system_capacity_kwp,
    )
