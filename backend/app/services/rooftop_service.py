"""
RoofwiseBD Rooftop Analysis Service
-----------------------------------
Calculates usable rooftop area, layout constraints, shading derating factors,
installable DC capacity, and ML3 Random Forest annual energy potential for Bangladesh.
"""

from typing import Dict, Any, Optional
from app.core.config import settings
from app.core import ml_models
from app.schemas.rooftop import RooftopAnalysisRequest, RooftopAnalysisResponse

SHADING_DERATE_FACTORS = {
    "none": 1.00,
    "low": 0.95,
    "medium": 0.85,
    "heavy": 0.70
}

ROOF_USABLE_RATIOS = {
    "concrete_flat": 0.70,  # 30% allowance for parapet wall setback, water tank, staircase headroom
    "tin_shed": 0.78,       # Sloped tin roof allows higher contiguous coverage
    "tiled": 0.65           # Steeper pitch and weight limitations
}


def analyze_rooftop_potential(req: RooftopAnalysisRequest) -> RooftopAnalysisResponse:
    total_area = req.total_area_sqft
    roof_type = req.roof_type if req.roof_type in ROOF_USABLE_RATIOS else "concrete_flat"
    shading = req.shading_condition if req.shading_condition in SHADING_DERATE_FACTORS else "low"
    
    # 1. Determine usable area
    if req.manual_usable_area_sqft and req.manual_usable_area_sqft > 0:
        usable_area = min(total_area, req.manual_usable_area_sqft)
        usable_ratio = round(usable_area / total_area, 2)
    else:
        usable_ratio = ROOF_USABLE_RATIOS[roof_type]
        usable_area = round(total_area * usable_ratio, 1)

    # 2. Area required per kWp based on roof type
    sqft_per_kwp = settings.DEFAULT_TIN_SQFT_PER_KWP if roof_type == "tin_shed" else settings.DEFAULT_SQFT_PER_KWP
    shading_factor = SHADING_DERATE_FACTORS[shading]

    # 3. Maximum installable DC capacity
    panel_wattage = req.panel_wattage_wp or settings.DEFAULT_PANEL_WATTAGE_WP
    panel_area = settings.DEFAULT_PANEL_AREA_SQFT

    # Spatial layout estimation (accounting for panel rows and inter-row tilt shadow clearance)
    max_panels = int(usable_area / (panel_area * 1.35)) if roof_type == "concrete_flat" else int(usable_area / (panel_area * 1.15))
    max_panels = max(1, max_panels) if usable_area >= 60 else 0
    
    estimated_kwp = round((max_panels * panel_wattage) / 1000.0, 2)

    # 4. ML3 Random Forest Rooftop Solar Potential
    # Convert sqft to sq meters if Surface_area is not explicitly provided (1 sqft = 0.092903 sqm)
    surface_area_sqm = req.Surface_area if req.Surface_area is not None else round(usable_area * 0.092903, 2)
    building_type = req.Assumed_building_type or "single family residential"
    tilt = req.Estimated_tilt if req.Estimated_tilt is not None else 23.0
    building_height = req.Estimated_building_height if req.Estimated_building_height is not None else 12.0
    capacity_factor = req.Estimated_capacity_factor if req.Estimated_capacity_factor is not None else 1350.0

    ml3_res = ml_models.predict_ml3_rooftop(
        surface_area=surface_area_sqm,
        building_type=building_type,
        tilt=tilt,
        building_height=building_height,
        capacity_factor=capacity_factor
    )

    if ml3_res:
        ml3_predicted_annual_kwh = ml3_res["predicted_energy_potential_kwh_per_year"]
        ml3_model_status = "Trained ML3 Active (Random Forest Regressor)"
        ml3_feature_inputs = ml3_res["feature_inputs"]
    else:
        ml3_predicted_annual_kwh = None
        ml3_model_status = "Model Pending Download (best_ml3_rf.joblib not in models/rooftop/)"
        ml3_feature_inputs = {
            "Surface_area_sqm": surface_area_sqm,
            "Assumed_building_type": building_type,
            "Estimated_tilt_deg": tilt,
            "Estimated_building_height_m": building_height,
            "Estimated_capacity_factor": capacity_factor
        }

    note = (
        f"Calculated {usable_area} sq ft usable area ({int(usable_ratio * 100)}% of gross). "
        f"Accommodates up to ~{max_panels} monocrystalline panels ({panel_wattage}W each) "
        f"with south-facing orientation and tilt clearance."
    )
    if ml3_predicted_annual_kwh is not None:
        note += f" ML3 Random Forest predicts {ml3_predicted_annual_kwh:,.1f} kWh/year potential."

    return RooftopAnalysisResponse(
        total_area_sqft=total_area,
        usable_area_sqft=usable_area,
        usable_ratio=usable_ratio,
        roof_type=roof_type,
        shading_condition=shading,
        shading_derate_factor=shading_factor,
        estimated_max_capacity_kwp=estimated_kwp,
        max_panel_count=max_panels,
        panel_specification=f"{panel_wattage}Wp Monocrystalline PERC (~{panel_area} sq ft/panel)",
        structural_disclaimer=settings.STRUCTURAL_DISCLAIMER,
        recommendation_note=note,
        ml3_predicted_annual_kwh=ml3_predicted_annual_kwh,
        ml3_model_status=ml3_model_status,
        ml3_feature_inputs=ml3_feature_inputs
    )
