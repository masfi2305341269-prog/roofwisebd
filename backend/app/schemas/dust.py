from typing import Optional, Literal
from pydantic import BaseModel


class DustReadinessResponse(BaseModel):
    status: Literal["starting", "ready", "unavailable"]
    service: str
    ml2_loaded: bool
    core_ready: bool = True
    dust_reachable: Optional[bool] = None
    failed_service: Optional[Literal["core", "dust", "ml2", "auth"]] = None
    message: Optional[str] = None


class DustPredictionResponse(BaseModel):
    filename: str
    image_width: int
    image_height: int
    classification: str  # "Clean", "Dusty", "Non-Solar", "Indeterminate"
    model_score: Optional[float] = None
    raw_model_score: Optional[float] = None
    score_interpretation: Optional[str] = None
    uncertainty_reason: Optional[str] = None
    image_quality_suitable: Optional[bool] = None
    model_status: str  # "trained_model_active", "model_not_connected", "demo_mode"
    cleaning_recommendation: str
    maintenance_tip: str
    is_demo: bool
    explanation: str
