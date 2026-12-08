import io
import glob
from pathlib import Path
import pytest
from fastapi.testclient import TestClient
from PIL import Image, ImageFilter

from app.core.config import settings
from app.core import ml_models
from app.services import dust_rules_store
from main import app


def _jpeg_bytes(size=(600, 600), color=(30, 60, 110)) -> bytes:
    buf = io.BytesIO()
    im = Image.new("RGB", size, color)
    im.save(buf, format="JPEG", quality=92)
    return buf.getvalue()


@pytest.fixture(autouse=True)
def _isolate_rules_and_logs(tmp_path, monkeypatch):
    monkeypatch.setattr(dust_rules_store, "DEFAULT_RULES_PATH", tmp_path / "dust_rules.json")
    dust_rules_store.clear_in_memory_logs()
    monkeypatch.setattr(settings, "DUST_SERVICE_URL", "")
    yield
    dust_rules_store.reset_dust_rules()
    dust_rules_store.clear_in_memory_logs()


@pytest.mark.parametrize(
    "soiling_prob,expected_tier,expected_min,expected_max,expected_class",
    [
        (0.12, "low", 0.0, 5.0, "Clean"),
        (0.58, "medium", 5.0, 15.0, "Dusty"),
        (0.89, "heavy", 15.0, 30.0, "Dusty"),
    ],
)
def test_predict_image_tiers_and_energy_loss(
    monkeypatch, soiling_prob, expected_tier, expected_min, expected_max, expected_class
):
    is_dirty = soiling_prob >= 0.44
    score = soiling_prob if is_dirty else (1.0 - soiling_prob)
    monkeypatch.setattr(
        ml_models,
        "predict_ml2_panel",
        lambda _p: {
            "is_solar_panel": True,
            "gatekeeper_score": 0.96,
            "classification": expected_class,
            "model_score": round(score, 4),
            "soiling_probability": soiling_prob,
            "image_width": 600,
            "image_height": 600,
            "model_status": "Trained ML2 Active (EfficientNetB0 + Gatekeeper)",
            "architecture": "MobileNetV2 Gatekeeper + EfficientNetB0 Classifier",
            "explanation": "mocked two-stage result",
        },
    )

    client = TestClient(app)
    res = client.post(
        "/api/v1/dust/predict-image",
        files={"file": ("panel.jpg", _jpeg_bytes(), "image/jpeg")},
        data={"expected_generation_kwh": "500", "system_capacity_kwp": "5.0"},
    )
    assert res.status_code == 200
    body = res.json()
    assert body["is_solar_panel"] is True
    assert body["classification"] == expected_class
    assert body["dust_level"] == expected_tier
    assert body["estimated_loss_pct_min"] == expected_min
    assert body["estimated_loss_pct_max"] == expected_max
    assert len(body["maintenance_steps"]) >= 3
    assert body["estimated_energy_loss"] is not None
    assert body["estimated_energy_loss"]["loss_kwh_min"] == pytest.approx(500.0 * expected_min / 100.0, abs=0.05)
    assert body["estimated_energy_loss"]["loss_kwh_max"] == pytest.approx(500.0 * expected_max / 100.0, abs=0.05)


def test_predict_image_non_solar_and_blurry_handling(monkeypatch):
    client = TestClient(app)

    # 1. Non-Solar rejection returns clean 200 without crashing
    monkeypatch.setattr(
        ml_models,
        "predict_ml2_panel",
        lambda _p: {
            "is_solar_panel": False,
            "gatekeeper_score": 0.14,
            "classification": "Non-Solar",
            "model_score": 0.14,
            "soiling_probability": None,
            "image_width": 600,
            "image_height": 600,
            "model_status": "Trained ML2 Active (Gatekeeper Filtered)",
            "architecture": "MobileNetV2 Gatekeeper",
            "explanation": "filtered non-solar",
        },
    )
    res_ns = client.post("/api/v1/dust/predict-image", files={"file": ("not_solar.jpg", _jpeg_bytes(), "image/jpeg")})
    assert res_ns.status_code == 200
    b_ns = res_ns.json()
    assert b_ns["is_solar_panel"] is False
    assert b_ns["classification"] == "Non-Solar"
    assert b_ns["dust_level"] is None
    assert b_ns["estimated_loss_pct_min"] is None
    assert "solar panel" in b_ns["cleaning_recommendation"].lower()

    # 2. Heavily blurred photo triggers quality check without crashing
    monkeypatch.setattr(
        ml_models,
        "predict_ml2_panel",
        lambda _p: {
            "is_solar_panel": True,
            "gatekeeper_score": 0.85,
            "classification": "Dusty",
            "model_score": 0.72,
            "soiling_probability": 0.72,
            "image_width": 600,
            "image_height": 600,
            "model_status": "Trained ML2 Active (EfficientNetB0 + Gatekeeper)",
            "architecture": "MobileNetV2 Gatekeeper + EfficientNetB0 Classifier",
            "explanation": "mock",
        },
    )
    # Create image with gentle low-contrast gradient (blurry: 0 < laplacian_var < 25)
    blur_img = Image.new("RGB", (600, 600), (30, 50, 90))
    for y in range(600):
        for x in range(600):
            if (x // 60) % 2 == 0:
                blur_img.putpixel((x, y), (34, 54, 94))
    blur_img = blur_img.filter(ImageFilter.GaussianBlur(radius=12))
    buf = io.BytesIO()
    blur_img.save(buf, format="JPEG", quality=95)

    res_blur = client.post("/api/v1/dust/predict-image", files={"file": ("blurry.jpg", buf.getvalue(), "image/jpeg")})
    assert res_blur.status_code == 200
    b_blur = res_blur.json()
    assert b_blur["classification"] == "Indeterminate"
    assert b_blur["dust_level"] is None
    assert b_blur["estimated_loss_pct_min"] is None
    assert any("blur" in w.lower() for w in b_blur["quality_warnings"])


def test_admin_endpoints_fail_closed_and_support_env_token_and_rules_persistence(monkeypatch):
    client = TestClient(app)

    # 1. Fail closed when ADMIN_PANEL_TOKEN is empty and no session exists
    monkeypatch.setattr(settings, "ADMIN_PANEL_TOKEN", "")
    assert client.get("/api/v1/admin/models-artifacts").status_code == 401
    assert client.get("/api/v1/admin/dust-logs").status_code == 401
    assert client.get("/api/v1/admin/dust-rules").status_code == 401

    # 2. Reject invalid token when ADMIN_PANEL_TOKEN is configured
    monkeypatch.setattr(settings, "ADMIN_PANEL_TOKEN", "strong_test_admin_secret_987")
    assert client.get("/api/v1/admin/models-artifacts", headers={"X-Admin-Token": "wrong"}).status_code == 401

    hdrs = {"X-Admin-Token": "strong_test_admin_secret_987"}

    # 3. Inspect Model & R2 Artifacts
    res_art = client.get("/api/v1/admin/models-artifacts", headers=hdrs)
    assert res_art.status_code == 200
    art_data = res_art.json()
    names = [a["artifact_name"] for a in art_data["artifacts"]]
    assert "ML1_Normal_Generation_Model.pkl" in names
    assert "gatekeeper_mobilenet_v2.pt" in names
    assert "ml2_final_best_model.pt" in names
    assert "ml3_feature_cols.joblib" in names

    # 4. Update Dust Rules -> immediately affects /dust/predict-image -> reset back
    rules_res = client.get("/api/v1/admin/dust-rules", headers=hdrs)
    assert rules_res.status_code == 200
    rules_payload = rules_res.json()
    rules_payload["medium"]["loss_pct_min"] = 7.5
    rules_payload["medium"]["loss_pct_max"] = 18.5
    rules_payload["medium"]["maintenance_steps"] = ["Custom admin step 1", "Custom admin step 2"]
    upd_res = client.put("/api/v1/admin/dust-rules", json=rules_payload, headers=hdrs)
    assert upd_res.status_code == 200
    assert upd_res.json()["medium"]["loss_pct_max"] == 18.5

    monkeypatch.setattr(
        ml_models,
        "predict_ml2_panel",
        lambda _p: {
            "is_solar_panel": True,
            "gatekeeper_score": 0.95,
            "classification": "Dusty",
            "model_score": 0.62,
            "soiling_probability": 0.62,
            "image_width": 600,
            "image_height": 600,
            "model_status": "Trained ML2 Active (EfficientNetB0 + Gatekeeper)",
            "architecture": "MobileNetV2 Gatekeeper + EfficientNetB0 Classifier",
            "explanation": "mock",
        },
    )
    pred = client.post(
        "/api/v1/dust/predict-image",
        files={"file": ("logged_panel.jpg", _jpeg_bytes(), "image/jpeg")},
        data={"system_capacity_kwp": "4.0"},
    )
    assert pred.status_code == 200
    pj = pred.json()
    assert pj["dust_level"] == "medium"
    assert pj["estimated_loss_pct_min"] == 7.5
    assert pj["estimated_loss_pct_max"] == 18.5
    assert pj["maintenance_steps"] == ["Custom admin step 1", "Custom admin step 2"]

    # 5. Verify log recorded in /api/v1/admin/dust-logs
    logs_res = client.get("/api/v1/admin/dust-logs", headers=hdrs)
    assert logs_res.status_code == 200
    logs = logs_res.json()
    assert any(item["filename"] == "logged_panel.jpg" and item["dust_level"] == "medium" for item in logs)

    # 6. Reset defaults
    rst = client.post("/api/v1/admin/dust-rules/reset", headers=hdrs)
    assert rst.status_code == 200
    assert rst.json()["medium"]["loss_pct_min"] == 5.0


def test_supabase_role_admin_authorizes_all_admin_endpoints_without_token(monkeypatch):
    """Supabase user with public.users.role='admin' accesses /admin/* via JWT; role='user' gets 403."""
    import uuid
    from app.api import deps
    from app.database.database import SessionLocal
    from app.database.models import User

    admin_uid = str(uuid.uuid4())
    user_uid = str(uuid.uuid4())
    db = SessionLocal()
    try:
        db.add(User(auth_user_id=admin_uid, email=f"supa-admin-{admin_uid[:8]}@example.com", full_name="Supa Admin", role="ADMIN", is_active=True, email_verified=True))
        db.add(User(auth_user_id=user_uid, email=f"supa-user-{user_uid[:8]}@example.com", full_name="Normal User", role="user", is_active=True, email_verified=True))
        db.commit()
    finally:
        db.close()

    monkeypatch.setattr(settings, "AUTH_MODE", "supabase")
    monkeypatch.setattr(settings, "ADMIN_PANEL_TOKEN", "")
    monkeypatch.setattr(
        deps,
        "decode_supabase_jwt",
        lambda tok: {"sub": admin_uid} if tok == "adm-jwt" else ({"sub": user_uid} if tok == "usr-jwt" else None),
    )

    client = TestClient(app)
    assert client.get("/api/v1/admin/models-artifacts").status_code == 401
    assert client.get("/api/v1/admin/models-artifacts", headers={"Authorization": "Bearer usr-jwt"}).status_code == 403
    assert client.get("/api/v1/admin/models-artifacts", headers={"Authorization": "Bearer adm-jwt"}).status_code == 200
    assert client.get("/api/v1/admin/dust-logs", headers={"Authorization": "Bearer adm-jwt"}).status_code == 200
    assert client.get("/api/v1/admin/dust-rules", headers={"Authorization": "Bearer adm-jwt"}).status_code == 200
    # Verify Bearer-authenticated PUT succeeds cleanly without CSRF error
    rules_payload = client.get("/api/v1/admin/dust-rules", headers={"Authorization": "Bearer adm-jwt"}).json()
    assert client.put("/api/v1/admin/dust-rules", json=rules_payload, headers={"Authorization": "Bearer adm-jwt"}).status_code == 200
