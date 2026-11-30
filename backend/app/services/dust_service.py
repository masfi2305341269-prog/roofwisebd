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
from app.schemas.dust import DustPredictionResponse


def analyze_panel_image(image_path: Path) -> DustPredictionResponse:
    # 1. Inspect image dimensions and apply safe thumbnailing
    try:
        with Image.open(image_path) as im:
            width, height = im.size
            # Pre-scale if dimensions exceed 1024px to prevent memory spike on high-res camera photos
            if width > 1024 or height > 1024:
                im.thumbnail((1024, 1024))
            im_rgb = im.convert("RGB")
            stat = ImageStat.Stat(im_rgb)
            mean_brightness = sum(stat.mean) / 3.0
            variance = sum(stat.var) / 3.0
    except Exception as e:
        raise ValueError(f"Unable to read image file: {str(e)}")

    # 2. Run trained ML2 two-stage pipeline
    ml_res = ml_models.predict_ml2_panel(image_path)

    if ml_res:
        classification = ml_res["classification"]
        model_score = ml_res["model_score"]
        model_status = ml_res["model_status"]
        is_demo = False
        explanation = ml_res["explanation"]

        if classification == "Non-Solar":
            recommendation = (
                "The uploaded photo does not appear to be a solar panel. "
                "The gatekeeper MobileNetV2 filtered this image out to prevent false dust readings."
            )
            tip = (
                "Inspection Guidance: Please upload a clear photo showing the surface cells of your "
                "rooftop solar panels from 1–2 meters away under daylight conditions."
            )
        elif classification == "Dusty":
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
        model_status=model_status,
        cleaning_recommendation=recommendation,
        maintenance_tip=tip,
        is_demo=is_demo,
        explanation=explanation
    )
