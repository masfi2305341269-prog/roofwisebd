from typing import Optional, Literal, List, Dict, Any
from pydantic import BaseModel, Field, model_validator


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
    is_solar_panel: bool = True
    gatekeeper_confidence: Optional[float] = None
    dust_level: Optional[Literal["low", "medium", "heavy"]] = None
    confidence: Optional[float] = None
    soiling_probability: Optional[float] = None
    estimated_loss_pct_min: Optional[float] = None
    estimated_loss_pct_max: Optional[float] = None
    estimated_loss_summary: Optional[str] = None
    estimated_energy_loss: Optional[Dict[str, Any]] = None
    urgency: Optional[str] = None
    maintenance_steps: List[str] = Field(default_factory=list)
    quality_warnings: List[str] = Field(default_factory=list)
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


class DustRuleLevelConfig(BaseModel):
    label: str = Field(..., min_length=1, max_length=60)
    loss_pct_min: float = Field(..., ge=0.0, le=100.0)
    loss_pct_max: float = Field(..., ge=0.0, le=100.0)
    urgency: str = Field(..., min_length=1, max_length=80)
    summary: str = Field(..., min_length=1, max_length=255)
    maintenance_steps: List[str] = Field(..., min_length=1, max_length=10)

    @model_validator(mode="after")
    def validate_range(self):
        if self.loss_pct_min > self.loss_pct_max:
            raise ValueError("loss_pct_min cannot exceed loss_pct_max.")
        cleaned = [s.strip() for s in self.maintenance_steps if isinstance(s, str) and s.strip()]
        if not cleaned:
            raise ValueError("maintenance_steps must include at least one non-empty instruction.")
        self.maintenance_steps = cleaned
        return self


class DustRulesConfig(BaseModel):
    low: DustRuleLevelConfig
    medium: DustRuleLevelConfig
    heavy: DustRuleLevelConfig
    updated_at: Optional[str] = None


class DustLogEntryResponse(BaseModel):
    id: Optional[int] = None
    created_at: str
    filename: str
    is_solar_panel: bool
    gatekeeper_confidence: Optional[float] = None
    dust_level: Optional[str] = None
    classification: str
    confidence: Optional[float] = None
    estimated_loss_pct_min: Optional[float] = None
    estimated_loss_pct_max: Optional[float] = None
    estimated_loss_summary: Optional[str] = None
    estimated_energy_loss_summary: Optional[str] = None
    urgency: Optional[str] = None
    model_status: Optional[str] = None
    notes: Optional[str] = None


class AdminModelArtifactItem(BaseModel):
    model_group: str
    artifact_name: str
    loaded: bool
    local_exists: bool
    local_path: str
    file_size_mb: Optional[float] = None
    r2_url_configured: bool
    r2_env_var: str
    notes: Optional[str] = None


class AdminModelsArtifactsResponse(BaseModel):
    service_role: str
    dust_microservice_configured: bool
    dust_microservice_reachable: Optional[bool] = None
    dust_microservice_ml2_loaded: Optional[bool] = None
    model_base_url_configured: bool
    artifacts: List[AdminModelArtifactItem]
