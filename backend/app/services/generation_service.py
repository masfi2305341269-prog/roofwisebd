"""
RoofwiseBD Solar Generation Service
-----------------------------------
Integrates:
1. Physics-based solar generation baseline using location- and month-specific
   NASA POWER agroclimatology irradiance records for Bangladesh.
2. ML1 HistGradientBoostingRegressor machine learning model (ML1_Normal_Generation_Model.pkl).
"""

from pathlib import Path
from typing import List, Dict, Any, Optional
import math
from app.core.config import settings
from app.core import ml_models
from app.schemas.generation import (
    GenerationPredictionRequest,
    GenerationPredictionResponse,
    MonthlyGeneration
)

MONTH_NAMES = [
    "Jan", "Feb", "Mar", "Apr", "May", "Jun",
    "Jul", "Aug", "Sep", "Oct", "Nov", "Dec"
]

DAYS_IN_MONTHS = [31, 28, 31, 30, 31, 30, 31, 31, 30, 31, 30, 31]


def calculate_diurnal_curve(daily_kwh: float, capacity_kwp: float) -> List[Dict[str, float]]:
    """Generates a 24-hour diurnal solar generation profile for Bangladesh coordinates (~23.5° N)."""
    curve = []
    # Solar hours approx 06:00 to 18:00, peak at 12:00
    peak_power_kw = min(capacity_kwp * 0.85, (daily_kwh / 5.2))
    
    for hour in range(24):
        if 6 <= hour <= 18:
            # Normalized solar angle fraction
            time_rad = math.pi * (hour - 6) / 12.0
            power_factor = math.sin(time_rad) ** 1.3
            power_kw = round(peak_power_kw * power_factor, 2)
            energy_kwh = round(power_kw * 0.95, 2)
        else:
            power_kw = 0.0
            energy_kwh = 0.0
        
        curve.append({
            "hour": hour,
            "time_label": f"{hour:02d}:00",
            "generation_kw": power_kw,
            "energy_kwh": energy_kwh
        })
    return curve


def predict_solar_generation(req: GenerationPredictionRequest) -> GenerationPredictionResponse:
    division = req.division if req.division in settings.DIVISION_MONTHLY_PSH else "Dhaka"
    monthly_psh = settings.DIVISION_MONTHLY_PSH[division]
    
    # 1. Check for trained ML1 model
    ml1_bundle = ml_models.get_ml1_bundle()
    raw_ml1_pred = None
    ml1_unit_note = None

    if ml1_bundle:
        # Run ML1 point prediction using request or standard ambient parameters
        ml1_res = ml_models.predict_ml1_point(
            temp_c=req.temperature_c or 28.5,
            wind_speed=req.wind_speed_ms or 1.2,
            humidity=req.humidity_pct or 65.0,
            pressure=req.air_pressure_hpa or 1012.0,
            ideal_irradiance=req.ideal_irradiance or 600.0,
            module_irradiance=req.module_irradiance or 580.0,
            hour=12,
            month=req.month or 5,
            day_of_year=135
        )
        if ml1_res:
            raw_ml1_pred = ml1_res["raw_point_prediction"]
            ml1_unit_note = ml1_res["unit_note"]

    shading_factor = req.shading_factor or 0.95
    pr = settings.DEFAULT_SYSTEM_PR * shading_factor
    capacity = req.system_capacity_kwp
    
    monthly_breakdown: List[MonthlyGeneration] = []
    total_annual_kwh = 0.0
    
    for i in range(12):
        psh = monthly_psh[i]
        days = DAYS_IN_MONTHS[i]
        
        # Monthly generation = Capacity (kWp) * PSH (kWh/m2/day) * PR * Days
        month_gen = round(capacity * psh * pr * days, 1)
        total_annual_kwh += month_gen
        
        monthly_breakdown.append(MonthlyGeneration(
            month_name=MONTH_NAMES[i],
            month_index=i + 1,
            psh=round(psh, 2),
            generation_kwh=month_gen
        ))
        
    avg_daily_kwh = round(total_annual_kwh / 365.0, 1)
    hourly_sample = calculate_diurnal_curve(avg_daily_kwh, capacity)
    
    if ml1_bundle:
        model_status = "Trained ML1 Active (HistGradientBoostingRegressor)"
        model_name = "ML1 HistGradientBoosting + NASA POWER Baseline"
        is_demo = False
        explanation = (
            f"Active model: ML1 HistGradientBoostingRegressor (ML1_Normal_Generation_Model.pkl) "
            f"coupled with multi-year regional NASA POWER solar irradiance records for {division} division. "
            f"ML1 point prediction: {raw_ml1_pred:.4f} (test-bench 20W module)."
        )
        limitations = (
            "ML1 Output Unit Notice: The ML1 model target represents a 20W test-bench solar panel point reading "
            "(hypothesized Wh per 30-second interval) and has not been validated for direct household-scale kWh conversion. "
            "To maintain engineering precision, household kWh totals are calibrated using validated regional NASA POWER PSH."
        )
    else:
        model_status = "Physics Baseline (NASA POWER Agroclimatology)"
        model_name = "NASA POWER Empirical Baseline"
        is_demo = False
        explanation = (
            f"Calculations derived from multi-year NASA POWER solar resource data for {division} division "
            f"(annual average {round(sum(monthly_psh)/12.0, 2)} PSH/day) with standard system performance ratio PR={pr:.2f}."
        )
        limitations = (
            "Engineering Baseline Notice: Estimations represent physics-based calculations from NASA POWER "
            "solar irradiance records. Trained ML1 model is currently offline."
        )

    return GenerationPredictionResponse(
        system_capacity_kwp=capacity,
        division=division,
        annual_generation_kwh=round(total_annual_kwh, 1),
        average_daily_generation_kwh=avg_daily_kwh,
        monthly_breakdown=monthly_breakdown,
        hourly_sample_profile=hourly_sample,
        model_status=model_status,
        model_name=model_name,
        is_demo=is_demo,
        data_source=f"NASA POWER Meteorological Baseline & ML1 ({division})",
        prediction_explanation=explanation,
        limitations_notice=limitations,
        raw_ml1_prediction=raw_ml1_pred,
        ml1_unit_note=ml1_unit_note
    )
