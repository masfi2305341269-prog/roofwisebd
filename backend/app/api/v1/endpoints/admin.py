from datetime import datetime
from typing import List, Optional
from urllib.parse import urlsplit, urlunsplit
from fastapi import APIRouter, Depends, HTTPException, status
from sqlalchemy.orm import Session
from sqlalchemy import func

from app.core.config import settings
from app.core import ml_models
from app.database.database import get_db
from app.database.models import User, UserSession, AssessmentRecord
from app.schemas.auth import (
    AdminStatsResponse,
    AdminUserItem,
    AdminToggleUserStatusRequest
)
from app.schemas.dust import (
    AdminModelArtifactItem,
    AdminModelsArtifactsResponse,
    DustLogEntryResponse,
    DustRulesConfig,
)
from app.services.dust_rules_store import (
    get_dust_rules,
    list_recent_dust_inspections,
    reset_dust_rules,
    save_dust_rules,
)
from app.api.deps import require_admin_access, verify_csrf

router = APIRouter(prefix="/admin", tags=["Administrator Management & System Analytics"])

@router.get("/stats", response_model=AdminStatsResponse, summary="Get Platform Analytics & KPIs")
def get_admin_stats(
    admin: Optional[User] = Depends(require_admin_access),
    db: Session = Depends(get_db)
):
    """Retrieves high-level system usage, user count, and solar sizing statistics."""
    total_users = db.query(User).count()
    active_users = db.query(User).filter(User.is_active == True).count()
    total_assessments = db.query(AssessmentRecord).count()
    guest_assessments = db.query(AssessmentRecord).filter(AssessmentRecord.user_id == None).count()
    user_assessments = db.query(AssessmentRecord).filter(AssessmentRecord.user_id != None).count()

    sums = db.query(
        func.coalesce(func.sum(AssessmentRecord.recommended_capacity_kwp), 0.0),
        func.coalesce(func.sum(AssessmentRecord.monthly_savings_bdt), 0.0)
    ).first()

    total_capacity_kwp = round(float(sums[0]), 2)
    total_monthly_savings_bdt = round(float(sums[1]), 2)

    return AdminStatsResponse(
        total_users=total_users,
        active_users=active_users,
        total_assessments=total_assessments,
        guest_assessments=guest_assessments,
        user_assessments=user_assessments,
        total_capacity_kwp=total_capacity_kwp,
        total_monthly_savings_bdt=total_monthly_savings_bdt
    )


@router.get("/users", response_model=List[AdminUserItem], summary="List All Registered Users")
def list_admin_users(
    admin: Optional[User] = Depends(require_admin_access),
    db: Session = Depends(get_db)
):
    """Returns list of registered platform users along with their role, status, and assessment counts."""
    users = db.query(User).order_by(User.id.desc()).all()
    results = []
    for u in users:
        assessment_cnt = db.query(AssessmentRecord).filter(AssessmentRecord.user_id == u.id).count()
        results.append(
            AdminUserItem(
                id=u.id,
                email=u.email,
                full_name=u.full_name,
                phone=u.phone,
                address=u.address,
                role=u.role,
                is_active=u.is_active,
                created_at=u.created_at,
                assessment_count=assessment_cnt
            )
        )
    return results


@router.put(
    "/users/{user_id}/status",
    dependencies=[Depends(verify_csrf)],
    summary="Toggle User Active Status"
)
def toggle_user_status(
    user_id: int,
    req: AdminToggleUserStatusRequest,
    admin: Optional[User] = Depends(require_admin_access),
    db: Session = Depends(get_db)
):
    """
    Activates or deactivates a user account.
    Prevents an admin from deactivating their own administrator account.
    Deactivating immediately revokes all active sessions for that user.
    """
    if admin is not None and admin.id == user_id and not req.is_active:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="You cannot deactivate your own administrator account."
        )

    target_user = db.query(User).filter(User.id == user_id).first()
    if not target_user:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="User not found."
        )

    target_user.is_active = req.is_active

    if not req.is_active:
        # Revoke all active sessions for this deactivated user
        db.query(UserSession).filter(
            UserSession.user_id == target_user.id,
            UserSession.revoked == False
        ).update({"revoked": True, "revoked_at": datetime.utcnow()})

    db.commit()
    status_label = "activated" if req.is_active else "deactivated"
    return {"message": f"User account {target_user.email} has been {status_label}."}


@router.get("/assessments", summary="List All Assessments (System-Wide)")
def list_all_assessments(
    limit: int = 50,
    admin: Optional[User] = Depends(require_admin_access),
    db: Session = Depends(get_db)
):
    """Allows administrators to inspect all solar assessments conducted across the platform."""
    records = db.query(AssessmentRecord).order_by(AssessmentRecord.id.desc()).limit(limit).all()
    results = []
    for r in records:
        user_info = None
        if r.user:
            user_info = {
                "id": r.user.id,
                "email": r.user.email,
                "full_name": r.user.full_name
            }
        results.append({
            "id": r.id,
            "created_at": r.created_at.isoformat(),
            "division": r.division,
            "district": r.district,
            "monthly_units_kwh": r.monthly_units_kwh,
            "recommended_capacity_kwp": r.recommended_capacity_kwp,
            "recommended_inverter_ac_kw": r.recommended_inverter_ac_kw,
            "panel_count": r.panel_count,
            "monthly_savings_bdt": r.monthly_savings_bdt,
            "sreda_compliant": r.sreda_compliant,
            "is_guest": r.user_id is None,
            "user": user_info
        })
    return results


def _dust_health_url(configured_url: str) -> str:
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


def _artifact_size_mb(path) -> Optional[float]:
    try:
        if path.exists() and path.is_file():
            return round(path.stat().st_size / (1024 * 1024), 2)
    except OSError:
        pass
    return None


@router.get(
    "/models-artifacts",
    response_model=AdminModelsArtifactsResponse,
    summary="Inspect Loaded ML Models & R2 Artifact Availability",
)
async def get_admin_models_artifacts(
    admin: Optional[User] = Depends(require_admin_access),
):
    """
    Reports loaded status, local artifact presence/size, and R2 URL env configuration
    across ML1, ML2, and ML3 without exposing secrets or raw signed URLs.
    """
    models_dir = settings.MODELS_DIR
    base_url_ok = bool(getattr(settings, "MODEL_BASE_URL", "").strip())

    # Optionally check remote Dust microservice health if DUST_SERVICE_URL is configured
    dust_remote_configured = bool(getattr(settings, "DUST_SERVICE_URL", "").strip())
    dust_remote_reachable: Optional[bool] = None
    dust_remote_ml2_loaded: Optional[bool] = None
    if dust_remote_configured:
        import httpx
        health_url = _dust_health_url(settings.DUST_SERVICE_URL)
        try:
            async with httpx.AsyncClient(timeout=5.0, follow_redirects=False) as client:
                r = await client.get(health_url)
            dust_remote_reachable = r.status_code == 200
            if dust_remote_reachable:
                dust_remote_ml2_loaded = bool(r.json().get("ml2_loaded"))
        except Exception:
            dust_remote_reachable = False
            dust_remote_ml2_loaded = False

    ml1_path = models_dir / "generation" / "ML1_Normal_Generation_Model.pkl"
    ml2_gate_path = models_dir / "dust" / "gatekeeper_mobilenet_v2.pt"
    ml2_soil_path = models_dir / "dust" / "ml2_final_best_model.pt"
    ml3_compact = models_dir / "rooftop" / "best_ml3_rf_compact.joblib"
    ml3_orig = models_dir / "rooftop" / "best_ml3_rf.joblib"
    use_orig_only = ml3_orig.exists() and not ml3_compact.exists() and "compact" not in (settings.ML3_MODEL_URL or "").lower()
    ml3_model_path = ml3_orig if use_orig_only else ml3_compact
    ml3_cols_path = models_dir / "rooftop" / "ml3_feature_cols.joblib"

    ml2_gate_loaded = bool(ml_models._ML2_GATEKEEPER is not None or dust_remote_ml2_loaded)
    ml2_soil_loaded = bool(ml_models._ML2_SOILING is not None or dust_remote_ml2_loaded)

    artifacts = [
        AdminModelArtifactItem(
            model_group="ML1",
            artifact_name="ML1_Normal_Generation_Model.pkl",
            loaded=ml_models._ML1_BUNDLE is not None,
            local_exists=ml1_path.exists(),
            local_path="models/generation/ML1_Normal_Generation_Model.pkl",
            file_size_mb=_artifact_size_mb(ml1_path),
            r2_url_configured=bool(settings.ML1_MODEL_URL or base_url_ok),
            r2_env_var="ML1_MODEL_URL / MODEL_BASE_URL",
            notes="HistGradientBoostingRegressor (generation reference point)",
        ),
        AdminModelArtifactItem(
            model_group="ML2",
            artifact_name="gatekeeper_mobilenet_v2.pt",
            loaded=ml2_gate_loaded,
            local_exists=ml2_gate_path.exists(),
            local_path="models/dust/gatekeeper_mobilenet_v2.pt",
            file_size_mb=_artifact_size_mb(ml2_gate_path),
            r2_url_configured=bool(settings.ML2_GATEKEEPER_URL or base_url_ok),
            r2_env_var="ML2_GATEKEEPER_URL / MODEL_BASE_URL",
            notes="MobileNetV2 Solar/Non-Solar Gatekeeper (remote Dust service)" if dust_remote_configured else "MobileNetV2 Solar/Non-Solar Gatekeeper",
        ),
        AdminModelArtifactItem(
            model_group="ML2",
            artifact_name="ml2_final_best_model.pt",
            loaded=ml2_soil_loaded,
            local_exists=ml2_soil_path.exists(),
            local_path="models/dust/ml2_final_best_model.pt",
            file_size_mb=_artifact_size_mb(ml2_soil_path),
            r2_url_configured=bool(settings.ML2_SOILING_URL or base_url_ok),
            r2_env_var="ML2_SOILING_URL / MODEL_BASE_URL",
            notes="EfficientNetB0 Soiling Classifier (remote Dust service)" if dust_remote_configured else "EfficientNetB0 Soiling Classifier",
        ),
        AdminModelArtifactItem(
            model_group="ML3",
            artifact_name=ml3_model_path.name,
            loaded=ml_models._ML3_MODEL is not None,
            local_exists=ml3_model_path.exists(),
            local_path=f"models/rooftop/{ml3_model_path.name}",
            file_size_mb=_artifact_size_mb(ml3_model_path),
            r2_url_configured=bool(settings.ML3_MODEL_URL or base_url_ok),
            r2_env_var="ML3_MODEL_URL / MODEL_BASE_URL",
            notes="RandomForestRegressor rooftop solar potential model",
        ),
        AdminModelArtifactItem(
            model_group="ML3",
            artifact_name="ml3_feature_cols.joblib",
            loaded=ml_models._ML3_FEATURES is not None,
            local_exists=ml3_cols_path.exists(),
            local_path="models/rooftop/ml3_feature_cols.joblib",
            file_size_mb=_artifact_size_mb(ml3_cols_path),
            r2_url_configured=bool(settings.ML3_FEATURES_URL or base_url_ok),
            r2_env_var="ML3_FEATURES_URL / MODEL_BASE_URL",
            notes="ML3 expected feature column ordering metadata",
        ),
    ]

    return AdminModelsArtifactsResponse(
        service_role=settings.SERVICE_ROLE,
        dust_microservice_configured=dust_remote_configured,
        dust_microservice_reachable=dust_remote_reachable,
        dust_microservice_ml2_loaded=dust_remote_ml2_loaded,
        model_base_url_configured=base_url_ok,
        artifacts=artifacts,
    )


@router.get(
    "/dust-logs",
    response_model=List[DustLogEntryResponse],
    summary="List Recent Dust Detection & Prediction Logs",
)
def get_admin_dust_logs(
    limit: int = 50,
    admin: Optional[User] = Depends(require_admin_access),
):
    """Returns recent image dust detection logs from database/ring buffer."""
    return list_recent_dust_inspections(limit=limit)


@router.get(
    "/dust-rules",
    response_model=DustRulesConfig,
    summary="Get Active Dust Loss % & Maintenance Rules",
)
def get_admin_dust_rules(
    admin: Optional[User] = Depends(require_admin_access),
):
    return get_dust_rules()


@router.put(
    "/dust-rules",
    response_model=DustRulesConfig,
    dependencies=[Depends(verify_csrf)],
    summary="Update Dust Loss % & Maintenance Rules",
)
def update_admin_dust_rules(
    payload: DustRulesConfig,
    admin: Optional[User] = Depends(require_admin_access),
):
    return save_dust_rules(payload)


@router.post(
    "/dust-rules/reset",
    response_model=DustRulesConfig,
    dependencies=[Depends(verify_csrf)],
    summary="Reset Dust Rules to Factory Defaults",
)
def reset_admin_dust_rules(
    admin: Optional[User] = Depends(require_admin_access),
):
    return reset_dust_rules()
