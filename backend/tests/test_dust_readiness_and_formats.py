import io
import numpy as np
import pytest
import httpx
from fastapi.testclient import TestClient
from PIL import Image

from app.core.config import settings
from app.core.image_utils import (
    AVIF_SUPPORTED,
    HEIF_SUPPORTED,
    normalize_and_prescale_image,
)
from main import app as core_app
import main_dust


def _encode_image(fmt: str, mode: str = "RGB", size=(120, 120), animated: bool = False) -> bytes:
    buf = io.BytesIO()
    if fmt == "TIFF_I16":
        arr = (np.ones((size[1], size[0]), dtype=np.uint16) * 32000)
        im = Image.fromarray(arr)
        im.save(buf, format="TIFF")
        return buf.getvalue()

    base_color = (60, 100, 160, 200) if "A" in mode else (60, 100, 160)
    im = Image.new(mode, size, base_color)
    if animated and fmt in ("GIF", "TIFF"):
        f2 = Image.new(mode, size, (90, 120, 140))
        f3 = Image.new(mode, size, (110, 130, 170))
        im.save(buf, format=fmt, save_all=True, append_images=[f2, f3])
    else:
        im.save(buf, format=fmt)
    return buf.getvalue()


class _FakeResponse:
    def __init__(self, status_code: int, text: str = "", json_data=None):
        self.status_code = status_code
        self.text = text
        self._json_data = json_data

    def json(self):
        if self._json_data is None:
            raise ValueError("Not JSON")
        return self._json_data


def test_readiness_local_fallback(monkeypatch):
    monkeypatch.setattr(settings, "DUST_SERVICE_URL", "")
    client = TestClient(core_app)
    res = client.get("/api/v1/dust/readiness")
    assert res.status_code == 200
    data = res.json()
    assert data["service"] == "roofwise-dust-api"
    assert data["status"] in ("ready", "unavailable")


@pytest.mark.parametrize(
    "upstream_outcome,expected_status,expected_loaded,expected_failed_service",
    [
        (_FakeResponse(200, '{"status":"healthy","service":"roofwise-dust-api","ml2_loaded":true}', {"status": "healthy", "service": "roofwise-dust-api", "ml2_loaded": True}), "ready", True, None),
        (_FakeResponse(200, '{"status":"healthy","service":"roofwise-dust-api","ml2_loaded":false}', {"status": "healthy", "service": "roofwise-dust-api", "ml2_loaded": False}), "starting", False, "ml2"),
        (_FakeResponse(502, "<!DOCTYPE html><html><body>502 Bad Gateway</body></html>"), "starting", False, "dust"),
        (_FakeResponse(503, "<!DOCTYPE html><html><body>Service Waking</body></html>"), "starting", False, "dust"),
        (_FakeResponse(504, "<!DOCTYPE html><html><body>Gateway Timeout</body></html>"), "starting", False, "dust"),
        (httpx.ConnectTimeout("connect timeout"), "starting", False, "dust"),
        (httpx.ConnectError("connection refused"), "starting", False, "dust"),
        (_FakeResponse(403, '{"detail":"Forbidden"}', {"detail": "Forbidden"}), "unavailable", False, "auth"),
        (_FakeResponse(500, '{"detail":"internal"}', {"detail": "internal"}), "unavailable", False, "dust"),
    ],
)
def test_readiness_remote_states(monkeypatch, upstream_outcome, expected_status, expected_loaded, expected_failed_service):
    monkeypatch.setattr(settings, "DUST_SERVICE_URL", "https://roofwisebd-dust.onrender.com/api/v1/dust/predict")

    class _FakeAsyncClient:
        def __init__(self, *args, **kwargs):
            pass

        async def __aenter__(self):
            return self

        async def __aexit__(self, exc_type, exc, tb):
            return False

        async def get(self, url):
            assert url == "https://roofwisebd-dust.onrender.com/api/v1/health"
            if isinstance(upstream_outcome, Exception):
                raise upstream_outcome
            return upstream_outcome

    monkeypatch.setattr(httpx, "AsyncClient", _FakeAsyncClient)
    client = TestClient(core_app)
    res = client.get("/api/v1/dust/readiness")
    assert res.status_code == 200
    body = res.json()
    assert body["status"] == expected_status
    assert body["ml2_loaded"] is expected_loaded
    assert body["core_ready"] is True
    assert body["failed_service"] == expected_failed_service
    assert "<html" not in (body.get("message") or "").lower()


def test_readiness_missing_gateway_secret_in_production(monkeypatch):
    monkeypatch.setattr(settings, "ENVIRONMENT", "production")
    monkeypatch.setattr(settings, "DUST_SERVICE_URL", "https://roofwisebd-dust.onrender.com/api/v1/dust/predict")
    monkeypatch.setattr(settings, "INTERNAL_GATEWAY_SECRET", "")
    client = TestClient(core_app)
    res = client.get("/api/v1/dust/readiness")
    assert res.status_code == 200
    body = res.json()
    assert body["status"] == "unavailable"
    assert body["failed_service"] == "auth"
    assert "internal_gateway_secret" in (body.get("message") or "").lower()


def test_proxy_never_exposes_html_and_never_retries_post(monkeypatch):
    monkeypatch.setattr(settings, "DUST_SERVICE_URL", "https://roofwisebd-dust.onrender.com/api/v1/dust/predict")
    monkeypatch.setattr(settings, "INTERNAL_GATEWAY_SECRET", "super_secret_gateway_token")
    call_count = 0

    class _Fake502Client:
        def __init__(self, *args, **kwargs):
            pass

        async def __aenter__(self):
            return self

        async def __aexit__(self, exc_type, exc, tb):
            return False

        async def post(self, url, files=None, headers=None):
            nonlocal call_count
            call_count += 1
            assert headers.get("X-Internal-Gateway-Secret") == "super_secret_gateway_token"
            return _FakeResponse(502, "<!DOCTYPE html><html><title>502 Bad Gateway</title></html>")

    monkeypatch.setattr(httpx, "AsyncClient", _Fake502Client)
    client = TestClient(core_app)
    jpg_bytes = _encode_image("JPEG")
    res = client.post("/api/v1/dust/predict", files={"file": ("panel.jpg", jpg_bytes, "image/jpeg")})
    assert res.status_code == 503
    detail = res.json()["detail"]
    assert "<!doctype" not in detail.lower()
    assert "<html" not in detail.lower()
    assert "temporarily unavailable" in detail.lower()
    assert call_count == 1  # Never re-submit POST automatically after 502

    # Also test ReadTimeout: must not auto-retry
    call_count = 0

    class _FakeTimeoutClient(_Fake502Client):
        async def post(self, url, files=None, headers=None):
            nonlocal call_count
            call_count += 1
            raise httpx.ReadTimeout("timed out")

    monkeypatch.setattr(httpx, "AsyncClient", _FakeTimeoutClient)
    res2 = client.post("/api/v1/dust/predict", files={"file": ("panel.jpg", jpg_bytes, "image/jpeg")})
    assert res2.status_code == 503
    assert call_count == 1


def test_direct_dust_auth_guard(monkeypatch):
    monkeypatch.setattr(settings, "ENVIRONMENT", "production")
    monkeypatch.setattr(settings, "SERVICE_ROLE", "dust")
    monkeypatch.setattr(settings, "INTERNAL_GATEWAY_SECRET", "prod_secret_at_least_16_chars")
    with TestClient(main_dust.app) as client:
        r_missing = client.post("/api/v1/dust/predict", files={"file": ("a.jpg", _encode_image("JPEG"), "image/jpeg")})
        assert r_missing.status_code == 403
        r_wrong = client.post(
            "/api/v1/dust/predict",
            files={"file": ("a.jpg", _encode_image("JPEG"), "image/jpeg")},
            headers={"X-Internal-Gateway-Secret": "wrong"},
        )
        assert r_wrong.status_code == 403


def test_all_supported_and_rejected_formats(monkeypatch, tmp_path):
    monkeypatch.setattr(settings, "ENVIRONMENT", "development")
    formats = [
        ("sample.jpg", _encode_image("JPEG"), "image/jpeg"),
        ("sample.png", _encode_image("PNG"), "image/png"),
        ("sample_rgba.png", _encode_image("PNG", mode="RGBA", size=(1200, 1200)), "image/png"),
        ("sample.webp", _encode_image("WEBP", mode="RGBA", size=(1100, 1100)), "image/webp"),
        ("sample.bmp", _encode_image("BMP"), "image/bmp"),
        ("anim.gif", _encode_image("GIF", mode="P", animated=True), "image/gif"),
        ("multi.tiff", _encode_image("TIFF", animated=True), "image/tiff"),
        ("depth16.tif", _encode_image("TIFF_I16"), "image/tiff"),
        # Magic-based format detection even when extension is mismatched
        ("actually_png.jpg", _encode_image("PNG", mode="RGBA"), "image/jpeg"),
    ]
    if AVIF_SUPPORTED:
        formats.append(("sample.avif", _encode_image("AVIF"), "image/avif"))
    if HEIF_SUPPORTED:
        formats.append(("sample.heic", _encode_image("HEIF"), "image/heic"))
        formats.append(("sample.heif", _encode_image("HEIF"), "image/heif"))

    with TestClient(main_dust.app) as client:
        for fname, data, mime in formats:
            res = client.post("/api/v1/dust/predict", files={"file": (fname, data, mime)})
            assert res.status_code == 200, f"{fname} failed: {res.text}"
            body = res.json()
            assert body["classification"] in ("Clean", "Dusty", "Non-Solar")

        # Reject PDF, EXE, corrupted image, empty file, oversized file
        bad_cases = [
            ("doc.pdf", b"%PDF-1.4\n1 0 obj", "application/pdf", 400),
            ("fake_pdf.jpg", b"%PDF-1.4\nfake", "image/jpeg", 400),
            ("prog.exe", b"MZ\x90\x00\x03\x00", "application/octet-stream", 400),
            ("corrupt.jpg", b"\xff\xd8\xff\xe0corrupted_jpeg_data", "image/jpeg", 400),
            ("empty.jpg", b"", "image/jpeg", 400),
            ("huge.jpg", b"\xff\xd8\xff\xe0" + b"0" * (15 * 1024 * 1024 + 10), "image/jpeg", 413),
        ]
        for fname, data, mime, expected_code in bad_cases:
            res = client.post("/api/v1/dust/predict", files={"file": (fname, data, mime)})
            assert res.status_code == expected_code, f"{fname} got {res.status_code}: {res.text}"

    # Verify 16-bit TIFF normalization does not saturate to 255
    p16 = tmp_path / "t16.tif"
    p16.write_bytes(_encode_image("TIFF_I16"))
    w, h, fmt = normalize_and_prescale_image(p16)
    assert (w, h, fmt) == (120, 120, "TIFF")
    with Image.open(p16) as normalized:
        px = normalized.getpixel((0, 0))
        assert 115 <= px[0] <= 135


def test_dust_service_uncertainty_state_on_lowres_and_wide_rooftop(tmp_path, monkeypatch):
    """Low-res or sky/roof-dominated wide scenes must return Indeterminate rather than confident Clean/Dusty."""
    from app.services.dust_service import analyze_panel_image
    from app.core import ml_models

    # Mock deterministic Solar-positive ML2 output (like Hannover raw Dusty 0.7136)
    monkeypatch.setattr(
        ml_models,
        "predict_ml2_panel",
        lambda _p: {
            "is_solar_panel": True,
            "gatekeeper_score": 0.9005,
            "classification": "Dusty",
            "model_score": 0.7136,
            "soiling_probability": 0.7136,
            "image_width": 330,
            "image_height": 219,
            "model_status": "Trained ML2 Active (EfficientNetB0 + Gatekeeper)",
            "architecture": "MobileNetV2 Gatekeeper + EfficientNetB0 Classifier",
            "explanation": "mock",
        },
    )

    # Low-res + bright overcast sky top-half (wide rooftop framing)
    wide_img = Image.new("RGB", (330, 219), (235, 240, 245))
    for y in range(110, 219):
        for x in range(330):
            wide_img.putpixel((x, y), (25, 45, 95))
    wide_path = tmp_path / "wide_lowres_panel.jpg"
    wide_img.save(wide_path, format="JPEG")

    resp = analyze_panel_image(wide_path)
    assert resp.classification == "Indeterminate"
    assert resp.image_quality_suitable is False
    assert resp.raw_model_score == pytest.approx(0.7136, abs=1e-4)
    assert "not a calibrated probability of dust" in (resp.score_interpretation or "").lower()
    assert "no cleaning recommendation" in resp.cleaning_recommendation.lower()
    assert "close-up" in resp.maintenance_tip.lower()
    assert resp.uncertainty_reason is not None and "Low image resolution" in resp.uncertainty_reason

    # High-res close-up uniform panel fills frame -> remains Dusty (no false uncertainty)
    closeup_img = Image.new("RGB", (800, 600), (28, 50, 95))
    closeup_path = tmp_path / "closeup_panel.jpg"
    closeup_img.save(closeup_path, format="JPEG")

    resp_close = analyze_panel_image(closeup_path)
    assert resp_close.classification == "Dusty"
    assert resp_close.image_quality_suitable is True


def test_external_validation_hannover_wide_rooftop_image():
    """
    External domain-shift validation case:
    Photovoltaik_Dachanlage_Hannover_-_Schwarze_Heide_-_1_MW.jpg (330x219 wide rooftop array).
    Must NOT emit confident Dusty (71.4%) or fake Clean; must emit Indeterminate + close-up guidance.
    """
    import hashlib
    from pathlib import Path
    from app.services.dust_service import analyze_panel_image
    from app.core import ml_models

    ext_path = Path(r"C:\Users\User\Downloads\Photovoltaik_Dachanlage_Hannover_-_Schwarze_Heide_-_1_MW.jpg")
    if not ext_path.exists():
        pytest.skip("External Hannover validation image not present in Downloads directory")

    sha256 = hashlib.sha256(ext_path.read_bytes()).hexdigest()
    assert sha256 == "a8bcb0b58606cd3a6349b58d3a18a1b04bcaafb656aeb32f317ddd2273d0465b"

    ml_models.load_ml2_models()
    raw_res = ml_models.predict_ml2_panel(ext_path)
    assert raw_res is not None
    # Verify underlying model weights/thresholds untouched
    assert raw_res["classification"] == "Dusty"
    assert raw_res["model_score"] == pytest.approx(0.7136, abs=0.01)

    service_res = analyze_panel_image(ext_path)
    assert service_res.classification == "Indeterminate"
    assert service_res.image_width == 330 and service_res.image_height == 219
    assert service_res.image_quality_suitable is False
    assert service_res.raw_model_score == pytest.approx(0.7136, abs=0.01)
    assert "closer" in service_res.cleaning_recommendation.lower() or "close-up" in service_res.maintenance_tip.lower()
    assert "not a calibrated probability of dust" in (service_res.score_interpretation or "").lower()
