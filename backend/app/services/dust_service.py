"""
RoofwiseBD Solar Panel Dust & Soiling Detection Service
-------------------------------------------------------
Two-stage deep learning pipeline:
1. Gatekeeper (MobileNetV2): Verifies whether the input is a usable photovoltaic panel photo.
2. Soiling Classifier (EfficientNetB0): Estimates soiling probability and maps it into
   Low / Medium / Heavy tiers with configurable power-loss & maintenance rules.
"""

from pathlib import Path
from typing import Any, Dict, List, Optional
from PIL import Image, ImageStat

from app.core.config import settings
from app.core import ml_models
from app.core.image_utils import assess_surface_inspection_suitability
from app.schemas.dust import DustPredictionResponse
from app.services.dust_rules_store import get_dust_rules


def map_soiling_to_tier(soiling_prob: Optional[float], classification: str) -> str:
    """
    Map raw EfficientNetB0 soiling probability cleanly into 'low', 'medium', or 'heavy'
    while respecting the validated 0.44 Clean/Dusty boundary.
    """
    if soiling_prob is not None:
        if soiling_prob < 0.44:
            return "low"
        if soiling_prob < 0.78:
            return "medium"
        return "heavy"
    return "medium" if classification == "Dusty" else "low"


def compute_estimated_energy_loss(
    loss_pct_min: float,
    loss_pct_max: float,
    expected_generation_kwh: Optional[float] = None,
    system_capacity_kwp: Optional[float] = None,
) -> Optional[Dict[str, Any]]:
    """
    Compute estimated kWh energy loss range from either explicit expected generation (kWh)
    or system capacity (kWp) using the Bangladesh NASA POWER + ML1 baseline assumptions.
    """
    if expected_generation_kwh is not None and expected_generation_kwh > 0:
        baseline = float(expected_generation_kwh)
        min_kwh = round(baseline * (loss_pct_min / 100.0), 2)
        max_kwh = round(baseline * (loss_pct_max / 100.0), 2)
        return {
            "baseline_kwh": round(baseline, 2),
            "period_label": "provided expected generation",
            "loss_kwh_min": min_kwh,
            "loss_kwh_max": max_kwh,
            "summary": f"~{min_kwh}–{max_kwh} kWh estimated loss against {round(baseline, 1)} kWh expected generation.",
            "source": "user_expected_generation",
        }

    if system_capacity_kwp is not None and system_capacity_kwp > 0:
        cap = float(system_capacity_kwp)
        avg_psh = sum(settings.DIVISION_MONTHLY_PSH["Dhaka"]) / 12.0
        est_daily_kwh = cap * avg_psh * settings.DEFAULT_SYSTEM_PR
        est_monthly_kwh = est_daily_kwh * 30.0
        monthly_min = round(est_monthly_kwh * (loss_pct_min / 100.0), 2)
        monthly_max = round(est_monthly_kwh * (loss_pct_max / 100.0), 2)
        daily_min = round(est_daily_kwh * (loss_pct_min / 100.0), 2)
        daily_max = round(est_daily_kwh * (loss_pct_max / 100.0), 2)
        return {
            "system_capacity_kwp": round(cap, 2),
            "baseline_kwh": round(est_monthly_kwh, 1),
            "baseline_daily_kwh": round(est_daily_kwh, 2),
            "period_label": "estimated monthly generation (BD baseline)",
            "loss_kwh_min": monthly_min,
            "loss_kwh_max": monthly_max,
            "daily_loss_kwh_min": daily_min,
            "daily_loss_kwh_max": daily_max,
            "summary": (
                f"~{monthly_min}–{monthly_max} kWh/month (~{daily_min}–{daily_max} kWh/day) "
                f"estimated loss for a {round(cap, 2)} kWp system (~{round(est_monthly_kwh, 1)} kWh/mo baseline)."
            ),
            "source": "ml1_bangladesh_capacity_baseline",
        }

    return None


def enrich_dust_response_with_rules(
    resp: DustPredictionResponse,
    expected_generation_kwh: Optional[float] = None,
    system_capacity_kwp: Optional[float] = None,
) -> DustPredictionResponse:
    """
    Apply active Admin-configured dust rules (low/medium/heavy loss % & maintenance steps)
    and optional energy-loss math onto a DustPredictionResponse. Works both locally and on
    Core API responses proxied from the Dust microservice.
    """
    if resp.classification in ("Non-Solar", "Indeterminate") or not resp.is_solar_panel:
        # Ensure invalid or unusable photos never carry misleading loss % estimates
        resp.dust_level = None
        resp.estimated_loss_pct_min = None
        resp.estimated_loss_pct_max = None
        resp.estimated_energy_loss = None
        if resp.classification == "Non-Solar":
            resp.is_solar_panel = False
            resp.urgency = "Valid Solar Photo Required"
            resp.estimated_loss_summary = "Not estimated — uploaded photo did not pass solar panel verification."
            if not resp.maintenance_steps:
                resp.maintenance_steps = [
                    "Point the camera directly at rooftop solar panel cells from 1–2 meters away.",
                    "Avoid indoor backgrounds, diagrams, walls, or heavy tree occlusion.",
                    "Re-upload a clear daylight image showing the PV grid.",
                ]
        else:
            resp.is_solar_panel = True
            resp.urgency = "Clearer Close-Up Required"
            resp.estimated_loss_summary = "Not estimated — image quality/framing was unsuitable for surface inspection."
            if not resp.maintenance_steps:
                resp.maintenance_steps = [
                    "Move closer (1–2 meters) so solar cells fill over 70% of the photo.",
                    "Minimize sky or bright roof borders and avoid harsh specular glare.",
                    "Ensure sharp focus (>= 400 px shortest side) and re-submit.",
                ]
        return resp

    rules = get_dust_rules()
    tier = map_soiling_to_tier(resp.soiling_probability, resp.classification)
    rule = getattr(rules, tier)

    energy_loss = compute_estimated_energy_loss(
        rule.loss_pct_min,
        rule.loss_pct_max,
        expected_generation_kwh=expected_generation_kwh,
        system_capacity_kwp=system_capacity_kwp,
    )

    resp.is_solar_panel = True
    resp.dust_level = tier  # type: ignore[assignment]
    if resp.confidence is None:
        resp.confidence = resp.model_score
    resp.estimated_loss_pct_min = rule.loss_pct_min
    resp.estimated_loss_pct_max = rule.loss_pct_max
    resp.estimated_loss_summary = rule.summary
    resp.estimated_energy_loss = energy_loss
    resp.urgency = rule.urgency
    resp.maintenance_steps = list(rule.maintenance_steps)
    return resp


def analyze_panel_image(
    image_path: Path,
    expected_generation_kwh: Optional[float] = None,
    system_capacity_kwp: Optional[float] = None,
) -> DustPredictionResponse:
    # 1. Inspect image dimensions cleanly without allocating unnecessary full-frame stats
    try:
        with Image.open(image_path) as im:
            width, height = im.size
    except Exception as e:
        raise ValueError(f"Unable to read image file: {str(e)}")

    # 2. Run trained ML2 two-stage pipeline
    ml_res = ml_models.predict_ml2_panel(image_path)
    raw_model_score = None
    score_interpretation = None
    uncertainty_reason = None
    image_quality_suitable = None
    gatekeeper_confidence = None
    soiling_probability = None
    is_solar_panel = True
    quality_warnings: List[str] = []

    if ml_res:
        classification = ml_res["classification"]
        model_score = ml_res["model_score"]
        raw_model_score = model_score
        gatekeeper_confidence = ml_res.get("gatekeeper_score")
        soiling_probability = ml_res.get("soiling_probability")
        model_status = ml_res["model_status"]
        is_demo = False
        explanation = ml_res["explanation"]

        if classification == "Non-Solar":
            is_solar_panel = False
            image_quality_suitable = False
            quality_warnings.append(
                "Solar panel gatekeeper confidence was below the 70% cutoff; please upload a clear close-up solar panel photo."
            )
            score_interpretation = (
                "Raw MobileNetV2 gatekeeper sigmoid score (solar panel likeness against 0.70 cutoff; "
                "uncalibrated confidence, not a surface dust probability)."
            )
            recommendation = (
                "The uploaded photo does not appear to be a clear solar panel image. "
                "The gatekeeper model filtered this image out to prevent misleading dust estimates."
            )
            tip = (
                "Inspection Guidance: Please upload a clear photo showing the surface cells of your "
                "rooftop solar panels from 1–2 meters away under daylight conditions."
            )
        else:
            suitability = assess_surface_inspection_suitability(image_path, width, height)
            quality_warnings.extend(suitability.get("warnings", []))
            if not suitability["suitable"]:
                raw_pred = classification
                classification = "Indeterminate"
                image_quality_suitable = False
                uncertainty_reason = "; ".join(suitability["reasons"])
                quality_warnings = list(suitability["reasons"]) + quality_warnings
                model_status = "Trained ML2 Active — Insufficient Image Quality"
                score_interpretation = (
                    f"Raw EfficientNetB0 sigmoid score ({model_score * 100:.1f}% raw '{raw_pred}' lean) "
                    "is outside the close-up training distribution and is NOT a calibrated probability of dust."
                )
                gatekeeper_pct = (gatekeeper_confidence or 0.0) * 100.0
                explanation = (
                    f"MobileNetV2 confirmed solar panels ({gatekeeper_pct:.1f}%), and raw EfficientNetB0 scored "
                    f"'{raw_pred}' ({model_score * 100:.1f}%), but automated suitability checks flagged this image "
                    f"as out-of-distribution or blurry for reliable surface dust inspection ({uncertainty_reason}). "
                    "No confident Clean/Dusty verdict or power-loss estimate is issued."
                )
                recommendation = (
                    "Insufficient image quality for reliable surface dust assessment — no cleaning recommendation issued. "
                    "Please upload a clearer close-up photo of individual solar panel surfaces before making a cleaning decision."
                )
                tip = (
                    "Take a sharp close-up photo of 1–3 panels from ~1–2 meters away so the photovoltaic cells "
                    "fill most of the frame (>70%), minimize sky or white roof background, avoid harsh glare, "
                    "and upload an image with at least 400 px shortest side."
                )
            elif classification == "Dusty":
                image_quality_suitable = True
                score_interpretation = (
                    "Raw EfficientNetB0 soiling sigmoid score around the 0.44 validation threshold "
                    "(uncalibrated model confidence, not a calibrated real-world probability of dust)."
                )
                tier = map_soiling_to_tier(soiling_probability, classification)
                if tier == "heavy":
                    recommendation = (
                        "Heavy dust or grime accumulation detected by the EfficientNetB0 model. "
                        "Estimated power loss may reach ~15%–30%+ under steady irradiance (higher if sticky grime "
                        "or bird droppings persist). Urgent cleaning within 24–48 hours is recommended."
                    )
                else:
                    recommendation = (
                        "Moderate dust accumulation detected by the EfficientNetB0 model (~5%–15% estimated power loss). "
                        "Prompt cleaning within 3–5 days is recommended."
                    )
                tip = (
                    "Best Practice: Clean panels in the early morning (before 8:00 AM) or after sunset "
                    "using a soft sponge, squeegee, and clean water. Avoid spraying cold water onto hot panels under midday sun."
                )
            else:
                image_quality_suitable = True
                score_interpretation = (
                    "Raw EfficientNetB0 clean-class confidence score derived from 1 - P(soiling) around the 0.44 threshold "
                    "(uncalibrated model confidence, not a calibrated real-world probability of dust)."
                )
                recommendation = (
                    "The panel surface appears clean (~0%–5% estimated residual optical loss). "
                    "Photovoltaic cells are operating near optimal optical transmission."
                )
                tip = (
                    "Routine Maintenance: Perform visual inspection once a month. Re-check after sandstorms, "
                    "heavy nearby construction, or extended dry seasons."
                )
    else:
        # Fallback heuristic if models are not loaded
        with Image.open(image_path) as im:
            if im.size[0] > 1024 or im.size[1] > 1024:
                im.thumbnail((1024, 1024), Image.Resampling.LANCZOS)
            stat = ImageStat.Stat(im.convert("RGB"))
            mean_brightness = sum(stat.mean) / 3.0
            variance = sum(stat.var) / 3.0
        classification = "Dusty" if (variance < 1400 or mean_brightness < 90) else "Clean"
        model_score = 0.82 if classification == "Dusty" else 0.88
        soiling_probability = 0.65 if classification == "Dusty" else 0.12
        gatekeeper_confidence = 0.90
        model_status = "Model Not Connected (Heuristic Fallback)"
        is_demo = True
        explanation = (
            "Demonstration Heuristic: ML2 model checkpoints were not found in models/dust/. "
            "Operating in fallback heuristic mode."
        )
        recommendation = "Estimated condition based on demo heuristic fallback (connect ML2 weights for full vision inference)."
        tip = "Clean panels during cool morning hours using clean water and a soft sponge."

    resp = DustPredictionResponse(
        filename=image_path.name,
        image_width=width,
        image_height=height,
        classification=classification,
        is_solar_panel=is_solar_panel,
        gatekeeper_confidence=gatekeeper_confidence,
        confidence=model_score,
        soiling_probability=soiling_probability,
        quality_warnings=quality_warnings,
        model_score=model_score,
        raw_model_score=raw_model_score,
        score_interpretation=score_interpretation,
        uncertainty_reason=uncertainty_reason,
        image_quality_suitable=image_quality_suitable,
        model_status=model_status,
        cleaning_recommendation=recommendation,
        maintenance_tip=tip,
        is_demo=is_demo,
        explanation=explanation,
    )
    return enrich_dust_response_with_rules(
        resp,
        expected_generation_kwh=expected_generation_kwh,
        system_capacity_kwp=system_capacity_kwp,
    )
