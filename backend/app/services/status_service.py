"""
RoofwiseBD System & Model Status Service
----------------------------------------
Scans the filesystem to dynamically report ML model readiness, weights detection,
and raw dataset directory file statistics.
"""

from pathlib import Path
import sys
from app.core.config import settings
from app.core.tariffs import ACTIVE_SCHEDULE_KEY, BERC_TARIFF_SCHEDULES
from app.schemas.status import (
    SystemStatusResponse,
    ModelRegistryItem,
    DatasetRegistryItem
)

def inspect_system_status() -> SystemStatusResponse:
    models_dir = settings.MODELS_DIR
    data_dir = settings.DATA_DIR / "raw"
    
    # 1. Inspect ML 1: Solar Generation (HistGradientBoostingRegressor)
    gen_dir = models_dir / "generation"
    gen_file_pkl = gen_dir / "ML1_Normal_Generation_Model.pkl"
    gen_found = gen_file_pkl.exists()
    gen_weights_path = str(gen_file_pkl) if gen_found else None
    
    model_gen = ModelRegistryItem(
        id="ml-1-generation",
        name="Solar Electricity Generation Predictor (ML1)",
        target_task="Predict reference solar panel energy point (unscaled; NASA POWER used for kWh)",
        algorithm="HistGradientBoostingRegressor + NASA POWER Baseline",
        framework="Scikit-learn / Joblib",
        status="active_trained" if gen_found else "physics_baseline_active",
        model_file_expected="models/generation/ML1_Normal_Generation_Model.pkl",
        model_file_found=gen_found,
        weights_path=gen_weights_path,
        input_features_planned=[
            "Clean Temperature", "Wind Speed", "Humidity", "Air Pressure",
            "Ideal_Irradiance", "Clean_Module_Irradiance", "Hour", "Month", "DayOfYear"
        ],
        academic_scope="Experimental PV monitoring benchmark (20W module) with NASA POWER validation",
        limitations="Target represents 30-sec interval test-bench reading; not scaled directly to household kWh"
    )

    # 2. Inspect ML 2: Solar Dust Classifier (Gatekeeper MobileNetV2 + EfficientNetB0)
    dust_dir = models_dir / "dust"
    dust_gate_pt = dust_dir / "gatekeeper_mobilenet_v2.pt"
    dust_eff_pt = dust_dir / "ml2_final_best_model.pt"
    dust_local_found = dust_eff_pt.exists()
    dust_remote_configured = bool(getattr(settings, "DUST_SERVICE_URL", ""))
    dust_active = dust_local_found or dust_remote_configured
    dust_weights_path = str(dust_eff_pt) if dust_local_found else (settings.DUST_SERVICE_URL if dust_remote_configured else None)

    model_dust = ModelRegistryItem(
        id="ml-2-dust",
        name="Solar Panel Inspection & Dust Classifier (ML2)",
        target_task="Two-stage: Verify solar panel (Gatekeeper), then classify Clean vs Dusty",
        algorithm="MobileNetV2 Gatekeeper + EfficientNetB0 Soiling Classifier (Dedicated Microservice)" if dust_remote_configured else "MobileNetV2 Gatekeeper + EfficientNetB0 Soiling Classifier",
        framework="PyTorch / Torchvision",
        status="active_trained" if dust_active else "not_connected",
        model_file_expected="models/dust/ml2_final_best_model.pt & gatekeeper_mobilenet_v2.pt",
        model_file_found=dust_active,
        weights_path=dust_weights_path,
        input_features_planned=["224x224x3 RGB normalized image tensor"],
        academic_scope="SolNet Clean & Dusty Solar Panel Image Dataset + Non-Solar Gatekeeper",
        limitations="Performs whole-image condition classification; does not estimate percentage energy loss"
    )

    # 3. Inspect ML 3: Rooftop Solar Potential (Random Forest)
    roof_dir = models_dir / "rooftop"
    roof_rf_compact = roof_dir / "best_ml3_rf_compact.joblib"
    roof_rf_orig = roof_dir / "best_ml3_rf.joblib"
    roof_rf_joblib = roof_rf_compact if roof_rf_compact.exists() else roof_rf_orig
    roof_cols_joblib = roof_dir / "ml3_feature_cols.joblib"
    roof_found = roof_rf_joblib.exists() and roof_cols_joblib.exists()
    roof_weights_path = str(roof_rf_joblib) if roof_found else None

    algo_desc = "RandomForestRegressor (Compact 30 trees, max_depth=16)" if roof_rf_compact.exists() else "RandomForestRegressor (120 estimators, max_depth=18)"

    model_roof = ModelRegistryItem(
        id="ml-3-rooftop",
        name="Rooftop Solar Potential Estimator (ML3)",
        target_task="Predict annual rooftop solar energy potential (kWh/year)",
        algorithm=algo_desc,
        framework="Scikit-learn / Joblib",
        status="active_trained" if roof_found else "not_connected",
        model_file_expected="models/rooftop/best_ml3_rf_compact.joblib & ml3_feature_cols.joblib",
        model_file_found=roof_found,
        weights_path=roof_weights_path,
        input_features_planned=[
            "Surface_area", "Assumed_building_type", "Estimated_tilt",
            "Estimated_building_height", "Estimated_capacity_factor",
            "area_x_cf", "tilt_x_cf", "height_per_area"
        ],
        academic_scope="Dhaka City Center & Greater Region Rooftop GIS Solar Potential (632k+ buildings)",
        limitations="Trained on urban Dhaka GIS rooftop attributes"
    )

    # 3. Inspect Datasets in data/raw/
    def get_dir_stats(subfolder: Path):
        if not subfolder.exists():
            return False, 0, 0.0
        files = [f for f in subfolder.rglob("*") if f.is_file() and f.name != ".gitkeep"]
        total_size = sum(f.stat().st_size for f in files) / (1024 * 1024)
        return True, len(files), round(total_size, 2)

    datasets = []
    
    # Bangladesh PV
    pv_exists, pv_count, pv_size = get_dir_stats(data_dir / "bangladesh_pv")
    datasets.append(DatasetRegistryItem(
        id="dataset-pv",
        name="Bangladesh PV Monitoring Dataset",
        folder_path="data/raw/bangladesh_pv/",
        exists=pv_exists,
        file_count=pv_count,
        total_size_mb=pv_size,
        status="audited" if pv_count > 0 else "awaiting_files",
        description="Hourly solar generation time-series logs from Bangladesh test setup."
    ))

    # SolNet
    solnet_exists, solnet_count, solnet_size = get_dir_stats(data_dir / "solnet")
    datasets.append(DatasetRegistryItem(
        id="dataset-solnet",
        name="SolNet Clean & Dusty Image Dataset",
        folder_path="data/raw/solnet/",
        exists=solnet_exists,
        file_count=solnet_count,
        total_size_mb=solnet_size,
        status="audited" if solnet_count > 0 else "awaiting_files",
        description="Curated photographic image dataset of clean and dust-coated solar modules."
    ))

    # NASA POWER
    nasa_exists, nasa_count, nasa_size = get_dir_stats(data_dir / "nasa_power")
    datasets.append(DatasetRegistryItem(
        id="dataset-nasa",
        name="NASA POWER Solar & Weather Dataset",
        folder_path="data/raw/nasa_power/",
        exists=nasa_exists,
        file_count=nasa_count,
        total_size_mb=nasa_size,
        status="audited" if nasa_count > 0 else "awaiting_files",
        description="Daily & hourly agroclimatology GHI, DNI, temperature, and wind records for Bangladesh."
    ))

    # Dhaka Rooftop
    rooftop_exists, rooftop_count, rooftop_size = get_dir_stats(data_dir / "dhaka_rooftop")
    datasets.append(DatasetRegistryItem(
        id="dataset-dhaka-rooftop",
        name="Dhaka Rooftop Solar Potential Dataset",
        folder_path="data/raw/dhaka_rooftop/",
        exists=rooftop_exists,
        file_count=rooftop_count,
        total_size_mb=rooftop_size,
        status="audited" if rooftop_count > 0 else "awaiting_files",
        description="GIS polygon building attributes, roof slopes, and areas for urban Dhaka."
    ))

    overall = "Architecture Operational — Ready for Model Weights & Dataset Audit"

    return SystemStatusResponse(
        app_name=settings.PROJECT_NAME,
        version=settings.VERSION,
        python_runtime=f"Python {sys.version.split()[0]}",
        berc_tariff_schedule=BERC_TARIFF_SCHEDULES[ACTIVE_SCHEDULE_KEY]["version"],
        sreda_guideline_active="SREDA Net Metering Guideline 2025",
        models=[model_gen, model_dust, model_roof],
        datasets=datasets,
        overall_readiness=overall
    )
