"""
RoofwiseBD ML Model Registry & Runtime Service
-----------------------------------------------
Loads and serves the 3 core trained machine learning models:
1. ML1: Solar Generation Model (HistGradientBoostingRegressor)
2. ML2: Solar Panel Inspection & Dust Detection (MobileNetV2 Gatekeeper + EfficientNetB0 Soiling Classifier)
3. ML3: Rooftop Solar Potential Model (Random Forest Regressor)

Loads weights once at application startup into memory.
"""

import logging
import os
import sys
import tempfile
from pathlib import Path
from typing import Dict, Any, Optional, Tuple
import numpy as np
import pandas as pd
from PIL import Image

from app.core.config import settings

logger = logging.getLogger(__name__)


def _ensure_model_file(local_path: Path, relative_subpath: str, explicit_url: str = "") -> Path:
    """
    Ensure a model weight file exists locally, downloading it from remote storage
    if absent and a URL (explicit or via MODEL_BASE_URL) is configured.
    Uses atomic temp-file replacement so multi-worker startup stays safe.
    """
    if local_path.exists() and local_path.stat().st_size > 0:
        return local_path

    base_url = getattr(settings, "MODEL_BASE_URL", "").strip().rstrip("/")
    url = (explicit_url or "").strip() or (f"{base_url}/{relative_subpath}" if base_url else "")
    if not url:
        return local_path

    local_path.parent.mkdir(parents=True, exist_ok=True)
    tmp_path: Optional[Path] = None
    try:
        import httpx
        logger.info(f"Downloading missing model artifact {relative_subpath} from configured remote URL...")
        with tempfile.NamedTemporaryFile(dir=local_path.parent, prefix=f".{local_path.name}.", suffix=".tmp", delete=False) as tmp:
            tmp_path = Path(tmp.name)
            with httpx.stream("GET", url, follow_redirects=True, timeout=180.0) as resp:
                resp.raise_for_status()
                for chunk in resp.iter_bytes(chunk_size=1024 * 1024):
                    if chunk:
                        tmp.write(chunk)
        os.replace(tmp_path, local_path)
        logger.info(f"Downloaded model artifact to {local_path}")
    except Exception as e:
        logger.error(f"Failed downloading model artifact {relative_subpath}: {e}")
        if tmp_path and tmp_path.exists():
            try:
                tmp_path.unlink()
            except OSError:
                pass
    return local_path

# Model Holder Singletons
_ML1_BUNDLE: Optional[Dict[str, Any]] = None
_ML2_GATEKEEPER = None
_ML2_SOILING = None
_ML2_EVAL_TRANSFORM = None
_ML3_MODEL = None
_ML3_FEATURES = None


def load_ml1_model():
    """Load ML1 HistGradientBoostingRegressor model bundle."""
    global _ML1_BUNDLE
    model_path = _ensure_model_file(
        settings.MODELS_DIR / "generation" / "ML1_Normal_Generation_Model.pkl",
        "generation/ML1_Normal_Generation_Model.pkl",
        settings.ML1_MODEL_URL,
    )
    if not model_path.exists():
        logger.warning(f"ML1 model file not found at {model_path}")
        return None

    try:
        # Compatibility shim for scikit-learn CyHalfSquaredError unpickling
        import sklearn._loss._loss
        sys.modules['_loss'] = sklearn._loss._loss

        import joblib
        bundle = joblib.load(str(model_path))

        # Compatibility patch for SimpleImputer in newer scikit-learn versions
        imputer = bundle.get("imputer")
        if imputer and not hasattr(imputer, "_fill_dtype"):
            imputer._fill_dtype = getattr(imputer, "_fit_dtype", np.float64)

        _ML1_BUNDLE = bundle
        logger.info("Successfully loaded ML1 Solar Generation Model (HistGradientBoostingRegressor)")
        return _ML1_BUNDLE
    except Exception as e:
        logger.error(f"Error loading ML1 model: {e}", exc_info=True)
        return None


def get_ml1_bundle():
    global _ML1_BUNDLE
    if _ML1_BUNDLE is None:
        load_ml1_model()
    return _ML1_BUNDLE


def predict_ml1_point(
    temp_c: float = 28.5,
    wind_speed: float = 1.2,
    humidity: float = 65.0,
    pressure: float = 1012.0,
    ideal_irradiance: float = 600.0,
    module_irradiance: float = 580.0,
    hour: int = 12,
    month: int = 5,
    day_of_year: int = 135
) -> Optional[Dict[str, Any]]:
    """Runs a single point inference through ML1 normal generation model."""
    bundle = get_ml1_bundle()
    if not bundle:
        return None

    try:
        model = bundle["model"]
        imputer = bundle["imputer"]
        features = bundle["features"]

        row = {
            "Clean Temperature": temp_c,
            "Wind Speed": wind_speed,
            "Humidity": humidity,
            "Air Pressure": pressure,
            "Ideal_Irradiance": ideal_irradiance,
            "Clean_Module_Irradiance": module_irradiance,
            "Hour": hour,
            "Month": month,
            "DayOfYear": day_of_year
        }

        df = pd.DataFrame([row])
        X_imp = imputer.transform(df[features])
        pred = float(model.predict(X_imp)[0])

        return {
            "model_name": "ML1_Normal_Generation_Model",
            "algorithm": "HistGradientBoostingRegressor",
            "raw_point_prediction": round(pred, 5),
            "reference_panel_watt": 20,
            "interval_seconds": 30,
            "spike_threshold": float(bundle.get("spike_threshold", 0.165)),
            "unit_note": "Wh per 30-second interval (hypothesized for 20W reference test panel; unscaled)",
            "household_scaling_validated": False
        }
    except Exception as e:
        logger.error(f"Inference error in ML1: {e}")
        return None


def load_ml2_models():
    """Load ML2 Gatekeeper (MobileNetV2) and Soiling Classifier (EfficientNetB0)."""
    global _ML2_GATEKEEPER, _ML2_SOILING, _ML2_EVAL_TRANSFORM
    dust_dir = settings.MODELS_DIR / "dust"
    gate_path = _ensure_model_file(
        dust_dir / "gatekeeper_mobilenet_v2.pt",
        "dust/gatekeeper_mobilenet_v2.pt",
        settings.ML2_GATEKEEPER_URL,
    )
    eff_path = _ensure_model_file(
        dust_dir / "ml2_final_best_model.pt",
        "dust/ml2_final_best_model.pt",
        settings.ML2_SOILING_URL,
    )

    try:
        import torch
        import torch.nn as nn
        from torchvision import models, transforms

        # Cap PyTorch CPU threads to minimize per-thread MKL/OMP RSS spikes on 512 MB Render Free
        try:
            torch.set_num_threads(1)
            torch.set_num_interop_threads(1)
        except RuntimeError:
            pass

        device = torch.device("cpu")

        _ML2_EVAL_TRANSFORM = transforms.Compose([
            transforms.Resize((224, 224)),
            transforms.ToTensor(),
            transforms.Normalize(mean=[0.485, 0.456, 0.406], std=[0.229, 0.224, 0.225])
        ])

        # 1. Gatekeeper MobileNetV2
        if gate_path.exists():
            gate_model = models.mobilenet_v2(weights=None)
            in_features = gate_model.classifier[-1].in_features
            gate_model.classifier = nn.Sequential(
                nn.Dropout(p=0.3),
                nn.Linear(in_features, 1)
            )
            state = torch.load(str(gate_path), map_location=device)
            if isinstance(state, dict):
                state = state.get("model_state_dict", state.get("state_dict", state))
            gate_model.load_state_dict(state)
            gate_model.eval()
            _ML2_GATEKEEPER = gate_model
            logger.info("Loaded ML2 Gatekeeper Model (MobileNetV2)")
        else:
            logger.warning(f"Gatekeeper checkpoint not found at {gate_path}")

        # 2. Soiling Classifier EfficientNetB0
        if eff_path.exists():
            eff_model = models.efficientnet_b0(weights=None)
            in_features = eff_model.classifier[-1].in_features
            eff_model.classifier = nn.Sequential(
                nn.Dropout(p=0.35),
                nn.Linear(in_features, 1)
            )
            state = torch.load(str(eff_path), map_location=device)
            if isinstance(state, dict):
                state = state.get("model_state_dict", state.get("state_dict", state))
            eff_model.load_state_dict(state)
            eff_model.eval()
            _ML2_SOILING = eff_model
            logger.info("Loaded ML2 Soiling Classifier Model (EfficientNetB0)")
        else:
            logger.warning(f"ML2 Soiling checkpoint not found at {eff_path}")

    except Exception as e:
        logger.error(f"Error loading ML2 models: {e}", exc_info=True)


def get_ml2_models():
    global _ML2_GATEKEEPER, _ML2_SOILING
    if _ML2_GATEKEEPER is None or _ML2_SOILING is None:
        load_ml2_models()
    return _ML2_GATEKEEPER, _ML2_SOILING


def predict_ml2_panel(image_path: Path) -> Optional[Dict[str, Any]]:
    """
    Two-stage inspection pipeline:
    1. Gatekeeper checks if the image contains a solar panel.
    2. Soiling Classifier (EfficientNetB0) categorizes as Clean vs Dusty.
    """
    global _ML2_EVAL_TRANSFORM
    gate_model, soiling_model = get_ml2_models()

    if soiling_model is None:
        return None

    try:
        import torch
        from app.core.image_utils import _convert_to_rgb
        with Image.open(image_path) as im:
            if getattr(im, "n_frames", 1) > 1:
                im.seek(0)
            if im.size[0] > 1024 or im.size[1] > 1024:
                im.thumbnail((1024, 1024), Image.Resampling.LANCZOS)
            im_rgb = _convert_to_rgb(im)
            width, height = im_rgb.size
            img_tensor = _ML2_EVAL_TRANSFORM(im_rgb).unsqueeze(0)

        with torch.no_grad():
            # Stage 1: Gatekeeper
            is_solar_panel = True
            gate_score = 1.0
            if gate_model is not None:
                gate_out = torch.sigmoid(gate_model(img_tensor)).item()
                gate_score = round(gate_out, 4)
                # Gatekeeper threshold: 0.70 from ML2_Model_Metadata.json
                is_solar_panel = gate_out >= 0.70

            if not is_solar_panel:
                return {
                    "is_solar_panel": False,
                    "gatekeeper_score": gate_score,
                    "classification": "Non-Solar",
                    "model_score": gate_score,
                    "soiling_probability": None,
                    "image_width": width,
                    "image_height": height,
                    "model_status": "Trained ML2 Active (Gatekeeper Filtered)",
                    "architecture": "MobileNetV2 Gatekeeper",
                    "explanation": (
                        f"Gatekeeper MobileNetV2 determined this image is not a solar panel "
                        f"(solar confidence: {gate_score * 100:.1f}%, threshold 70%)."
                    )
                }

            # Stage 2: EfficientNetB0 Soiling Classifier
            soiling_out = torch.sigmoid(soiling_model(img_tensor)).item()
            # Threshold: 0.44 from ML2_Model_Metadata.json
            threshold = 0.44
            is_dirty = soiling_out >= threshold

            classification = "Dusty" if is_dirty else "Clean"
            confidence = soiling_out if is_dirty else (1.0 - soiling_out)

            return {
                "is_solar_panel": True,
                "gatekeeper_score": gate_score,
                "classification": classification,
                "model_score": round(confidence, 4),
                "soiling_probability": round(soiling_out, 4),
                "image_width": width,
                "image_height": height,
                "model_status": "Trained ML2 Active (EfficientNetB0 + Gatekeeper)",
                "architecture": "MobileNetV2 Gatekeeper + EfficientNetB0 Classifier",
                "explanation": (
                    f"Two-stage pipeline: Verified solar panel via MobileNetV2 ({gate_score * 100:.1f}%), "
                    f"then classified as {classification} via EfficientNetB0 (soiling probability: {soiling_out * 100:.1f}%)."
                )
            }
    except Exception as e:
        logger.error(f"Inference error in ML2: {e}")
        return None


def load_ml3_model():
    """Load ML3 Random Forest Regressor and feature columns if present."""
    global _ML3_MODEL, _ML3_FEATURES
    roof_dir = settings.MODELS_DIR / "rooftop"

    # Prioritize compact model (14.2 MB) if present locally or requested via URL
    compact_file = roof_dir / "best_ml3_rf_compact.joblib"
    orig_file = roof_dir / "best_ml3_rf.joblib"
    use_compact = compact_file.exists() or "compact" in (settings.ML3_MODEL_URL or "").lower()
    target_local = compact_file if use_compact else orig_file
    rel_subpath = "rooftop/best_ml3_rf_compact.joblib" if use_compact else "rooftop/best_ml3_rf.joblib"

    model_path = _ensure_model_file(
        target_local,
        rel_subpath,
        settings.ML3_MODEL_URL,
    )
    if not model_path.exists() and orig_file.exists():
        model_path = orig_file

    features_path = _ensure_model_file(
        roof_dir / "ml3_feature_cols.joblib",
        "rooftop/ml3_feature_cols.joblib",
        settings.ML3_FEATURES_URL,
    )

    if not model_path.exists() or not features_path.exists():
        logger.warning(f"ML3 model files not found in {roof_dir}")
        return None, None

    try:
        import joblib
        _ML3_MODEL = joblib.load(str(model_path))
        _ML3_FEATURES = joblib.load(str(features_path))
        model_desc = "Compact Random Forest (30 trees)" if "compact" in model_path.name else "Random Forest"
        logger.info(f"Successfully loaded ML3 Rooftop Potential Model ({model_desc})")
        return _ML3_MODEL, _ML3_FEATURES
    except Exception as e:
        logger.error(f"Error loading ML3 model: {e}", exc_info=True)
        return None, None


def get_ml3_models():
    global _ML3_MODEL, _ML3_FEATURES
    if _ML3_MODEL is None or _ML3_FEATURES is None:
        load_ml3_model()
    return _ML3_MODEL, _ML3_FEATURES


def predict_ml3_rooftop(
    surface_area: float,
    building_type: str = "single family residential",
    tilt: float = 23.0,
    building_height: float = 12.0,
    capacity_factor: float = 1350.0
) -> Optional[Dict[str, Any]]:
    """
    Computes ML3 Random Forest rooftop energy potential (kWh/year).
    Preserves exact feature engineering from ML3 notebook.
    """
    rf_model, saved_features = get_ml3_models()
    if rf_model is None or saved_features is None:
        return None

    try:
        # Base input
        row = {
            "Surface_area": float(surface_area),
            "Assumed_building_type": str(building_type).lower(),
            "Estimated_tilt": float(tilt),
            "Estimated_building_height": float(building_height),
            "Estimated_capacity_factor": float(capacity_factor)
        }

        sub = pd.DataFrame([row])

        # Exact engineered features
        sub["area_x_cf"] = sub["Surface_area"] * sub["Estimated_capacity_factor"]
        sub["tilt_x_cf"] = sub["Estimated_tilt"] * sub["Estimated_capacity_factor"]
        sub["height_per_area"] = sub["Estimated_building_height"] / (sub["Surface_area"] + 1.0)

        # One-hot encoding
        all_features = [
            "Surface_area",
            "Assumed_building_type",
            "Estimated_tilt",
            "Estimated_building_height",
            "Estimated_capacity_factor",
            "area_x_cf",
            "tilt_x_cf",
            "height_per_area"
        ]

        X = pd.get_dummies(sub[all_features], columns=["Assumed_building_type"], drop_first=False)
        # Align with training columns
        X = X.reindex(columns=saved_features, fill_value=0)

        prediction = float(rf_model.predict(X)[0])

        return {
            "model_name": "best_ml3_rf",
            "algorithm": "RandomForestRegressor",
            "predicted_energy_potential_kwh_per_year": round(prediction, 1),
            "feature_inputs": {
                "Surface_area_sqm": surface_area,
                "Assumed_building_type": building_type,
                "Estimated_tilt_deg": tilt,
                "Estimated_building_height_m": building_height,
                "Estimated_capacity_factor": capacity_factor
            },
            "status": "loaded"
        }
    except Exception as e:
        logger.error(f"Inference error in ML3: {e}")
        return None


def load_all_models():
    """Triggered on FastAPI startup to preload models appropriate for SERVICE_ROLE."""
    role = getattr(settings, "SERVICE_ROLE", "core").lower()
    logger.info(f"Pre-loading RoofwiseBD ML models for SERVICE_ROLE={role}...")
    if role == "dust":
        load_ml2_models()
    else:
        load_ml1_model()
        load_ml3_model()
        # In monolithic/dev mode without DUST_SERVICE_URL, load ML2 locally if available
        if not getattr(settings, "DUST_SERVICE_URL", ""):
            load_ml2_models()
    logger.info("Pre-loading RoofwiseBD ML models complete.")
