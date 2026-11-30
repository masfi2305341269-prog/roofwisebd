import shutil
from pathlib import Path
from fastapi import APIRouter, UploadFile, File, HTTPException, status
from app.core.config import settings
from app.schemas.dust import DustPredictionResponse

router = APIRouter()

ALLOWED_IMAGE_EXTS = {".jpg", ".jpeg", ".png", ".webp"}

@router.post("/dust/predict", response_model=DustPredictionResponse, summary="Predict Solar Panel Dust Accumulation")
async def predict_dust(file: UploadFile = File(...)):
    suffix = Path(file.filename or "temp.jpg").suffix.lower()
    if suffix not in ALLOWED_IMAGE_EXTS:
        raise HTTPException(
            status_code=400,
            detail=f"Invalid file extension {suffix}. Supported: JPG, JPEG, PNG, WEBP."
        )

    # 1. Reverse-proxy to dedicated Dust API microservice if configured
    if settings.DUST_SERVICE_URL:
        import httpx
        target_url = settings.DUST_SERVICE_URL.rstrip("/")
        if not target_url.endswith("/dust/predict"):
            target_url = f"{target_url}/dust/predict" if target_url.endswith("/api/v1") else f"{target_url}/api/v1/dust/predict"

        headers = {}
        if settings.INTERNAL_GATEWAY_SECRET:
            headers["X-Internal-Gateway-Secret"] = settings.INTERNAL_GATEWAY_SECRET

        # Stream file without buffering entire image into Python RAM
        await file.seek(0)
        files = {
            "file": (
                Path(file.filename or "panel.jpg").name,
                file.file,
                file.content_type or "image/jpeg"
            )
        }

        try:
            async with httpx.AsyncClient(timeout=90.0) as client:
                resp = await client.post(target_url, files=files, headers=headers)
                if resp.status_code != 200:
                    raise HTTPException(
                        status_code=resp.status_code,
                        detail=f"Dust inspection microservice error ({resp.status_code}): {resp.text[:300]}"
                    )
                return DustPredictionResponse(**resp.json())
        except httpx.RequestError as e:
            raise HTTPException(
                status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
                detail=f"Dust inspection service is starting up or temporarily unreachable: {str(e)}"
            )

    # 2. Local fallback for development/testing when DUST_SERVICE_URL is not set
    from app.services.dust_service import analyze_panel_image
    safe_name = Path(file.filename or "temp.jpg").name
    save_path = settings.UPLOAD_DIR / f"panel_{safe_name}"
    try:
        with open(save_path, "wb") as buffer:
            shutil.copyfileobj(file.file, buffer)
            
        result = analyze_panel_image(save_path)
        return result
    except Exception as e:
        raise HTTPException(status_code=500, detail=f"Image analysis error: {str(e)}")
    finally:
        if save_path.exists():
            try:
                save_path.unlink()
            except OSError:
                pass
