"""
routes/patients.py
------------------
CRUD endpoints for Patient records and their relationship to uploads/reports.
"""

import datetime
import logging
from typing import List, Optional
from fastapi import APIRouter, Depends, HTTPException, Header, status
from pydantic import BaseModel
from tinydb import Query

from app import auth
from app import database

logger = logging.getLogger(__name__)

router = APIRouter(prefix="/api/patients", tags=["patients"])

# ── Auth helper (mirrors upload.py) ───────────────────────────────────────────

def _get_current_user(authorization: Optional[str] = Header(None)) -> dict:
    """Validate Bearer JWT and return the decoded payload."""
    if not authorization or not authorization.startswith("Bearer "):
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Missing or invalid authentication token",
        )
    token = authorization.split(" ", 1)[1]
    payload = auth.verify_access_token(token)
    if not payload:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Session expired or token invalid",
        )
    return payload

# ── Pydantic Schemas ──────────────────────────────────────────────────────────

class PatientCreate(BaseModel):
    first_name: str
    last_name: str
    dob: str
    gender: str
    medical_history: Optional[str] = ""
    contact: Optional[str] = ""
    phone: Optional[str] = ""
    address: Optional[str] = ""

class PatientUpdate(BaseModel):
    first_name: Optional[str] = None
    last_name: Optional[str] = None
    dob: Optional[str] = None
    gender: Optional[str] = None
    medical_history: Optional[str] = None
    contact: Optional[str] = None
    phone: Optional[str] = None
    address: Optional[str] = None

# ── ID Generator ──────────────────────────────────────────────────────────────

def generate_patient_id() -> str:
    all_pats = database.patients_table.all()
    if not all_pats:
        return "PAT-001"
    ids = []
    for p in all_pats:
        p_id = p.get("id", "")
        if p_id.startswith("PAT-"):
            try:
                ids.append(int(p_id.split("-")[1]))
            except ValueError:
                pass
    next_num = max(ids) + 1 if ids else len(all_pats) + 1
    return f"PAT-{next_num:03d}"

# ── Endpoints ─────────────────────────────────────────────────────────────────

@router.post("", response_model=dict)
def create_patient(payload: PatientCreate, user: dict = Depends(_get_current_user)):
    """Create a new patient record in the database."""
    patient_id = generate_patient_id()
    now_iso = datetime.datetime.now(datetime.UTC).isoformat()
    
    patient_record = {
        "id": patient_id,
        "first_name": payload.first_name.strip(),
        "last_name": payload.last_name.strip(),
        "dob": payload.dob.strip(),
        "gender": payload.gender.strip(),
        "medical_history": payload.medical_history.strip() if payload.medical_history else "",
        "contact": payload.contact.strip() if payload.contact else "",
        "phone": payload.phone.strip() if payload.phone else "",
        "address": payload.address.strip() if payload.address else "",
        "scan_count": 0,
        "created_at": now_iso,
        "updated_at": now_iso,
        "user_email": user["email"]
    }
    
    database.patients_table.insert(patient_record)
    logger.info("Created patient: %s (%s %s) for user %s", patient_id, payload.first_name, payload.last_name, user["email"])
    return {"status": "success", "patient": patient_record}

@router.get("", response_model=dict)
def get_all_patients(user: dict = Depends(_get_current_user)):
    """Retrieve all patient records for the current user."""
    Patient = Query()
    user_email = user.get("email")
    if not user_email:
        logger.warning("get_all_patients called without valid email claim: %s", user)
        return {"status": "success", "patients": []}

    try:
        # Match user's patients or legacy patients without user_email assigned
        patients = database.patients_table.search(
            (Patient.user_email == user_email) | (~(Patient.user_email.exists()))
        )
    except Exception as e:
        logger.exception("TinyDB storage error in get_all_patients: %s", e)
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail=f"Database storage error retrieving patients: {str(e)}"
        )

    # Sort safely by creation date descending (handles None or non-string created_at)
    def _safe_sort_key(p):
        created = p.get("created_at")
        return str(created) if created is not None else ""

    sorted_patients = sorted(
        patients,
        key=_safe_sort_key,
        reverse=True
    )
    return {"status": "success", "patients": sorted_patients}

@router.get("/{patient_id}", response_model=dict)
def get_patient(patient_id: str, user: dict = Depends(_get_current_user)):
    """Retrieve a specific patient record by ID, verifying ownership."""
    Patient = Query()
    records = database.patients_table.search((Patient.id == patient_id) & (Patient.user_email == user["email"]))
    if not records:
        raise HTTPException(status_code=404, detail=f"Patient {patient_id} not found")
    return {"status": "success", "patient": records[0]}

@router.put("/{patient_id}", response_model=dict)
def update_patient(patient_id: str, payload: PatientUpdate, user: dict = Depends(_get_current_user)):
    """Update editable fields of a patient record, verifying ownership."""
    Patient = Query()
    records = database.patients_table.search((Patient.id == patient_id) & (Patient.user_email == user["email"]))
    if not records:
        raise HTTPException(status_code=404, detail=f"Patient {patient_id} not found")
        
    update_data = {}
    if payload.first_name is not None:
        update_data["first_name"] = payload.first_name.strip()
    if payload.last_name is not None:
        update_data["last_name"] = payload.last_name.strip()
    if payload.dob is not None:
        update_data["dob"] = payload.dob.strip()
    if payload.gender is not None:
        update_data["gender"] = payload.gender.strip()
    if payload.medical_history is not None:
        update_data["medical_history"] = payload.medical_history.strip()
    if payload.contact is not None:
        update_data["contact"] = payload.contact.strip()
    if payload.phone is not None:
        update_data["phone"] = payload.phone.strip()
    if payload.address is not None:
        update_data["address"] = payload.address.strip()
        
    if update_data:
        update_data["updated_at"] = datetime.datetime.now(datetime.UTC).isoformat()
        database.patients_table.update(update_data, (Patient.id == patient_id) & (Patient.user_email == user["email"]))
        
    updated_records = database.patients_table.search((Patient.id == patient_id) & (Patient.user_email == user["email"]))
    logger.info("Updated patient: %s", patient_id)
    return {"status": "success", "patient": updated_records[0]}

@router.delete("/{patient_id}", response_model=dict)
def delete_patient(patient_id: str, user: dict = Depends(_get_current_user)):
    """Delete a patient record, verifying ownership."""
    Patient = Query()
    records = database.patients_table.search((Patient.id == patient_id) & (Patient.user_email == user["email"]))
    if not records:
        raise HTTPException(status_code=404, detail=f"Patient {patient_id} not found")
        
    database.patients_table.remove((Patient.id == patient_id) & (Patient.user_email == user["email"]))
    
    # Cascade delete patient's associated uploads
    Upload = Query()
    database.uploads_table.remove((Upload.patient_id == patient_id) & (Upload.user_email == user["email"]))
    
    # Cascade delete patient's insight/activity entries
    Insight = Query()
    # Remove only this user's insights for this patient
    database.insights_table.remove((Insight.user_email == user["email"]) & Insight.message.search(patient_id))

    logger.info("Deleted patient: %s and their associated uploads", patient_id)
    return {"status": "success", "message": f"Patient {patient_id} and all related scan uploads deleted successfully"}

@router.get("/{patient_id}/uploads", response_model=dict)
def get_patient_uploads(patient_id: str, user: dict = Depends(_get_current_user)):
    """Retrieve all MRI uploads associated with a patient, verifying ownership."""
    Patient = Query()
    patients = database.patients_table.search((Patient.id == patient_id) & (Patient.user_email == user["email"]))
    if not patients:
        raise HTTPException(status_code=404, detail=f"Patient {patient_id} not found")

    Upload = Query()
    records = database.uploads_table.search((Upload.patient_id == patient_id) & (Upload.user_email == user["email"]))
    return {"status": "success", "uploads": records}

@router.get("/{patient_id}/reports", response_model=dict)
def get_patient_reports(patient_id: str, user: dict = Depends(_get_current_user)):
    """Generate dynamic clinical reports for patient based on completed uploads, verifying ownership."""
    Patient = Query()
    patients = database.patients_table.search((Patient.id == patient_id) & (Patient.user_email == user["email"]))
    if not patients:
        raise HTTPException(status_code=404, detail=f"Patient {patient_id} not found")

    Upload = Query()
    uploads = database.uploads_table.search((Upload.patient_id == patient_id) & (Upload.user_email == user["email"]))
    reports = []
    for idx, upload in enumerate(uploads):
        if upload.get("status") == "Completed":
            seg = upload.get("segmentation", {})
            reports.append({
                "id": f"REP-{patient_id}-{idx+1:03d}",
                "patient_id": patient_id,
                "upload_id": upload.get("upload_id"),
                "created_at": upload.get("created_at"),
                "summary": f"Brain tumor segmentation analysis. Tumor detected: {seg.get('tumor_detected', False)}. Volume: {seg.get('tumor_volume_cm3', 0):.2f} cm³.",
                "clinician": upload.get("clinician", "Unknown")
            })
    return {"status": "success", "reports": reports}
