"""
RoofwiseBD Solar Panel Dust & Soiling Inspection API (Microservice)
-------------------------------------------------------------------
Backend 2 for Two-Backend Architecture:
- ML2 Solar Panel Gatekeeper (MobileNetV2)
- ML2 Panel Soiling Classifier (EfficientNetB0)
- CPU-only execution with concurrency control (max 1 inference)
- Protected by X-Internal-Gateway-Secret in production
- Immediate ephemeral file cleanup
"""

import asyncio
import gc
import logging
from contextlib import asynccontextmanager
from pathlib import Path
from typing import Optional
from fastapi import FastAPI, UploadFile, File, Form, HTTPException, Header, status
from fastapi.middleware.cors import CORSMiddleware
from PIL import UnidentifiedImageError

from app.core.config import settings
from app.core import ml_models
from app.core.image_utils import (
    DISALLOWED_NON_IMAGE_EXTENSIONS,
    MAX_UPLOAD_BYTES,
    normalize_and_prescale_image,
    supported_formats_description,
)
from app.schemas.dust import DustPredictionResponse

logger = logging.getLogger("roofwise.dust")

# Global Concurrency Control: exactly 1 concurrent inference
inference_semaphore = asyncio.Semaphore(settings.MAX_CONCURRENT_INFERENCES)


@asynccontextmanager
async def lifespan(app: FastAPI):
    # Enforce production security rules (checks internal gateway secret)
    settings.validate_production_settings()
    logger.info("Initializing RoofwiseBD Dust Inspection API...")
    ml_models.load_ml2_models()
    yield
    logger.info("Shutting down RoofwiseBD Dust Inspection API.")


app = FastAPI(
    lifespan=lifespan,
    title=f"{settings.PROJECT_NAME} - Dust Inspection API",
    description="Dedicated microservice for Solar Panel Gatekeeper and Soiling Inspection.",
    version=settings.VERSION,
    docs_url="/docs",
    redoc_url="/redoc"
)

# CORS Middleware
app.add_middleware(
    CORSMiddleware,
    allow_origins=settings.BACKEND_CORS_ORIGINS,
    allow_origin_regex=settings.BACKEND_CORS_ORIGIN_REGEX,
    allow_credentials=True,
    allow_methods=["GET", "POST", "OPTIONS"],
    allow_headers=["*"],
)


@app.get("/", summary="Root Info")
async def root_info():
    return {
        "service": "roofwise-dust-api",
        "version": settings.VERSION,
        "role": "Solar Panel Dust Inspection Microservice (ML2)",
        "docs": "/docs"
    }


@app.get("/api/v1/health", summary="Dust API Health Check")
async def health_check():
    gate, soiling = ml_models.get_ml2_models()
    return {
        "status": "healthy",
        "service": "roofwise-dust-api",
        "ml2_loaded": gate is not None and soiling is not None
    }


async def _run_dust_microservice_inference(
    file: UploadFile,
    x_internal_gateway_secret: Optional[str],
    expected_generation_kwh: Optional[float] = None,
    system_capacity_kwp: Optional[float] = None,
) -> DustPredictionResponse:
    # 1. Security Check: enforce internal gateway secret in production
    if settings.ENVIRONMENT == "production":
        expected = settings.INTERNAL_GATEWAY_SECRET
        if not expected or x_internal_gateway_secret != expected:
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail="Forbidden: Invalid or missing internal gateway secret."
            )

    suffix = Path(file.filename or "").suffix.lower()
    if suffix in DISALLOWED_NON_IMAGE_EXTENSIONS:
        raise HTTPException(
            status_code=400,
            detail=f"Unsupported file type '{suffix}'. Accepted image formats: {supported_formats_description()}."
        )

    # 2. Concurrency Semaphore: exactly 1 inference at a time
    async with inference_semaphore:
        temp_dir = settings.UPLOAD_DIR
        temp_dir.mkdir(parents=True, exist_ok=True)
        safe_name = Path(file.filename or "panel.jpg").name
        temp_path = temp_dir / f"proc_{safe_name}"

        try:
            # Stream incoming upload to temporary file with size ceiling
            total_bytes = 0
            with open(temp_path, "wb") as f_out:
                while chunk := await file.read(64 * 1024):
                    total_bytes += len(chunk)
                    if total_bytes > MAX_UPLOAD_BYTES:
                        raise HTTPException(
                            status_code=status.HTTP_413_REQUEST_ENTITY_TOO_LARGE,
                            detail="Image file is too large. Maximum supported size is 15 MB."
                        )
                    f_out.write(chunk)

            if total_bytes == 0:
                raise HTTPException(
                    status_code=400,
                    detail="Uploaded image file is empty."
                )

            # Validate actual decoded image format, handle frames/RGB, and prescale >1024px safely
            try:
                normalize_and_prescale_image(temp_path, max_dim=1024)
            except (UnidentifiedImageError, OSError) as img_err:
                raise HTTPException(
                    status_code=400,
                    detail=f"Invalid or unsupported image file: {str(img_err)}"
                )

            # Run inference via ML2 pipeline
            from app.services.dust_service import analyze_panel_image
            result = analyze_panel_image(
                temp_path,
                expected_generation_kwh=expected_generation_kwh,
                system_capacity_kwp=system_capacity_kwp,
            )
            result.filename = safe_name
            gc.collect()
            return result
        except HTTPException:
            raise
        except Exception as e:
            logger.error(f"Inference error in Dust API: {e}", exc_info=True)
            raise HTTPException(
                status_code=500,
                detail=f"Image inference processing error: {str(e)}"
            )
        finally:
            # Ephemeral cleanup: remove file immediately
            if temp_path.exists():
                try:
                    temp_path.unlink()
                except OSError:
                    pass


@app.post(
    "/api/v1/dust/predict",
    response_model=DustPredictionResponse,
    summary="Predict Solar Panel Dust Accumulation"
)
async def predict_dust_microservice(
    file: UploadFile = File(...),
    expected_generation_kwh: Optional[float] = Form(None),
    system_capacity_kwp: Optional[float] = Form(None),
    x_internal_gateway_secret: str = Header(None, alias="X-Internal-Gateway-Secret")
):
    return await _run_dust_microservice_inference(
        file,
        x_internal_gateway_secret,
        expected_generation_kwh=expected_generation_kwh,
        system_capacity_kwp=system_capacity_kwp,
    )


@app.post(
    "/api/v1/dust/predict-image",
    response_model=DustPredictionResponse,
    summary="Inspect Solar Panel Dust, Power Loss & Maintenance"
)
async def predict_dust_image_microservice(
    file: UploadFile = File(...),
    expected_generation_kwh: Optional[float] = Form(None),
    system_capacity_kwp: Optional[float] = Form(None),
    x_internal_gateway_secret: str = Header(None, alias="X-Internal-Gateway-Secret")
):
    return await _run_dust_microservice_inference(
        file,
        x_internal_gateway_secret,
        expected_generation_kwh=expected_generation_kwh,
        system_capacity_kwp=system_capacity_kwp,
    )
