"""
RoofwiseBD Dust Loss Rules & Inspection Log Store
-------------------------------------------------
- Persists configurable loss % ranges and maintenance instructions per severity tier
  (low, medium, heavy) in a lightweight JSON config file with safe factory defaults.
- Records recent image dust inspections in both an in-memory ring buffer and the
  SQLAlchemy DustInspectionLog table when a database connection is available.
"""

from collections import deque
from copy import deepcopy
from datetime import datetime, timezone
import json
import os
from pathlib import Path
import threading
from typing import Any, Dict, List, Optional

from app.core.config import settings
from app.schemas.dust import DustLogEntryResponse, DustRulesConfig

_LOCK = threading.Lock()
_RING_BUFFER: deque[Dict[str, Any]] = deque(maxlen=200)

# Stored under backend/uploads/ (already excluded by .gitignore so runtime edits stay untracked)
DEFAULT_RULES_PATH = settings.UPLOAD_DIR / "dust_rules.json"

DEFAULT_DUST_RULES: Dict[str, Any] = {
    "low": {
        "label": "Low / Clean",
        "loss_pct_min": 0.0,
        "loss_pct_max": 5.0,
        "urgency": "Routine Monitoring",
        "summary": "Minimal surface soiling — estimated ~0%–5% optical generation loss.",
        "maintenance_steps": [
            "Perform routine visual inspection every 3–4 weeks or after dusty weather.",
            "Compare inverter daily kWh output against your clean baseline if irradiance is steady.",
            "Use only a gentle low-pressure clean water rinse when light film starts settling.",
        ],
    },
    "medium": {
        "label": "Medium / Moderate Dust",
        "loss_pct_min": 5.0,
        "loss_pct_max": 15.0,
        "urgency": "Schedule Cleaning (3–5 Days)",
        "summary": "Moderate dust buildup — estimated ~5%–15% generation loss under clear-sky operation.",
        "maintenance_steps": [
            "Schedule panel cleaning within 3–5 days before dust hardens with morning dew.",
            "Wash early morning (before 8:00 AM) or after sunset to prevent glass thermal shock from cold water on hot modules.",
            "Rinse loose grit first with clean low-mineral water, then gently wipe using a soft microfiber sponge or squeegee.",
            "Check panel bottom frames for trapped grime, bird spots, or shaded edges.",
        ],
    },
    "heavy": {
        "label": "Heavy / High Soiling",
        "loss_pct_min": 15.0,
        "loss_pct_max": 30.0,
        "urgency": "Urgent Cleaning (24–48 Hours)",
        "summary": "Heavy dust/grime accumulation — estimated ~15%–30%+ power loss (potentially higher with sticky grime or bird droppings).",
        "maintenance_steps": [
            "Prioritize cleaning within 24–48 hours to recover lost harvest and prevent localized hotspot heating.",
            "Clean strictly during cool hours (early morning or evening); never spray cold water onto hot glass under midday sun.",
            "Pre-soak heavy dirt, construction dust, or bird droppings with clean water for several minutes instead of scraping dry glass.",
            "Use a soft nylon brush or microfiber mop and finish with a rubber squeegee; avoid harsh detergents or pressure washers.",
            "Recheck solar generation output (or run another photo inspection) afterward to confirm expected recovery.",
        ],
    },
}


def _rules_file_path() -> Path:
    return DEFAULT_RULES_PATH


def get_dust_rules() -> DustRulesConfig:
    """Load persisted dust rules from JSON, falling back cleanly to defaults."""
    path = _rules_file_path()
    with _LOCK:
        if path.exists():
            try:
                raw = json.loads(path.read_text(encoding="utf-8"))
                return DustRulesConfig(**raw)
            except Exception:
                pass
        return DustRulesConfig(**deepcopy(DEFAULT_DUST_RULES), updated_at=None)


def save_dust_rules(config: DustRulesConfig) -> DustRulesConfig:
    """Validate and atomically persist updated dust loss & maintenance rules."""
    path = _rules_file_path()
    path.parent.mkdir(parents=True, exist_ok=True)
    payload = config.model_dump()
    payload["updated_at"] = datetime.now(timezone.utc).isoformat()
    validated = DustRulesConfig(**payload)
    tmp_path = path.with_name(f".tmp_{path.name}")
    with _LOCK:
        tmp_path.write_text(json.dumps(validated.model_dump(), indent=2), encoding="utf-8")
        os.replace(tmp_path, path)
    return validated


def reset_dust_rules() -> DustRulesConfig:
    """Restore factory default rules and remove any custom override file."""
    path = _rules_file_path()
    with _LOCK:
        if path.exists():
            try:
                path.unlink()
            except OSError:
                pass
        return DustRulesConfig(**deepcopy(DEFAULT_DUST_RULES), updated_at=None)


def _ensure_log_table_exists():
    try:
        from app.database import database as db_module
        from app.database.models import DustInspectionLog
        DustInspectionLog.__table__.create(bind=db_module.engine, checkfirst=True)
    except Exception:
        pass


def record_dust_inspection(
    *,
    filename: str,
    is_solar_panel: bool,
    gatekeeper_confidence: Optional[float],
    dust_level: Optional[str],
    classification: str,
    confidence: Optional[float],
    estimated_loss_pct_min: Optional[float],
    estimated_loss_pct_max: Optional[float],
    estimated_loss_summary: Optional[str],
    estimated_energy_loss_summary: Optional[str],
    urgency: Optional[str],
    model_status: Optional[str],
    notes: Optional[str],
) -> None:
    """Append an inspection event to the in-memory ring buffer and DB table if available."""
    now_dt = datetime.now(timezone.utc)
    entry = {
        "id": None,
        "created_at": now_dt.isoformat(),
        "filename": filename[:255],
        "is_solar_panel": bool(is_solar_panel),
        "gatekeeper_confidence": gatekeeper_confidence,
        "dust_level": dust_level,
        "classification": classification[:32],
        "confidence": confidence,
        "estimated_loss_pct_min": estimated_loss_pct_min,
        "estimated_loss_pct_max": estimated_loss_pct_max,
        "estimated_loss_summary": (estimated_loss_summary or "")[:255] or None,
        "estimated_energy_loss_summary": (estimated_energy_loss_summary or "")[:255] or None,
        "urgency": (urgency or "")[:64] or None,
        "model_status": (model_status or "")[:120] or None,
        "notes": notes,
    }

    try:
        from app.database import database as db_module
        from app.database.models import DustInspectionLog

        _ensure_log_table_exists()
        db = db_module.SessionLocal()
        try:
            row = DustInspectionLog(
                created_at=now_dt.replace(tzinfo=None),
                filename=entry["filename"],
                is_solar_panel=entry["is_solar_panel"],
                gatekeeper_confidence=entry["gatekeeper_confidence"],
                dust_level=entry["dust_level"],
                classification=entry["classification"],
                confidence=entry["confidence"],
                estimated_loss_pct_min=entry["estimated_loss_pct_min"],
                estimated_loss_pct_max=entry["estimated_loss_pct_max"],
                estimated_loss_summary=entry["estimated_loss_summary"],
                estimated_energy_loss_summary=entry["estimated_energy_loss_summary"],
                urgency=entry["urgency"],
                model_status=entry["model_status"],
                notes=entry["notes"],
            )
            db.add(row)
            db.commit()
            db.refresh(row)
            entry["id"] = row.id
        finally:
            db.close()
    except Exception:
        # Never fail inference if database logging is unavailable
        pass

    with _LOCK:
        _RING_BUFFER.appendleft(entry)


def list_recent_dust_inspections(limit: int = 50) -> List[DustLogEntryResponse]:
    """Return recent inspections from DB if populated, falling back to ring buffer."""
    bounded = max(1, min(int(limit or 50), 200))
    try:
        from app.database import database as db_module
        from app.database.models import DustInspectionLog

        _ensure_log_table_exists()
        db = db_module.SessionLocal()
        try:
            rows = (
                db.query(DustInspectionLog)
                .order_by(DustInspectionLog.id.desc())
                .limit(bounded)
                .all()
            )
            if rows:
                return [
                    DustLogEntryResponse(
                        id=r.id,
                        created_at=r.created_at.isoformat() if r.created_at else "",
                        filename=r.filename,
                        is_solar_panel=bool(r.is_solar_panel),
                        gatekeeper_confidence=r.gatekeeper_confidence,
                        dust_level=r.dust_level,
                        classification=r.classification,
                        confidence=r.confidence,
                        estimated_loss_pct_min=r.estimated_loss_pct_min,
                        estimated_loss_pct_max=r.estimated_loss_pct_max,
                        estimated_loss_summary=r.estimated_loss_summary,
                        estimated_energy_loss_summary=r.estimated_energy_loss_summary,
                        urgency=r.urgency,
                        model_status=r.model_status,
                        notes=r.notes,
                    )
                    for r in rows
                ]
        finally:
            db.close()
    except Exception:
        pass

    with _LOCK:
        items = list(_RING_BUFFER)[:bounded]
    return [DustLogEntryResponse(**item) for item in items]


def clear_in_memory_logs() -> None:
    """Helper for isolated unit tests."""
    with _LOCK:
        _RING_BUFFER.clear()
