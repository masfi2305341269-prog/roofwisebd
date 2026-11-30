from typing import Optional, Dict, Any
from pydantic import BaseModel, Field

class RooftopAnalysisRequest(BaseModel):
    total_area_sqft: float = Field(..., gt=0, example=1200.0)
    roof_type: str = Field("concrete_flat", example="concrete_flat") # concrete_flat, tin_shed, tiled
    shading_condition: str = Field("low", example="low") # none, low, medium, heavy
    manual_usable_area_sqft: Optional[float] = None
    panel_wattage_wp: Optional[int] = 550
    # Optional ML3 Random Forest feature inputs
    Surface_area: Optional[float] = Field(None, description="Surface area in square meters (if omitted, converted from usable sqft)")
    Assumed_building_type: Optional[str] = Field("single family residential", description="e.g., commercial, industrial, multi-family residential, public, single family residential, small commercial")
    Estimated_tilt: Optional[float] = Field(23.0, ge=0.0, le=90.0)
    Estimated_building_height: Optional[float] = Field(12.0, ge=0.0)
    Estimated_capacity_factor: Optional[float] = Field(1350.0, gt=0)

class RooftopAnalysisResponse(BaseModel):
    total_area_sqft: float
    usable_area_sqft: float
    usable_ratio: float
    roof_type: str
    shading_condition: str
    shading_derate_factor: float
    estimated_max_capacity_kwp: float
    max_panel_count: int
    panel_specification: str
    structural_disclaimer: str
    recommendation_note: str
    # ML3 outputs
    ml3_predicted_annual_kwh: Optional[float] = None
    ml3_model_status: Optional[str] = None
    ml3_feature_inputs: Optional[Dict[str, Any]] = None
