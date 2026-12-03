"""
RoofwiseBD Solar Panel Dust & Soiling Detection Service
-------------------------------------------------------
Two-stage deep learning pipeline:
1. Gatekeeper (MobileNetV2): Verifies if the input image is an authentic photovoltaic panel.
2. Soiling Classifier (EfficientNetB0): Evaluates panel cleanliness (Clean vs Dusty).
"""

from pathlib import Path
from PIL import Image, ImageStat
from app.core.config import settings
from app.core import ml_models
from app.core.image_utils import assess_surface_inspection_suitability
from app.schemas.dust import DustPredictionResponse


def analyze_panel_image(image_path: Path) -> DustPredictionResponse:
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

    if ml_res:
        classification = ml_res["classification"]
        model_score = ml_res["model_score"]
        raw_model_score = model_score
        model_status = ml_res["model_status"]
        is_demo = False
        explanation = ml_res["explanation"]

        if classification == "Non-Solar":
            image_quality_suitable = False
            score_interpretation = (
                "Raw MobileNetV2 gatekeeper sigmoid score (solar panel likeness against 0.70 cutoff; "
                "uncalibrated confidence, not a surface dust probability)."
            )
            recommendation = (
                "The uploaded photo does not appear to be a solar panel. "
                "The gatekeeper MobileNetV2 filtered this image out to prevent false dust readings."
            )
            tip = (
                "Inspection Guidance: Please upload a clear photo showing the surface cells of your "
                "rooftop solar panels from 1–2 meters away under daylight conditions."
            )
        else:
            suitability = assess_surface_inspection_suitability(image_path, width, height)
            if not suitability["suitable"]:
                raw_pred = classification
                classification = "Indeterminate"
                image_quality_suitable = False
                uncertainty_reason = "; ".join(suitability["reasons"])
                model_status = "Trained ML2 Active — Insufficient Image Quality"
                score_interpretation = (
                    f"Raw EfficientNetB0 sigmoid score ({model_score * 100:.1f}% raw '{raw_pred}' lean) "
                    "is outside the close-up training distribution and is NOT a calibrated probability of dust."
                )
                gatekeeper_pct = (ml_res.get("gatekeeper_score") or 0.0) * 100.0
                explanation = (
                    f"MobileNetV2 confirmed solar panels ({gatekeeper_pct:.1f}%), and raw EfficientNetB0 scored "
                    f"'{raw_pred}' ({model_score * 100:.1f}%), but automated suitability checks flagged this image "
                    f"as out-of-distribution for reliable surface dust inspection ({uncertainty_reason}). "
                    "No confident Clean/Dusty decision or cleaning advice is issued."
                )
                recommendation = (
                    "Insufficient image quality for reliable surface dust assessment — no cleaning recommendation issued. "
                    "Wide-angle, distant, blurry, or sky-heavy rooftop photos cannot distinguish surface dust from cell spacing. "
                    "Please take a closer photo focusing directly on the panel surface."
                )
                tip = (
                    "Take a close-up photo of 1–3 panels from ~1–2 meters away so the photovoltaic cells "
                    "fill most of the frame (>70%), minimize sky or white roof background, avoid harsh glare, "
                    "and upload an image with at least 400 px shortest side."
                )
            elif classification == "Dusty":
                image_quality_suitable = True
                score_interpretation = (
                    "Raw EfficientNetB0 soiling sigmoid score around the 0.44 validation threshold "
                    "(uncalibrated model confidence, not a calibrated real-world probability of dust)."
                )
                recommendation = (
                    "Dust and particulate accumulation detected by the EfficientNetB0 model. "
                    "Cleaning is recommended within 3–5 days. In dry Bangladesh conditions, "
                    "uncleaned dust can reduce energy harvest by 8% to 18%."
                )
                tip = (
                    "Best Practice: Clean panels in the early morning (before 8:00 AM) or after sunset "
                    "using a soft sponge, squeegee, and clean water. Avoid cleaning hot panels under peak sunlight."
                )
            else:
                image_quality_suitable = True
                score_interpretation = (
                    "Raw EfficientNetB0 clean-class confidence score derived from 1 - P(soiling) around the 0.44 threshold "
                    "(uncalibrated model confidence, not a calibrated real-world probability of dust)."
                )
                recommendation = (
                    "The panel surface appears clean and unobstructed. Photovoltaic cells are operating "
                    "at optimal optical transmission."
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
        model_status = "Model Not Connected (Heuristic Fallback)"
        is_demo = True
        explanation = (
            "Demonstration Heuristic: ML2 model checkpoints were not found in models/dust/. "
            "Operating in fallback heuristic mode."
        )
        recommendation = "Cleaning recommended based on demo heuristic."
        tip = "Clean panels during cool morning hours."

    return DustPredictionResponse(
        filename=image_path.name,
        image_width=width,
        image_height=height,
        classification=classification,
        model_score=model_score,
        raw_model_score=raw_model_score,
        score_interpretation=score_interpretation,
        uncertainty_reason=uncertainty_reason,
        image_quality_suitable=image_quality_suitable,
        model_status=model_status,
        cleaning_recommendation=recommendation,
        maintenance_tip=tip,
        is_demo=is_demo,
        explanation=explanation
    )
