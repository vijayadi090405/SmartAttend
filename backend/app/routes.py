import csv
import io
import secrets
from datetime import datetime, date, time, timedelta, timezone
from functools import wraps
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from flask import Blueprint, current_app, jsonify, request, send_file
from openpyxl import Workbook
from openpyxl.styles import Font

from . import db
from .models import (
    AdminSession, Attendance, Batch, Device, Log, Student,
    FingerprintEnrollmentCommand, FingerprintDeleteCommand,
    SystemSetting, TimetableEntry, BiometricEvent, VerificationAttempt,
)
from .face_engine import enroll as face_enroll, verify as face_verify

api = Blueprint("api", __name__)
try:
    LOCAL_TZ = ZoneInfo("Asia/Kolkata")
except ZoneInfoNotFoundError:
    # Windows Python builds do not always ship the IANA tz database.
    # Keep SmartAttend usable even if tzdata was not installed yet.
    LOCAL_TZ = timezone(timedelta(hours=5, minutes=30), name="Asia/Kolkata")

pending_fingerprint_enrollments = {}
claimed_fingerprint_enrollments = {}
pending_fingerprint_tests = {}
claimed_fingerprint_tests = {}
kiosk_control = {}
kiosk_ips = {}
kiosk_display = {}
ADMIN_PRESENCE_TIMEOUT_SECONDS = 6
DEFAULT_SETTINGS = {
    "attendance_mode": "fingerprint_only",
    "face_capture_source": "PC",
    "fingerprint_capture_source": "KIOSK",
    "late_threshold_minutes": "10",
    "buffer_before_minutes": "0",
    "buffer_after_minutes": "0",
    "retention_months": "15",
    "telegram_enabled": "false",
    "telegram_bot_token": "",
    "telegram_chat_id": "",
}
BUFFER_VALUES = {1, 2, 3, 5, 10, 15, 20, 30}
RETENTION_VALUES = {3, 6, 9, 12, 15}


def set_kiosk_display(device_id, message, student_code=None, success=None, source=None):
    kiosk_display[device_id] = {"message": message, "student_code": student_code, "success": success, "source": source, "at": now().isoformat()}


def now():
    return datetime.now(timezone.utc)


def local_now():
    return datetime.now(LOCAL_TZ)


def local_date():
    return local_now().date()


def local_dt_from_time(d, hhmm):
    h, m = map(int, hhmm.split(":"))
    return datetime.combine(d, time(h, m), tzinfo=LOCAL_TZ)


def parse_date(value, fallback=None):
    if not value:
        return fallback
    try:
        return date.fromisoformat(value)
    except ValueError:
        return fallback


def get_setting(key):
    row = db.session.get(SystemSetting, key)
    return row.value if row else DEFAULT_SETTINGS.get(key)


def set_setting(key, value):
    row = db.session.get(SystemSetting, key)
    if not row:
        row = SystemSetting(key=key, value=str(value))
        db.session.add(row)
    else:
        row.value = str(value)


def settings_json():
    return {k: get_setting(k) for k in DEFAULT_SETTINGS}


def kiosk_state(device_id):
    return kiosk_control.setdefault(device_id, {"mode": "ATTENDANCE", "admin_last_seen": None})


def clear_admin_commands(device_id):
    pending_fingerprint_enrollments.pop(device_id, None)
    claimed_fingerprint_enrollments.pop(device_id, None)
    pending_fingerprint_tests.pop(device_id, None)
    claimed_fingerprint_tests.pop(device_id, None)
    FingerprintEnrollmentCommand.query.filter_by(device_id=device_id).filter(FingerprintEnrollmentCommand.status.in_(["PENDING", "CLAIMED"])).delete(synchronize_session=False)
    db.session.commit()


def refresh_kiosk_mode(device_id):
    state = kiosk_state(device_id)
    if state["mode"] == "ADMIN" and state["admin_last_seen"] is not None:
        if (now() - state["admin_last_seen"]).total_seconds() > ADMIN_PRESENCE_TIMEOUT_SECONDS:
            state["mode"] = "ATTENDANCE"
            state["admin_last_seen"] = None
            clear_admin_commands(device_id)
    return state


def admin_auth(f):
    @wraps(f)
    def wrapper(*args, **kwargs):
        token = request.headers.get("Authorization", "").replace("Bearer ", "", 1)
        if not token or not AdminSession.query.filter_by(token=token).first():
            return jsonify(success=False, error="Admin login required"), 401
        return f(*args, **kwargs)
    return wrapper


def kiosk_auth(f):
    @wraps(f)
    def wrapper(*args, **kwargs):
        if request.headers.get("X-Kiosk-Key", "") != current_app.config["KIOSK_API_KEY"]:
            return jsonify(success=False, error="Unauthorized kiosk"), 401
        return f(*args, **kwargs)
    return wrapper


def student_json(s):
    return {
        "id": s.id,
        "student_code": s.student_code,
        "name": s.name,
        "phone": s.phone,
        "email": s.email,
        "batch": s.batch,
        "batch_id": s.batch_id,
        "fingerprint_id": s.fingerprint_id,
        "face_enrolled": bool(s.face_enrolled),
        "fingerprint_enrolled": bool(s.fingerprint_enrolled),
        "created_at": s.created_at.isoformat() if s.created_at else None,
    }


def batch_json(b):
    return {"id": b.id, "code": b.code, "name": b.name, "active": bool(b.active), "student_count": Student.query.filter_by(batch_id=b.id).count()}


def timetable_json(t):
    b = db.session.get(Batch, t.batch_id)
    return {
        "id": t.id, "batch_id": t.batch_id,
        "batch_code": b.code if b else None, "batch_name": b.name if b else None,
        "day_of_week": t.day_of_week, "subject": t.subject,
        "class_name": t.class_name, "start_time": t.start_time,
        "end_time": t.end_time, "late_after_minutes": t.late_after_minutes, "buffer_before_minutes": t.buffer_before_minutes or 0, "buffer_after_minutes": t.buffer_after_minutes or 0,
        "active": bool(t.active),
    }


def biometric_event_json(e):
    s = db.session.get(Student, e.student_id) if e.student_id else None
    return {
        "id": e.id, "attendance_id": e.attendance_id, "student_id": e.student_id,
        "student_code": s.student_code if s else None, "student_name": s.name if s else None,
        "method": e.method, "source": e.source, "success": bool(e.success),
        "device_id": e.device_id, "timestamp": e.timestamp.isoformat() if e.timestamp else None,
        "details": e.details,
    }


def attendance_json(r):
    s = db.session.get(Student, r.student_id)
    return {
        "id": r.id, "student_id": r.student_id,
        "student_code": s.student_code if s else None,
        "student_name": s.name if s else None,
        "batch": r.batch, "batch_id": r.batch_id,
        "timetable_id": r.timetable_id, "class_name": r.class_name,
        "subject": r.subject, "status": r.status,
        "verified_by_face": bool(r.verified_by_face),
        "verified_by_fingerprint": bool(r.verified_by_fingerprint),
        "device_id": r.device_id,
        "attendance_date": r.attendance_date.isoformat() if r.attendance_date else None,
        "check_in": r.check_in.isoformat() if r.check_in else None,
        "check_out": r.check_out.isoformat() if r.check_out else None,
        "timestamp": r.timestamp.isoformat() if r.timestamp else None,
        "biometric_events": [biometric_event_json(e) for e in BiometricEvent.query.filter_by(attendance_id=r.id).order_by(BiometricEvent.timestamp).all()],
    }


def find_active_session(batch_id, at=None):
    at = at or local_now()
    d = at.date()
    entries = TimetableEntry.query.filter_by(batch_id=batch_id, day_of_week=at.weekday(), active=True).all()
    candidates = []
    for entry in entries:
        before = int(entry.buffer_before_minutes or 0)
        after = int(entry.buffer_after_minutes or 0)
        start = local_dt_from_time(d, entry.start_time) - timedelta(minutes=before)
        end = local_dt_from_time(d, entry.end_time) + timedelta(minutes=after)
        if start <= at <= end:
            candidates.append((entry, start, end))
    candidates.sort(key=lambda x: local_dt_from_time(d, x[0].start_time))
    return candidates[0] if candidates else None


def session_status(entry, at=None):
    at = at or local_now()
    d = at.date()
    before = int(entry.buffer_before_minutes or 0)
    after = int(entry.buffer_after_minutes or 0)
    start = local_dt_from_time(d, entry.start_time)
    end = local_dt_from_time(d, entry.end_time)
    window_start = start - timedelta(minutes=before)
    window_end = end + timedelta(minutes=after)
    if at < window_start:
        return "UPCOMING"
    if at > window_end:
        return "COMPLETED"
    return "CURRENT"


def _active_attempt(device_id, student_id, at=None):
    at = at or local_now()
    q = VerificationAttempt.query.filter_by(student_id=student_id, attendance_date=at.date(), status="PENDING")
    attempt = q.order_by(VerificationAttempt.id.desc()).first()
    if attempt and attempt.expires_at:
        expires = attempt.expires_at
        if expires.tzinfo is None:
            expires = expires.replace(tzinfo=timezone.utc)
        if now() > expires:
            attempt.status = "EXPIRED"
            db.session.commit()
            return None
    return attempt


def _get_or_create_attempt(device_id, student, entry, face=False, fingerprint=False, source=None):
    at = local_now()
    attempt = _active_attempt(device_id, student.id, at)
    if attempt and entry and attempt.timetable_id != entry.id:
        attempt.status = "EXPIRED"
        db.session.commit()
        attempt = None
    if not attempt:
        attempt = VerificationAttempt(
            device_id=device_id, student_id=student.id, attendance_date=at.date(),
            timetable_id=entry.id if entry else None, expires_at=now() + timedelta(seconds=45),
            face_source=source if face else None, fingerprint_source=source if fingerprint else None
        )
        db.session.add(attempt)
    if entry:
        attempt.timetable_id = entry.id
    if face:
        attempt.face_verified = True; attempt.face_source = source
    if fingerprint:
        attempt.fingerprint_verified = True; attempt.fingerprint_source = source
    return attempt


def _complete_biometric_flow(device_id, student, entry, *, face=False, fingerprint=False, source="KIOSK"):
    mode = (get_setting("attendance_mode") or "fingerprint_only").lower()
    if mode == "face_only":
        return _record_attendance({"student_id": student.id, "verified_by_face": True, "device_id": device_id}, True)
    if mode == "fingerprint_only":
        return _record_attendance({"student_id": student.id, "verified_by_fingerprint": True, "device_id": device_id}, True)

    if entry:
        duplicate = Attendance.query.filter_by(student_id=student.id, timetable_id=entry.id, attendance_date=local_now().date()).first()
        if duplicate:
            return jsonify(success=True, recognized=True, student=student_json(student), attendance=attendance_json(duplicate), duplicate=True, verified=True)
        # In combined mode, bind the two factors to the same identity. If the
        # opposite factor is already pending for another student in this class,
        # reject this scan instead of creating a second independent transaction.
        pending_for_entry = VerificationAttempt.query.filter_by(
            timetable_id=entry.id, attendance_date=local_now().date(), status="PENDING"
        ).order_by(VerificationAttempt.id.desc()).first()
        if pending_for_entry and pending_for_entry.student_id != student.id:
            expires = pending_for_entry.expires_at
            if expires and expires.tzinfo is None:
                expires = expires.replace(tzinfo=timezone.utc)
            if not expires or now() <= expires:
                other = db.session.get(Student, pending_for_entry.student_id)
                incoming = "face" if face else "fingerprint"
                existing = "fingerprint" if pending_for_entry.face_verified else "face"
                details = f"Biometric identity mismatch: {incoming} belongs to {student.student_code}, but pending {existing} verification belongs to {other.student_code if other else 'another student'}."
                db.session.add(Log(device_id=device_id, event="biometric_mismatch", student_id=student.id, success=False, details=details))
                db.session.commit()
                set_kiosk_display(device_id, "IDENTITY MISMATCH", student_code=student.student_code, success=False, source=source)
                return jsonify(success=True, recognized=True, mismatch=True, student=student_json(student), attendance=None, reason="biometric_identity_mismatch", details=details)

    attempt = _get_or_create_attempt(device_id, student, entry, face=face, fingerprint=fingerprint, source=source)
    if not (attempt.face_verified and attempt.fingerprint_verified):
        db.session.commit()
        waiting = "fingerprint" if attempt.face_verified else "face"
        set_kiosk_display(device_id, "PLACE FINGER" if waiting == "fingerprint" else "LOOK AT CAMERA", student_code=student.student_code, success=None, source=source)
        db.session.commit()
        return jsonify(success=True, recognized=True, waiting_for=waiting, student=student_json(student), attendance=None, pending=True)

    # Both factors are present and belong to the same student. Finalize exactly once.
    attempt.status = "COMPLETED"
    result = _record_attendance({
        "student_id": student.id, "verified_by_face": True, "verified_by_fingerprint": True,
        "device_id": device_id, "timetable_id": entry.id if entry else attempt.timetable_id
    }, True)
    if isinstance(result, tuple):
        return result
    payload = result.get_json()
    attendance_id = payload.get("attendance_id") or ((payload.get("attendance") or {}).get("id"))
    if attendance_id:
        pending_events = BiometricEvent.query.filter_by(attendance_id=None, student_id=student.id, device_id=device_id).order_by(BiometricEvent.timestamp.desc()).limit(4).all()
        for ev in pending_events:
            ev.attendance_id = attendance_id
            ev.success = True
        db.session.commit()
    set_kiosk_display(device_id, "VERIFIED", student_code=student.student_code, success=True, source=source)
    db.session.commit()
    return jsonify(success=True, recognized=True, student=student_json(student), attendance=payload.get("attendance"), duplicate=payload.get("duplicate", False), verified=True)


def _cleanup_verification_attempts():
    cutoff = now() - timedelta(minutes=2)
    rows = VerificationAttempt.query.filter(VerificationAttempt.updated_at < cutoff, VerificationAttempt.status == "PENDING").all()
    for row in rows:
        row.status = "EXPIRED"
    if rows: db.session.commit()


def send_telegram(text):
    if str(get_setting("telegram_enabled")).lower() != "true":
        return False, "Telegram notifications are disabled"
    token = get_setting("telegram_bot_token") or current_app.config.get("TELEGRAM_BOT_TOKEN")
    chat_id = get_setting("telegram_chat_id") or current_app.config.get("TELEGRAM_CHAT_ID")
    if not token or not chat_id:
        return False, "Telegram bot token and chat ID are required"
    import urllib.request, urllib.parse, json as _json
    url = f"https://api.telegram.org/bot{token}/sendMessage"
    data = urllib.parse.urlencode({"chat_id": chat_id, "text": text}).encode()
    try:
        with urllib.request.urlopen(urllib.request.Request(url, data=data, method="POST"), timeout=8) as resp:
            payload = _json.loads(resp.read().decode())
        return bool(payload.get("ok")), payload.get("description", "Telegram request completed")
    except Exception as exc:
        return False, str(exc)


def ensure_seed_data():
    for key, value in DEFAULT_SETTINGS.items():
        if not db.session.get(SystemSetting, key):
            db.session.add(SystemSetting(key=key, value=value))
    if Batch.query.count() == 0:
        db.session.add(Batch(code="BATCH-1", name="Batch 1", active=True))
        db.session.commit()


@api.post("/auth/login")
def login():
    d = request.get_json(silent=True) or {}
    if d.get("username") != current_app.config["ADMIN_USERNAME"] or d.get("password") != current_app.config["ADMIN_PASSWORD"]:
        return jsonify(success=False, error="Invalid credentials"), 401
    token = secrets.token_urlsafe(32)
    db.session.add(AdminSession(token=token))
    db.session.commit()
    return jsonify(success=True, token=token)


@api.post("/auth/logout")
@admin_auth
def logout():
    token = request.headers.get("Authorization", "").replace("Bearer ", "", 1)
    session = AdminSession.query.filter_by(token=token).first()
    if session:
        db.session.delete(session)
        db.session.commit()
    for device_id, state in kiosk_control.items():
        if state["mode"] == "ADMIN":
            state["mode"] = "ATTENDANCE"
            state["admin_last_seen"] = None
            clear_admin_commands(device_id)
    return jsonify(success=True)


@api.get("/settings")
@admin_auth
def get_settings():
    return jsonify(success=True, settings=settings_json())


@api.post("/settings")
@admin_auth
def save_settings():
    d = request.get_json(silent=True) or {}
    if "buffer_before_minutes" in d:
        try: value = int(d["buffer_before_minutes"])
        except (TypeError, ValueError): return jsonify(success=False, error="Invalid before-class buffer"), 400
        if value not in BUFFER_VALUES and value != 0: return jsonify(success=False, error="Invalid before-class buffer"), 400
        set_setting("buffer_before_minutes", value)
    if "buffer_after_minutes" in d:
        try: value = int(d["buffer_after_minutes"])
        except (TypeError, ValueError): return jsonify(success=False, error="Invalid after-class buffer"), 400
        if value not in BUFFER_VALUES and value != 0: return jsonify(success=False, error="Invalid after-class buffer"), 400
        set_setting("buffer_after_minutes", value)
    if "retention_months" in d:
        try: value = int(d["retention_months"])
        except (TypeError, ValueError): return jsonify(success=False, error="Invalid retention period"), 400
        if value not in RETENTION_VALUES: return jsonify(success=False, error="Invalid retention period"), 400
        set_setting("retention_months", value)
    if "late_threshold_minutes" in d:
        try: value = max(0, int(d["late_threshold_minutes"]))
        except (TypeError, ValueError): return jsonify(success=False, error="Invalid late threshold"), 400
        set_setting("late_threshold_minutes", value)
    if "face_capture_source" in d:
        value = str(d["face_capture_source"]).upper().strip()
        if value not in ("PC", "KIOSK"):
            return jsonify(success=False, error="Face capture source must be PC or KIOSK"), 400
        set_setting("face_capture_source", value)
    if "fingerprint_capture_source" in d:
        value = str(d["fingerprint_capture_source"]).upper().strip()
        if value not in ("PC", "KIOSK"):
            return jsonify(success=False, error="Fingerprint capture source must be PC or KIOSK"), 400
        set_setting("fingerprint_capture_source", value)
    if "attendance_mode" in d:
        value = str(d["attendance_mode"]).strip()
        if value not in ("face_and_fingerprint", "fingerprint_only", "face_only"):
            return jsonify(success=False, error="Invalid attendance verification mode"), 400
        set_setting("attendance_mode", value)
    if "telegram_enabled" in d:
        set_setting("telegram_enabled", "true" if str(d["telegram_enabled"]).lower() in ("true", "1", "yes") else "false")
    for key in ("telegram_bot_token", "telegram_chat_id"):
        if key in d: set_setting(key, str(d[key]).strip())
    db.session.commit()
    return jsonify(success=True, settings=settings_json())


def reconcile_absences():
    """Materialize ABSENT rows for classes that have fully closed today."""
    at = local_now()
    changed = 0
    entries = TimetableEntry.query.filter_by(day_of_week=at.weekday(), active=True).all()
    for entry in entries:
        end = local_dt_from_time(at.date(), entry.end_time) + timedelta(minutes=int(entry.buffer_after_minutes or 0))
        if at <= end:
            continue
        students = Student.query.filter_by(batch_id=entry.batch_id).all()
        for student in students:
            existing = Attendance.query.filter_by(student_id=student.id, timetable_id=entry.id, attendance_date=at.date()).first()
            if existing:
                continue
            row = Attendance(student_id=student.id, batch=student.batch, batch_id=student.batch_id,
                             timetable_id=entry.id, class_name=entry.class_name, subject=entry.subject,
                             status="ABSENT", verified_by_face=False, verified_by_fingerprint=False,
                             device_id="SYSTEM", attendance_date=at.date(), timestamp=at)
            db.session.add(row); changed += 1
    if changed:
        db.session.commit()
    return changed


@api.get("/dashboard/summary")
@admin_auth
def summary():
    reconcile_absences()
    today = local_date()
    rows = Attendance.query.filter_by(attendance_date=today).all()
    return jsonify(success=True, summary={
        "total_students": Student.query.count(),
        "today_present": sum(r.status == "PRESENT" for r in rows),
        "today_late": sum(r.status == "LATE" for r in rows),
        "today_absent": sum(r.status == "ABSENT" for r in rows),
        "successful_verifications": Log.query.filter_by(success=True).count(),
        "failed_verifications": Log.query.filter_by(success=False).count(),
    })


@api.get("/batches")
@admin_auth
def batches():
    return jsonify(success=True, batches=[batch_json(b) for b in Batch.query.order_by(Batch.code).all()])


@api.post("/batches")
@admin_auth
def create_batch():
    d = request.get_json(silent=True) or {}
    code, name = str(d.get("code", "")).strip(), str(d.get("name", "")).strip()
    if not code or not name: return jsonify(success=False, error="Batch code and name are required"), 400
    if Batch.query.filter_by(code=code).first(): return jsonify(success=False, error="Batch already exists"), 409
    b = Batch(code=code, name=name, active=bool(d.get("active", True)))
    db.session.add(b); db.session.commit()
    return jsonify(success=True, batch=batch_json(b)), 201


@api.put("/batches/<int:i>")
@admin_auth
def update_batch(i):
    b = db.session.get(Batch, i)
    if not b: return jsonify(success=False, error="Batch not found"), 404
    d = request.get_json(silent=True) or {}
    if "code" in d:
        code = str(d["code"]).strip()
        other = Batch.query.filter(Batch.code == code, Batch.id != i).first()
        if other: return jsonify(success=False, error="Batch code already exists"), 409
        b.code = code
    if "name" in d: b.name = str(d["name"]).strip()
    if "active" in d: b.active = bool(d["active"])
    # Keep legacy student.batch display values synchronized.
    for s in Student.query.filter_by(batch_id=b.id).all(): s.batch = b.name
    db.session.commit()
    return jsonify(success=True, batch=batch_json(b))


@api.get("/batches/<int:i>/students")
@admin_auth
def batch_students(i):
    b = db.session.get(Batch, i)
    if not b:
        return jsonify(success=False, error="Batch not found"), 404
    return jsonify(success=True, batch=batch_json(b), students=[student_json(s) for s in Student.query.filter_by(batch_id=i).order_by(Student.name).all()])


@api.delete("/batches/<int:i>")
@admin_auth
def delete_batch(i):
    b = db.session.get(Batch, i)
    if not b: return jsonify(success=False, error="Batch not found"), 404
    if Student.query.filter_by(batch_id=i).count() or TimetableEntry.query.filter_by(batch_id=i).count():
        return jsonify(success=False, error="Cannot delete a batch that has students or timetable entries"), 409
    db.session.delete(b); db.session.commit()
    return jsonify(success=True)


@api.get("/students")
@admin_auth
def students():
    return jsonify(success=True, students=[student_json(s) for s in Student.query.order_by(Student.name).all()])


@api.get("/students/<int:i>")
@admin_auth
def student_detail(i):
    s = db.session.get(Student, i)
    if not s: return jsonify(success=False, error="Student not found"), 404
    return jsonify(success=True, student=student_json(s))


@api.post("/students")
@admin_auth
def create_student():
    d = request.get_json(silent=True) or {}
    code, name = str(d.get("student_code", "")).strip(), str(d.get("name", "")).strip()
    if not code or not name: return jsonify(success=False, error="Roll/code and name required"), 400
    if Student.query.filter_by(student_code=code).first(): return jsonify(success=False, error="Student already exists"), 409
    batch_id = d.get("batch_id")
    b = db.session.get(Batch, batch_id) if batch_id else None
    if batch_id and not b: return jsonify(success=False, error="Batch not found"), 400
    s = Student(student_code=code, name=name, phone=str(d.get("phone", "")).strip() or None,
                email=str(d.get("email", "")).strip() or None,
                batch_id=b.id if b else None, batch=b.name if b else (str(d.get("batch", "")).strip() or None))
    db.session.add(s); db.session.commit()
    return jsonify(success=True, student_id=s.id, student=student_json(s)), 201


@api.put("/students/<int:i>")
@admin_auth
def update_student(i):
    s = db.session.get(Student, i)
    if not s: return jsonify(success=False, error="Student not found"), 404
    d = request.get_json(silent=True) or {}
    if "student_code" in d:
        code = str(d["student_code"]).strip()
        if Student.query.filter(Student.student_code == code, Student.id != i).first(): return jsonify(success=False, error="Student code already exists"), 409
        s.student_code = code
    if "name" in d: s.name = str(d["name"]).strip()
    if "phone" in d: s.phone = str(d["phone"]).strip() or None
    if "email" in d: s.email = str(d["email"]).strip() or None
    if "batch_id" in d:
        b = db.session.get(Batch, d["batch_id"]) if d["batch_id"] else None
        if d["batch_id"] and not b: return jsonify(success=False, error="Batch not found"), 400
        s.batch_id = b.id if b else None
        s.batch = b.name if b else None
    elif "batch" in d:
        s.batch = str(d["batch"]).strip() or None
    db.session.commit()
    return jsonify(success=True, student=student_json(s))


@api.delete("/students/<int:i>")
@admin_auth
def delete_student(i):
    s = db.session.get(Student, i)
    if not s: return jsonify(success=False, error="Student not found"), 404
    Attendance.query.filter_by(student_id=s.id).delete(synchronize_session=False)
    BiometricEvent.query.filter_by(student_id=s.id).delete(synchronize_session=False)
    Log.query.filter_by(student_id=s.id).delete(synchronize_session=False)
    fingerprint_id = s.fingerprint_id
    # Cancel stale enrollment commands for this student before deleting the record.
    stale = FingerprintEnrollmentCommand.query.filter(FingerprintEnrollmentCommand.student_id == s.id, FingerprintEnrollmentCommand.status.in_(["PENDING", "CLAIMED"])).all()
    for cmd in stale:
        cmd.status = "FAILED"; cmd.result_success = False; cmd.result_details = "Student deleted before enrollment completed."; cmd.completed_at = now()
    if fingerprint_id:
        device_id = "KIOSK_01"
        # Queue a physical AS608 deletion before removing the student record.
        # The command is durable, so an offline kiosk will process it when it reconnects.
        db.session.add(FingerprintDeleteCommand(device_id=device_id, fingerprint_id=int(fingerprint_id), student_code=s.student_code, status="PENDING"))
    try:
        from .face_engine import remove as remove_face
        remove_face(s.id)
    except Exception:
        pass
    db.session.delete(s); db.session.commit()
    return jsonify(success=True, sensor_cleanup_queued=bool(fingerprint_id), fingerprint_id=fingerprint_id)


@api.get("/students/<int:i>/attendance")
@admin_auth
def student_attendance(i):
    if not db.session.get(Student, i): return jsonify(success=False, error="Student not found"), 404
    months = int(request.args.get("months", 15))
    if months not in RETENTION_VALUES: months = 15
    start = local_date() - timedelta(days=30 * months)
    rows = Attendance.query.filter(Attendance.student_id == i, Attendance.attendance_date >= start).order_by(Attendance.attendance_date.desc(), Attendance.check_in.desc()).all()
    total = len(rows)
    attended = sum(r.status in ("PRESENT", "LATE") for r in rows)
    return jsonify(success=True, attendance=[attendance_json(r) for r in rows], overall_percentage=round(attended / total * 100, 2) if total else 0)


@api.post("/students/<int:i>/enrollment")
@admin_auth
def enrollment(i):
    s = db.session.get(Student, i)
    if not s: return jsonify(success=False, error="Student not found"), 404
    device_id = (request.get_json(silent=True) or {}).get("device_id", "KIOSK_01")
    if refresh_kiosk_mode(device_id)["mode"] != "ADMIN":
        return jsonify(success=False, error="Enrollment changes require Admin Mode."), 409
    d = request.get_json(silent=True) or {}
    for k in ("fingerprint_id", "face_enrolled", "fingerprint_enrolled"):
        if k in d: setattr(s, k, d[k])
    db.session.commit()
    return jsonify(success=True, student=student_json(s))


@api.post("/students/<int:i>/fingerprint/enroll")
@admin_auth
def queue_fingerprint_enrollment(i):
    s = db.session.get(Student, i)
    if not s:
        return jsonify(success=False, error="Student not found"), 404
    d = request.get_json(silent=True) or {}
    device_id = str(d.get("device_id", "KIOSK_01"))
    state = refresh_kiosk_mode(device_id)
    if state["mode"] != "ADMIN":
        return jsonify(success=False, error="Switch the kiosk to Admin Mode before fingerprint enrollment."), 409

    # Only one live command per kiosk. A DB-backed command survives Flask debug
    # reloads and is visible to the kiosk independently of the web UI process.
    live = FingerprintEnrollmentCommand.query.filter(
        FingerprintEnrollmentCommand.device_id == device_id,
        FingerprintEnrollmentCommand.status.in_(["PENDING", "CLAIMED"])
    ).order_by(FingerprintEnrollmentCommand.id.desc()).first()
    if live:
        # A previous browser reload/ESP32 disconnect can leave a command CLAIMED
        # even though the kiosk never started the sensor routine. Allow a new
        # explicit enrollment request to supersede that stale command.
        if live.status == "CLAIMED":
            live.status = "FAILED"
            live.result_success = False
            live.result_details = "Superseded by a new enrollment request before completion."
            live.completed_at = now()
            db.session.commit()
        else:
            return jsonify(success=False, error="Another fingerprint enrollment is already queued on this kiosk"), 409

    used = {x.fingerprint_id for x in Student.query.filter(Student.fingerprint_id.isnot(None)).all()}
    reserved = {x.fingerprint_id for x in FingerprintEnrollmentCommand.query.filter(
        FingerprintEnrollmentCommand.status.in_(["PENDING", "CLAIMED"])
    ).all()}
    fingerprint_id = next((n for n in range(1, 128) if n not in used and n not in reserved), None)
    if fingerprint_id is None:
        return jsonify(success=False, error="AS608 template storage is full"), 409

    cmd = FingerprintEnrollmentCommand(
        device_id=device_id, student_id=s.id, student_code=s.student_code,
        fingerprint_id=fingerprint_id, status="PENDING"
    )
    db.session.add(cmd)
    db.session.add(Log(device_id=device_id, event="fingerprint_enrollment_queued",
                       fingerprint_id=fingerprint_id, student_id=s.id, success=True,
                       details=f"Fingerprint enrollment queued for {s.student_code}; kiosk is waiting for the command."))
    db.session.commit()
    return jsonify(success=True, queued=True, command_id=cmd.id, device_id=device_id,
                   fingerprint_id=fingerprint_id, student_id=s.id, student_code=s.student_code)


@api.post("/students/<int:i>/face/enroll")
@admin_auth
def face_enrollment(i):
    s = db.session.get(Student, i)
    if not s: return jsonify(success=False, error="Student not found"), 404
    state = refresh_kiosk_mode(request.args.get("device_id", "KIOSK_01"))
    if state["mode"] != "ADMIN":
        return jsonify(success=False, error="Switch the kiosk to Admin Mode before biometric enrollment."), 409
    d = request.get_json(silent=True) or {}
    try: result = face_enroll(i, d["image"])
    except Exception as exc: return jsonify(success=False, error=str(exc)), 400
    s.face_enrolled = True
    db.session.commit()
    return jsonify(success=True, student_id=i, face=result)


@api.delete("/students/<int:i>/face")
@admin_auth
def delete_student_face(i):
    s = db.session.get(Student, i)
    if not s: return jsonify(success=False, error="Student not found"), 404
    try:
        from .face_engine import remove as remove_face
        remove_face(i)
    except Exception as exc:
        return jsonify(success=False, error=f"Unable to remove stored face: {exc}"), 500
    s.face_enrolled = False
    db.session.add(Log(device_id="ADMIN", event="face_deleted", student_id=s.id, success=True, details=f"Face enrollment removed for {s.student_code}."))
    db.session.commit()
    return jsonify(success=True, student=student_json(s))


@api.get("/face/<int:i>")
@admin_auth
def face_image(i):
    if not db.session.get(Student, i): return jsonify(success=False, error="Student not found"), 404
    try:
        from .face_engine import image_data
        data = image_data(i)
    except Exception:
        data = None
    if not data: return jsonify(success=False, error="No enrolled face image"), 404
    return jsonify(success=True, image=data)


@api.post("/face/verify")
@admin_auth
def browser_face_verify():
    d = request.get_json(silent=True) or {}
    try: result = face_verify(d["image"], current_app.config["FACE_THRESHOLD"])
    except Exception as exc: return jsonify(success=False, error=str(exc)), 400
    if result.get("recognized"):
        s = db.session.get(Student, result["student_id"])
        if s: result["student"] = student_json(s)
    return jsonify(success=True, **result)


@api.post("/face/attendance/capture")
@admin_auth
def face_attendance_capture():
    """Capture one PC camera frame during Attendance Mode and record the result."""
    device_id = "PC_CAMERA"
    state = refresh_kiosk_mode(request.args.get("device_id", "KIOSK_01"))
    if state["mode"] != "ATTENDANCE":
        return jsonify(success=False, error="Face attendance capture is available only in Attendance Mode."), 409
    if get_setting("face_capture_source") != "PC":
        return jsonify(success=False, error="Face capture source is configured for Kiosk."), 409
    if get_setting("attendance_mode") == "fingerprint_only":
        return jsonify(success=False, error="Face capture is disabled because attendance mode is Fingerprint only."), 409
    d = request.get_json(silent=True) or {}
    try:
        result = face_verify(d["image"], current_app.config["FACE_THRESHOLD"])
    except Exception as exc:
        return jsonify(success=False, error=str(exc)), 400
    if not result.get("recognized"):
        db.session.add(BiometricEvent(method="FACE", source="PC", success=False, device_id=device_id,
                                       timestamp=now(), details=result.get("reason", "Face not recognized")))
        db.session.commit()
        return jsonify(success=True, recognized=False, reason=result.get("reason", "face_not_recognized"))
    s = db.session.get(Student, result.get("student_id"))
    if not s:
        return jsonify(success=False, error="Recognized student no longer exists"), 404
    entry_info = find_active_session(s.batch_id, local_now()) if s.batch_id else None
    if not entry_info: return jsonify(success=False, error="No attendance window is currently open for this student's batch."), 409
    recorded = _complete_biometric_flow(device_id, s, entry_info[0], face=True, source="PC")
    if isinstance(recorded, tuple):
        db.session.add(BiometricEvent(student_id=s.id, method="FACE", source="PC", success=True, device_id=device_id, timestamp=now(), details=f"Face scanned at PC camera for {s.student_code}; attendance not recorded because the class window is closed."))
        db.session.add(Log(device_id=device_id, event="face_verification", student_id=s.id, success=False, details=f"Face scanned at PC camera for {s.student_code}; attendance window unavailable"))
        db.session.commit()
        return recorded
    payload = recorded.get_json()
    if payload.get("mismatch"):
        db.session.add(BiometricEvent(student_id=s.id, method="FACE", source="PC", success=False, device_id=device_id, timestamp=now(), details=payload.get("details", "Biometric identity mismatch")))
        db.session.add(Log(device_id=device_id, event="face_verification", student_id=s.id, success=False, details=payload.get("details", "Biometric identity mismatch")))
        db.session.commit()
        return jsonify(success=True, recognized=True, mismatch=True, student=student_json(s), attendance=None, reason="biometric_identity_mismatch", details=payload.get("details"))
    attendance_id = payload.get("attendance_id") or ((payload.get("attendance") or {}).get("id"))
    db.session.add(BiometricEvent(attendance_id=attendance_id, student_id=s.id, method="FACE", source="PC",
                                  success=True, device_id=device_id, timestamp=now(),
                                  details=f"Face scanned at PC camera for {s.student_code}"))
    if payload.get("pending"):
        db.session.add(Log(device_id=device_id, event="face_verification", student_id=s.id, success=True,
                           details=f"Face verified for {s.student_code}; waiting for fingerprint."))
    else:
        set_kiosk_display(device_id, "VERIFIED", student_code=s.student_code, success=True, source="PC")
        db.session.add(Log(device_id=device_id, event="face_verification", student_id=s.id, success=True,
                           details=f"Face verified for {s.student_code}; attendance recorded"))
    db.session.commit()
    return jsonify(success=True, recognized=True, student=student_json(s), attendance=payload.get("attendance"),
                   duplicate=payload.get("duplicate", False), pending=bool(payload.get("pending")), waiting_for=payload.get("waiting_for"))


@api.post("/fingerprint/verification/test")
@admin_auth
def fingerprint_verification_test():
    device_id = (request.get_json(silent=True) or {}).get("device_id", "KIOSK_01")
    state = refresh_kiosk_mode(device_id)
    if state["mode"] != "ADMIN": return jsonify(success=False, error="Switch the kiosk to Admin Mode first."), 409
    pending_fingerprint_tests[device_id] = {"requested_at": now().isoformat()}
    return jsonify(success=True, device_id=device_id, waiting=True, message="Waiting for a fingerprint scan at the kiosk.")


@api.get("/fingerprint/verification/latest")
@admin_auth
def latest_fingerprint_verification():
    since = request.args.get("since")
    q = Log.query.filter_by(event="fingerprint_verification").order_by(Log.timestamp.desc())
    if since:
        try: q = q.filter(Log.timestamp >= datetime.fromisoformat(since.replace("Z", "+00:00")))
        except ValueError: pass
    x = q.first()
    if not x: return jsonify(success=True, found=False)
    student = db.session.get(Student, x.student_id) if x.student_id else None
    return jsonify(success=True, found=True, result={"success": bool(x.success), "fingerprint_id": x.fingerprint_id,
        "student": student_json(student) if student else None, "details": x.details,
        "timestamp": x.timestamp.isoformat(), "device_id": x.device_id})


@api.get("/attendance")
@admin_auth
def attendance():
    q = Attendance.query
    d = parse_date(request.args.get("date"))
    if d: q = q.filter_by(attendance_date=d)
    batch_id = request.args.get("batch_id", type=int)
    if batch_id: q = q.filter_by(batch_id=batch_id)
    status = request.args.get("status")
    if status and status != "ALL": q = q.filter_by(status=status.upper())
    rows = q.order_by(Attendance.attendance_date.desc(), Attendance.check_in.desc()).limit(2000).all()
    return jsonify(success=True, attendance=[attendance_json(r) for r in rows])


@api.get("/attendance/<int:attendance_id>/details")
@admin_auth
def attendance_details(attendance_id):
    r = db.session.get(Attendance, attendance_id)
    if not r: return jsonify(success=False, error="Attendance record not found"), 404
    events = BiometricEvent.query.filter_by(attendance_id=r.id).order_by(BiometricEvent.timestamp).all()
    return jsonify(success=True, attendance=attendance_json(r), biometric_events=[biometric_event_json(e) for e in events])


@api.get("/attendance/class/<int:timetable_id>")
@admin_auth
def class_attendance(timetable_id):
    entry = db.session.get(TimetableEntry, timetable_id)
    if not entry: return jsonify(success=False, error="Class not found"), 404
    d = parse_date(request.args.get("date"), local_date())
    rows = Attendance.query.filter_by(timetable_id=timetable_id, attendance_date=d).all()
    students = Student.query.filter_by(batch_id=entry.batch_id).order_by(Student.name).all()
    present_ids = {r.student_id for r in rows if r.status in ("PRESENT", "LATE")}
    details = []
    for s in students:
        r = next((x for x in rows if x.student_id == s.id), None)
        details.append({"student": student_json(s), "attendance": attendance_json(r) if r else None,
                        "status": r.status if r else "ABSENT"})
    completed = len(present_ids)
    total = len(students)
    return jsonify(success=True, timetable=timetable_json(entry), date=d.isoformat(),
                   percentage=round(completed / total * 100, 2) if total else 0, students=details)


@api.post("/attendance/record")
@admin_auth
def record_attendance():
    d = request.get_json(silent=True) or {}
    return _record_attendance(d, require_kiosk_window=False)


def _record_attendance(d, require_kiosk_window=True):
    s = db.session.get(Student, d.get("student_id"))
    if not s: return jsonify(success=False, error="Student not found"), 404
    at = local_now()
    entry_info = find_active_session(s.batch_id, at) if s.batch_id else None
    if require_kiosk_window and not entry_info:
        return jsonify(success=False, error="No attendance window is currently open for this student's batch."), 409
    entry = entry_info[0] if entry_info else db.session.get(TimetableEntry, d.get("timetable_id"))
    if not entry and require_kiosk_window:
        return jsonify(success=False, error="No class scheduled"), 409
    if entry and entry.batch_id != s.batch_id:
        return jsonify(success=False, error="Student does not belong to this batch"), 409
    if entry:
        duplicate = Attendance.query.filter_by(student_id=s.id, timetable_id=entry.id, attendance_date=at.date()).first()
        if duplicate:
            db.session.add(Log(device_id=d.get("device_id", "KIOSK_01"), event="duplicate_punch", student_id=s.id, success=True, details=f"Duplicate attendance punch prevented for {s.student_code}; existing attendance #{duplicate.id}."))
            db.session.commit()
            return jsonify(success=True, duplicate=True, attendance=attendance_json(duplicate))
        start = local_dt_from_time(at.date(), entry.start_time)
        late_after = entry.late_after_minutes if entry.late_after_minutes is not None else int(get_setting("late_threshold_minutes") or 10)
        status = "PRESENT" if at <= start + timedelta(minutes=late_after) else "LATE"
    else:
        status = str(d.get("status", "PRESENT")).upper()
    r = Attendance(student_id=s.id, batch=s.batch, batch_id=s.batch_id,
                   timetable_id=entry.id if entry else d.get("timetable_id"),
                   class_name=entry.class_name if entry else d.get("class_name"),
                   subject=entry.subject if entry else d.get("subject"), status=status,
                   verified_by_face=bool(d.get("verified_by_face")),
                   verified_by_fingerprint=bool(d.get("verified_by_fingerprint")),
                   device_id=d.get("device_id", "KIOSK_01"), attendance_date=at.date(),
                   check_in=at, timestamp=at)
    db.session.add(r)
    db.session.flush()
    db.session.add(Log(device_id=d.get("device_id", "KIOSK_01"), event="attendance_punch", student_id=s.id, success=True, details=f"Attendance punch recorded for {s.student_code}: {status}."))
    db.session.commit()
    notification = None
    if str(get_setting("telegram_enabled")).lower() == "true":
        student_name = s.name
        notification = send_telegram(f"SmartAttend\nStudent: {student_name} ({s.student_code})\nClass: {r.class_name or '-'}\nStatus: {r.status}\nTime: {at.strftime('%H:%M:%S')}")
    return jsonify(success=True, attendance_id=r.id, attendance=attendance_json(r), notification=notification)


@api.get("/timetable")
@admin_auth
def timetable():
    q = TimetableEntry.query.filter_by(active=True)
    batch_id = request.args.get("batch_id", type=int)
    if batch_id: q = q.filter_by(batch_id=batch_id)
    return jsonify(success=True, timetable=[timetable_json(t) for t in q.order_by(TimetableEntry.day_of_week, TimetableEntry.start_time).all()])


@api.post("/timetable")
@admin_auth
def create_timetable():
    d = request.get_json(silent=True) or {}
    try:
        batch_id = int(d["batch_id"]); day = int(d["day_of_week"])
    except (KeyError, TypeError, ValueError): return jsonify(success=False, error="Batch and day are required"), 400
    if not db.session.get(Batch, batch_id): return jsonify(success=False, error="Batch not found"), 400
    for key in ("subject", "class_name", "start_time", "end_time"):
        if not str(d.get(key, "")).strip(): return jsonify(success=False, error=f"{key} is required"), 400
    if day not in range(7): return jsonify(success=False, error="Invalid day"), 400
    try:
        time.fromisoformat(d["start_time"]); time.fromisoformat(d["end_time"])
    except ValueError: return jsonify(success=False, error="Time must be HH:MM"), 400
    t = TimetableEntry(batch_id=batch_id, day_of_week=day, subject=str(d["subject"]).strip(), class_name=str(d["class_name"]).strip(),
                       start_time=d["start_time"], end_time=d["end_time"], late_after_minutes=max(0, int(d.get("late_after_minutes", get_setting("late_threshold_minutes") or 10))),
                       buffer_before_minutes=max(0, int(d.get("buffer_before_minutes", 0))), buffer_after_minutes=max(0, int(d.get("buffer_after_minutes", 0))))
    db.session.add(t); db.session.commit()
    return jsonify(success=True, timetable=timetable_json(t)), 201


@api.put("/timetable/<int:i>")
@admin_auth
def update_timetable(i):
    t = db.session.get(TimetableEntry, i)
    if not t: return jsonify(success=False, error="Timetable entry not found"), 404
    d = request.get_json(silent=True) or {}
    for key in ("batch_id", "day_of_week", "subject", "class_name", "start_time", "end_time", "late_after_minutes", "buffer_before_minutes", "buffer_after_minutes"):
        if key in d: setattr(t, key, d[key])
    db.session.commit()
    return jsonify(success=True, timetable=timetable_json(t))


@api.delete("/timetable/<int:i>")
@admin_auth
def delete_timetable(i):
    t = db.session.get(TimetableEntry, i)
    if not t: return jsonify(success=False, error="Timetable entry not found"), 404
    t.active = False; db.session.commit()
    return jsonify(success=True)


@api.get("/attendance/dashboard")
@admin_auth
def attendance_dashboard():
    view = request.args.get("view", "day")
    selected = parse_date(request.args.get("date"), local_date())

    if view == "day":
        entries = TimetableEntry.query.filter_by(day_of_week=selected.weekday(), active=True).order_by(TimetableEntry.start_time).all()
        cards = []
        for t in entries:
            students = Student.query.filter_by(batch_id=t.batch_id).all()
            rows = Attendance.query.filter_by(timetable_id=t.id, attendance_date=selected).all()
            attended = sum(r.status in ("PRESENT", "LATE") for r in rows)
            pct = round(attended / len(students) * 100, 2) if students else 0
            status = session_status(t, datetime.now(LOCAL_TZ)) if selected == local_date() else ("COMPLETED" if selected < local_date() else "UPCOMING")
            cards.append({**timetable_json(t), "percentage": pct, "status": status, "total_students": len(students), "attended": attended})
        return jsonify(success=True, view="day", date=selected.isoformat(), classes=cards)

    if view == "month":
        try:
            year, month = map(int, request.args.get("month", selected.strftime("%Y-%m")).split("-"))
            start = date(year, month, 1)
            end = date(year + (month == 12), 1 if month == 12 else month + 1, 1) - timedelta(days=1)
        except ValueError:
            return jsonify(success=False, error="Invalid month"), 400
    elif view == "period":
        start = parse_date(request.args.get("from"), selected)
        end = parse_date(request.args.get("to"), selected)
        if not start or not end or start > end:
            return jsonify(success=False, error="Invalid time period"), 400
    else:
        return jsonify(success=False, error="view must be day, month or period"), 400

    entries = TimetableEntry.query.filter_by(active=True).order_by(TimetableEntry.day_of_week, TimetableEntry.start_time).all()
    aggregates = {}
    cursor = start
    while cursor <= end:
        for t in entries:
            if t.day_of_week != cursor.weekday():
                continue
            students = Student.query.filter_by(batch_id=t.batch_id).count()
            rows = Attendance.query.filter_by(timetable_id=t.id, attendance_date=cursor).all()
            attended = sum(r.status in ("PRESENT", "LATE") for r in rows)
            key = t.batch_id
            if key not in aggregates:
                b = db.session.get(Batch, key)
                aggregates[key] = {"batch_id": key, "batch_name": b.name if b else None, "batch_code": b.code if b else None,
                                   "classes": 0, "attended": 0, "possible": 0, "completed": 0}
            a = aggregates[key]
            a["classes"] += 1; a["attended"] += attended; a["possible"] += students
            if cursor < local_date() or (cursor == local_date() and session_status(t) == "COMPLETED"):
                a["completed"] += 1
        cursor += timedelta(days=1)
    cards = []
    for a in aggregates.values():
        cards.append({**a, "percentage": round(a["attended"] / a["possible"] * 100, 2) if a["possible"] else 0,
                      "status": "COMPLETED" if a["completed"] == a["classes"] and a["classes"] else "IN PROGRESS"})
    return jsonify(success=True, view=view, from_date=start.isoformat(), to_date=end.isoformat(), batches=cards)


@api.post("/devices/<device_id>/admin/open")
@admin_auth
def admin_open(device_id):
    state = kiosk_state(device_id)
    state["mode"] = "ADMIN"; state["admin_last_seen"] = now()
    return jsonify(success=True, device_id=device_id, mode="ADMIN")


@api.post("/devices/<device_id>/admin/heartbeat")
@admin_auth
def admin_heartbeat(device_id):
    state = refresh_kiosk_mode(device_id)
    if state["mode"] != "ADMIN": return jsonify(success=False, error="Kiosk is in Attendance Mode"), 409
    state["admin_last_seen"] = now()
    return jsonify(success=True, device_id=device_id, mode="ADMIN")


@api.post("/devices/<device_id>/admin/close")
@admin_auth
def admin_close(device_id):
    state = kiosk_state(device_id)
    state["mode"] = "ATTENDANCE"; state["admin_last_seen"] = None; clear_admin_commands(device_id)
    return jsonify(success=True, device_id=device_id, mode="ATTENDANCE")


@api.post("/devices/<device_id>/mode")
@admin_auth
def set_kiosk_mode(device_id):
    requested = str((request.get_json(silent=True) or {}).get("mode", "")).upper().strip()
    if requested == "ADMIN": return admin_open(device_id)
    if requested == "ATTENDANCE": return admin_close(device_id)
    return jsonify(success=False, error="mode must be ADMIN or ATTENDANCE"), 400


@api.get("/devices/<device_id>/state")
@admin_auth
def kiosk_state_endpoint(device_id):
    state = refresh_kiosk_mode(device_id)
    return jsonify(success=True, device_id=device_id, mode=state["mode"], admin_present=state["admin_last_seen"] is not None)


@api.get("/devices")
@admin_auth
def devices():
    out = []
    for d in Device.query.all():
        state = refresh_kiosk_mode(d.device_id)
        online = bool(d.last_seen and (now() - (d.last_seen.replace(tzinfo=timezone.utc) if d.last_seen.tzinfo is None else d.last_seen)).total_seconds() <= 20)
        if d.online != online:
            d.online = online
            db.session.commit()
        out.append({"device_id": d.device_id, "name": d.name, "online": online,
                    "last_seen": d.last_seen.isoformat() if d.last_seen else None,
                    "mode": state["mode"], "admin_present": state["admin_last_seen"] is not None,
                    "camera_url": (f"http://{kiosk_ips[d.device_id]}/frame" if kiosk_ips.get(d.device_id) else None)})
    return jsonify(success=True, devices=out)


@api.post("/devices/<device_id>/wifi")
@admin_auth
def queue_wifi(device_id):
    d = Device.query.filter_by(device_id=device_id).first()
    if not d: return jsonify(success=False, error="Device not found"), 404
    body = request.get_json(silent=True) or {}
    if not body.get("ssid"): return jsonify(success=False, error="SSID required"), 400
    d.pending_wifi_ssid = body["ssid"]; d.pending_wifi_password = body.get("password", ""); d.wifi_command_at = now()
    db.session.commit(); return jsonify(success=True, message="Wi-Fi change queued for kiosk.")


@api.get("/kiosk/config")
@kiosk_auth
def kiosk_config():
    did = request.args.get("device_id", "KIOSK_01")
    state = refresh_kiosk_mode(did)
    d = Device.query.filter_by(device_id=did).first()
    wifi = bool(d and d.wifi_command_at)
    # Expose both PENDING and CLAIMED commands. CLAIMED is intentionally returned
    # as well so a kiosk that lost Wi-Fi immediately after claiming can resume the
    # exact command instead of becoming permanently stuck.
    enrollment = FingerprintEnrollmentCommand.query.filter(
        FingerprintEnrollmentCommand.device_id == did,
        FingerprintEnrollmentCommand.status.in_(["PENDING", "CLAIMED"])
    ).order_by(FingerprintEnrollmentCommand.id.asc()).first()
    delete_cmd = FingerprintDeleteCommand.query.filter(
        FingerprintDeleteCommand.device_id == did,
        FingerprintDeleteCommand.status.in_(["PENDING", "CLAIMED"])
    ).order_by(FingerprintDeleteCommand.id.asc()).first()
    payload = {
        "success": True, "mode": state["mode"],
        "admin_present": state["admin_last_seen"] is not None,
        "face_capture_source": get_setting("face_capture_source"),
        "fingerprint_capture_source": get_setting("fingerprint_capture_source"),
        "attendance_mode": get_setting("attendance_mode"),
        "has_wifi_command": wifi, "ssid": d.pending_wifi_ssid if wifi else None,
        "password": d.pending_wifi_password if wifi else None,
        "issued_at": d.wifi_command_at.isoformat() if wifi else None,
        "has_enrollment_command": bool(enrollment),
        "enrollment": ({
            "command_id": enrollment.id,
            "student_id": enrollment.student_id,
            "student_code": enrollment.student_code,
            "fingerprint_id": enrollment.fingerprint_id,
            "status": enrollment.status,
            "created_at": enrollment.created_at.isoformat() if enrollment.created_at else None,
        } if enrollment else None),
        "enrollment_claimed": bool(FingerprintEnrollmentCommand.query.filter_by(device_id=did, status="CLAIMED").first()),
        "has_fingerprint_delete_command": bool(delete_cmd),
        "fingerprint_delete_command": ({"command_id": delete_cmd.id, "fingerprint_id": delete_cmd.fingerprint_id, "student_code": delete_cmd.student_code, "status": delete_cmd.status, "wipe_all": delete_cmd.fingerprint_id == 0 and delete_cmd.student_code == "__WIPE_ALL__"} if delete_cmd else None),
        "has_fingerprint_test": bool(pending_fingerprint_tests.get(did)),
        "fingerprint_test_claimed": bool(claimed_fingerprint_tests.get(did)),
        "camera_url": (f"http://{kiosk_ips[did]}/frame" if kiosk_ips.get(did) else None),
        "display_event": kiosk_display.get(did),
    }
    if enrollment:
        payload.update({"enrollment_student_id": enrollment.student_id, "enrollment_fingerprint_id": enrollment.fingerprint_id, "enrollment_student_code": enrollment.student_code})
    else:
        payload.update({"enrollment_student_id": None, "enrollment_fingerprint_id": None, "enrollment_student_code": None})
    return jsonify(payload)


@api.post("/kiosk/enrollment/claim")
@kiosk_auth
def kiosk_enrollment_claim():
    did = (request.get_json(silent=True) or {}).get("device_id", "KIOSK_01")
    if refresh_kiosk_mode(did)["mode"] != "ADMIN":
        return jsonify(success=False, error="Kiosk is not in Admin Mode"), 409
    cmd = FingerprintEnrollmentCommand.query.filter(
        FingerprintEnrollmentCommand.device_id == did,
        FingerprintEnrollmentCommand.status.in_(["PENDING", "CLAIMED"])
    ).order_by(FingerprintEnrollmentCommand.id.asc()).first()
    if not cmd:
        return jsonify(success=False, claimed=False, error="No pending enrollment"), 404
    if cmd.status == "PENDING":
        cmd.status = "CLAIMED"
        cmd.claimed_at = now()
        db.session.commit()
    return jsonify(success=True, claimed=True, command_id=cmd.id,
                   student_id=cmd.student_id, student_code=cmd.student_code,
                   fingerprint_id=cmd.fingerprint_id)


@api.post("/kiosk/fingerprint-test/claim")
@kiosk_auth
def kiosk_fingerprint_test_claim():
    did = (request.get_json(silent=True) or {}).get("device_id", "KIOSK_01")
    if refresh_kiosk_mode(did)["mode"] != "ADMIN": return jsonify(success=False, error="Kiosk is not in Admin Mode"), 409
    pending = pending_fingerprint_tests.pop(did, None)
    if not pending: return jsonify(success=False, claimed=False, error="No pending fingerprint test"), 404
    claimed_fingerprint_tests[did] = pending
    return jsonify(success=True, claimed=True, **pending)


@api.post("/kiosk/config/ack")
@kiosk_auth
def kiosk_config_ack():
    did = (request.get_json(silent=True) or {}).get("device_id", "KIOSK_01")
    d = Device.query.filter_by(device_id=did).first()
    if d: d.pending_wifi_ssid = d.pending_wifi_password = d.wifi_command_at = None; db.session.commit()
    return jsonify(success=True)


@api.post("/kiosk/fingerprint-test/ack")
@kiosk_auth
def fingerprint_test_ack():
    did = (request.get_json(silent=True) or {}).get("device_id", "KIOSK_01")
    pending_fingerprint_tests.pop(did, None); claimed_fingerprint_tests.pop(did, None)
    return jsonify(success=True)


@api.get("/fingerprint/enrollment/status/<int:command_id>")
@admin_auth
def fingerprint_enrollment_status(command_id):
    cmd = db.session.get(FingerprintEnrollmentCommand, command_id)
    if cmd:
        return jsonify(success=True, found=True, status=cmd.status, student_id=cmd.student_id,
                       fingerprint_id=cmd.fingerprint_id, result_success=cmd.result_success,
                       result_details=cmd.result_details, completed_at=cmd.completed_at.isoformat() if cmd.completed_at else None)
    return jsonify(success=True, found=False)


@api.post("/fingerprint/wipe")
@admin_auth
def fingerprint_wipe():
    device_id = "KIOSK_01"
    state = refresh_kiosk_mode(device_id)
    if state["mode"] != "ADMIN":
        return jsonify(success=False, error="Switch the kiosk to Admin Mode before wiping the AS608."), 409
    live = FingerprintDeleteCommand.query.filter(
        FingerprintDeleteCommand.device_id == device_id,
        FingerprintDeleteCommand.status.in_(["PENDING", "CLAIMED"])
    ).order_by(FingerprintDeleteCommand.id.desc()).first()
    if live:
        return jsonify(success=False, error="A fingerprint deletion command is already in progress."), 409
    cmd = FingerprintDeleteCommand(device_id=device_id, fingerprint_id=0, student_code="__WIPE_ALL__", status="PENDING")
    db.session.add(cmd)
    db.session.add(Log(device_id=device_id, event="fingerprint_wipe_queued", success=True, details="Queued a complete AS608 template database wipe."))
    db.session.commit()
    return jsonify(success=True, queued=True, command_id=cmd.id)


@api.get("/fingerprint/wipe/status/<int:command_id>")
@admin_auth
def fingerprint_wipe_status(command_id):
    cmd = db.session.get(FingerprintDeleteCommand, command_id)
    if not cmd or cmd.student_code != "__WIPE_ALL__":
        return jsonify(success=True, found=False)
    return jsonify(success=True, found=True, status=cmd.status, result_success=cmd.result_success,
                   result_details=cmd.result_details, completed_at=cmd.completed_at.isoformat() if cmd.completed_at else None)


@api.get("/fingerprint/delete/status/<int:command_id>")
@admin_auth
def fingerprint_delete_status(command_id):
    cmd = db.session.get(FingerprintDeleteCommand, command_id)
    if not cmd:
        return jsonify(success=True, found=False)
    return jsonify(success=True, found=True, status=cmd.status, fingerprint_id=cmd.fingerprint_id, result_success=cmd.result_success, result_details=cmd.result_details, completed_at=cmd.completed_at.isoformat() if cmd.completed_at else None)


@api.post("/kiosk/enrollment/complete")
@kiosk_auth
def fingerprint_enrollment_complete():
    d = request.get_json(silent=True) or {}
    device_id = d.get("device_id", "KIOSK_01")
    state = refresh_kiosk_mode(device_id)
    cmd = FingerprintEnrollmentCommand.query.filter(
        FingerprintEnrollmentCommand.device_id == device_id,
        FingerprintEnrollmentCommand.status == "CLAIMED"
    ).order_by(FingerprintEnrollmentCommand.id.asc()).first()
    if not cmd:
        return jsonify(success=False, error="No claimed enrollment"), 404
    if state["mode"] != "ADMIN":
        return jsonify(success=False, error="Kiosk left Admin Mode before enrollment completed"), 409

    student = db.session.get(Student, cmd.student_id)
    fingerprint_id = int(d.get("fingerprint_id", cmd.fingerprint_id))
    if not student:
        return jsonify(success=False, error="Student not found"), 404
    enrolled = bool(d.get("enrolled", False))
    if enrolled:
        conflict = Student.query.filter(Student.fingerprint_id == fingerprint_id, Student.id != student.id).first()
        if conflict:
            return jsonify(success=False, error="Fingerprint ID already assigned"), 409
        student.fingerprint_id = fingerprint_id
        student.fingerprint_enrolled = True
        details = f"Fingerprint {fingerprint_id} enrolled for {student.student_code}"
    else:
        details = str(d.get("details", "Fingerprint enrollment failed on kiosk"))[:1000]

    db.session.add(Log(device_id=device_id, event="fingerprint_enrollment",
                       fingerprint_id=fingerprint_id, student_id=student.id,
                       success=enrolled, details=details))
    cmd.status = "COMPLETED" if enrolled else "FAILED"
    cmd.result_success = enrolled
    cmd.result_details = details
    cmd.completed_at = now()
    db.session.commit()
    return jsonify(success=True, enrolled=enrolled, student_id=student.id,
                   fingerprint_id=fingerprint_id, details=details)


@api.post("/kiosk/fingerprint-delete/claim")
@kiosk_auth
def claim_fingerprint_delete():
    d = request.get_json(silent=True) or {}; did = d.get("device_id", "KIOSK_01")
    if refresh_kiosk_mode(did)["mode"] != "ADMIN":
        return jsonify(success=False, error="Kiosk is not in Admin Mode"), 409
    cmd = FingerprintDeleteCommand.query.filter_by(device_id=did, status="PENDING").order_by(FingerprintDeleteCommand.id.asc()).first()
    if not cmd:
        return jsonify(success=False, claimed=False, error="No pending fingerprint deletion"), 404
    cmd.status = "CLAIMED"; cmd.claimed_at = now(); db.session.commit()
    return jsonify(success=True, claimed=True, command_id=cmd.id, fingerprint_id=cmd.fingerprint_id, student_code=cmd.student_code)


@api.post("/kiosk/fingerprint-delete/complete")
@kiosk_auth
def complete_fingerprint_delete():
    d = request.get_json(silent=True) or {}; did = d.get("device_id", "KIOSK_01")
    cmd = FingerprintDeleteCommand.query.filter_by(device_id=did, status="CLAIMED").order_by(FingerprintDeleteCommand.id.asc()).first()
    if not cmd:
        return jsonify(success=False, error="No claimed fingerprint deletion"), 404
    success = bool(d.get("success", False))
    details = str(d.get("details", "Fingerprint deletion completed" if success else "Fingerprint deletion failed"))[:1000]
    if success and cmd.fingerprint_id == 0 and cmd.student_code == "__WIPE_ALL__":
        Student.query.filter(Student.fingerprint_id.isnot(None)).update({Student.fingerprint_id: None, Student.fingerprint_enrolled: False}, synchronize_session=False)
        event_name = "fingerprint_wipe"
    else:
        event_name = "fingerprint_deletion"
    cmd.status = "COMPLETED" if success else "FAILED"; cmd.result_success = success; cmd.result_details = details; cmd.completed_at = now()
    db.session.add(Log(device_id=did, event=event_name, fingerprint_id=(None if cmd.fingerprint_id == 0 else cmd.fingerprint_id), success=success, details=details))
    db.session.commit()
    return jsonify(success=True, completed=success, fingerprint_id=cmd.fingerprint_id, details=details)


@api.post("/kiosk/heartbeat")
@kiosk_auth
def heartbeat():
    d = request.get_json(silent=True) or {}; did = d.get("device_id", "KIOSK_01")
    x = Device.query.filter_by(device_id=did).first() or Device(device_id=did, name=did)
    x.online = True; x.last_seen = now(); db.session.add(x); db.session.commit()
    kiosk_ips[did] = request.remote_addr or kiosk_ips.get(did)
    state = refresh_kiosk_mode(did)
    return jsonify(success=True, device_id=did, server_time=now().isoformat(), mode=state["mode"], admin_present=state["admin_last_seen"] is not None, camera_url=(f"http://{kiosk_ips[did]}/frame" if kiosk_ips.get(did) else None))


@api.post("/kiosk/event")
@kiosk_auth
def event():
    d = request.get_json(silent=True) or {}
    x = Log(device_id=d.get("device_id"), event=d.get("event", "unknown"), fingerprint_id=d.get("fingerprint_id"),
            student_id=d.get("student_id"), success=bool(d.get("success", False)), details=d.get("details"))
    db.session.add(x); db.session.commit(); return jsonify(success=True, log_id=x.id)


@api.post("/kiosk/face/attendance/capture")
@kiosk_auth
def kiosk_face_attendance_capture():
    """Verify a JPEG captured by the physical ESP32-S3 kiosk camera."""
    device_id = (request.get_json(silent=True) or {}).get("device_id", "KIOSK_01")
    state = refresh_kiosk_mode(device_id)
    if state["mode"] != "ATTENDANCE":
        return jsonify(success=False, error="Kiosk is not in Attendance Mode"), 409
    if get_setting("face_capture_source") != "KIOSK":
        return jsonify(success=False, error="Face capture source is configured for PC."), 409
    d = request.get_json(silent=True) or {}
    image = d.get("image")
    if not image:
        return jsonify(success=False, error="Camera image is required"), 400
    try:
        result = face_verify(image, current_app.config["FACE_THRESHOLD"])
    except Exception as exc:
        return jsonify(success=False, error=str(exc)), 400
    if not result.get("recognized"):
        set_kiosk_display(device_id, "FACE NOT RECOGNIZED", success=False, source="KIOSK")
        db.session.add(BiometricEvent(method="FACE", source="KIOSK", success=False, device_id=device_id, timestamp=now(), details=result.get("reason", "Face not recognized")))
        db.session.commit()
        return jsonify(success=True, recognized=False, reason=result.get("reason", "face_not_recognized"))
    student = db.session.get(Student, result.get("student_id"))
    if not student:
        return jsonify(success=False, error="Recognized student no longer exists"), 404
    entry_info = find_active_session(student.batch_id, local_now()) if student.batch_id else None
    if not entry_info: return jsonify(success=False, error="No attendance window is currently open for this student's batch."), 409
    recorded = _complete_biometric_flow(device_id, student, entry_info[0], face=True, source="KIOSK")
    if isinstance(recorded, tuple):
        db.session.add(BiometricEvent(student_id=student.id, method="FACE", source="KIOSK", success=True, device_id=device_id, timestamp=now(), details=f"Face scanned at kiosk camera for {student.student_code}; attendance window unavailable"))
        db.session.add(Log(device_id=device_id, event="face_verification", student_id=student.id, success=False, details=f"Face scanned at kiosk camera for {student.student_code}; attendance window unavailable"))
        db.session.commit()
        return recorded
    payload = recorded.get_json()
    if payload.get("mismatch"):
        db.session.add(BiometricEvent(student_id=student.id, method="FACE", source="KIOSK", success=False, device_id=device_id, timestamp=now(), details=payload.get("details", "Biometric identity mismatch")))
        db.session.add(Log(device_id=device_id, event="face_verification", student_id=student.id, success=False, details=payload.get("details", "Biometric identity mismatch")))
        db.session.commit()
        return jsonify(success=True, recognized=True, mismatch=True, student=student_json(student), attendance=None, reason="biometric_identity_mismatch", details=payload.get("details"))
    attendance_id = payload.get("attendance_id") or ((payload.get("attendance") or {}).get("id"))
    db.session.add(BiometricEvent(attendance_id=attendance_id, student_id=student.id, method="FACE", source="KIOSK", success=True, device_id=device_id, timestamp=now(), details=f"Face scanned at kiosk camera for {student.student_code}"))
    db.session.add(Log(device_id=device_id, event="face_verification", student_id=student.id, success=True, details=(f"Face verified for {student.student_code}; waiting for fingerprint." if payload.get("pending") else f"Face verified for {student.student_code}; attendance recorded")))
    db.session.commit()
    return jsonify(success=True, recognized=True, student=student_json(student), attendance=payload.get("attendance"), duplicate=payload.get("duplicate", False), pending=bool(payload.get("pending")), waiting_for=payload.get("waiting_for"))


@api.post("/kiosk/verify/fingerprint")
@kiosk_auth
def verify_fingerprint():
    d = request.get_json(silent=True) or {}; device_id = d.get("device_id", "KIOSK_01")
    state = refresh_kiosk_mode(device_id)
    fid = d.get("fingerprint_id")
    s = Student.query.filter_by(fingerprint_id=fid).first()
    if not s:
        set_kiosk_display(device_id, "FINGER NOT FOUND", success=False, source="KIOSK")
        db.session.add(BiometricEvent(method="FINGERPRINT", source="KIOSK", success=False, device_id=device_id, timestamp=now(), details="Fingerprint not registered"))
        db.session.add(Log(device_id=device_id, event="fingerprint_verification", fingerprint_id=fid, success=False, details="Fingerprint not registered"))
        db.session.commit(); return jsonify(success=True, recognized=False, reason="fingerprint_not_registered")
    if state["mode"] == "ADMIN":
        set_kiosk_display(device_id, "FINGER OK", student_code=s.student_code, success=True, source="KIOSK")
        db.session.add(Log(device_id=device_id, event="fingerprint_verification", fingerprint_id=fid, student_id=s.id,
                           success=True, details=f"Admin test: fingerprint verified for {s.student_code}"))
        db.session.commit(); return jsonify(success=True, recognized=True, admin_test=True, student=student_json(s))
    if state["mode"] != "ATTENDANCE": return jsonify(success=False, error="Kiosk is not in Attendance Mode"), 409
    if get_setting("attendance_mode") == "face_only": return jsonify(success=False, error="Fingerprint capture is disabled because attendance mode is Face only."), 409
    if get_setting("fingerprint_capture_source") != "KIOSK":
        return jsonify(success=False, error="Fingerprint capture source is configured for PC."), 409
    entry_info = find_active_session(s.batch_id, local_now()) if s.batch_id else None
    if not entry_info: return jsonify(success=False, error="No attendance window is currently open for this student's batch."), 409
    result = _complete_biometric_flow(device_id, s, entry_info[0], fingerprint=True, source="KIOSK")
    if isinstance(result, tuple):
        db.session.add(BiometricEvent(student_id=s.id, method="FINGERPRINT", source="KIOSK", success=True, device_id=device_id, timestamp=now(), details=f"Fingerprint scanned at kiosk for {s.student_code}; attendance not recorded because the class window is closed."))
        db.session.add(Log(device_id=device_id, event="fingerprint_verification", fingerprint_id=fid, student_id=s.id, success=False, details=f"Fingerprint scanned at kiosk for {s.student_code}; attendance window unavailable"))
        db.session.commit()
        return result
    payload = result.get_json()
    if payload.get("mismatch"):
        db.session.add(BiometricEvent(student_id=s.id, method="FINGERPRINT", source="KIOSK", success=False, device_id=device_id, timestamp=now(), details=payload.get("details", "Biometric identity mismatch")))
        db.session.add(Log(device_id=device_id, event="fingerprint_verification", fingerprint_id=fid, student_id=s.id, success=False, details=payload.get("details", "Biometric identity mismatch")))
        db.session.commit()
        return jsonify(success=True, recognized=True, mismatch=True, student=student_json(s), attendance=None, reason="biometric_identity_mismatch", details=payload.get("details"))
    if not payload.get("success"):
        return jsonify(success=False, recognized=True, attendance_window=False, error=payload.get("error")), 409
    attendance_payload = payload.get("attendance") or {}
    attendance_id = payload.get("attendance_id") or attendance_payload.get("id")
    db.session.add(BiometricEvent(attendance_id=attendance_id, student_id=s.id, method="FINGERPRINT", source="KIOSK",
                                  success=True, device_id=device_id, timestamp=now(),
                                  details=f"Fingerprint scanned at kiosk for {s.student_code}"))
    db.session.add(Log(device_id=device_id, event="fingerprint_verification", fingerprint_id=fid, student_id=s.id,
                       success=True, details=(f"Fingerprint verified for {s.student_code}; waiting for face." if payload.get("pending") else f"Fingerprint verified for {s.student_code}; attendance recorded")))
    db.session.commit()
    return jsonify(success=True, recognized=True, admin_test=False, student=student_json(s), attendance=payload.get("attendance"), duplicate=payload.get("duplicate", False), pending=bool(payload.get("pending")), waiting_for=payload.get("waiting_for"))




@api.post("/notifications/test")
@admin_auth
def notification_test():
    ok, detail = send_telegram("SmartAttend test notification\nTelegram integration is configured correctly.")
    return jsonify(success=ok, detail=detail), 200 if ok else 409

@api.post("/maintenance/cleanup")
@admin_auth
def cleanup_data():
    _cleanup_verification_attempts()
    months = int(get_setting("retention_months") or 15)
    cutoff = local_date() - timedelta(days=30 * months)
    old_attendance_ids = [r.id for r in Attendance.query.filter(Attendance.attendance_date.isnot(None), Attendance.attendance_date < cutoff).all()]
    biometric_deleted = BiometricEvent.query.filter(BiometricEvent.attendance_id.in_(old_attendance_ids)).delete(synchronize_session=False) if old_attendance_ids else 0
    attendance_deleted = Attendance.query.filter(Attendance.attendance_date.isnot(None), Attendance.attendance_date < cutoff).delete(synchronize_session=False)
    # Verification logs are operational data and follow the same configured retention period.
    log_cutoff = datetime.combine(cutoff, time.min, tzinfo=LOCAL_TZ).astimezone(timezone.utc).replace(tzinfo=None)
    logs_deleted = Log.query.filter(Log.timestamp < log_cutoff).delete(synchronize_session=False)
    db.session.commit()
    return jsonify(success=True, cutoff=cutoff.isoformat(), attendance_deleted=attendance_deleted, biometric_events_deleted=biometric_deleted, logs_deleted=logs_deleted)


@api.get("/export/attendance.xlsx")
@admin_auth
def export_attendance():
    from_date = parse_date(request.args.get("from"), local_date() - timedelta(days=30))
    to_date = parse_date(request.args.get("to"), local_date())
    batch_id = request.args.get("batch_id", type=int)
    if from_date > to_date: return jsonify(success=False, error="From date cannot be after To date"), 400
    q = Attendance.query.filter(Attendance.attendance_date >= from_date, Attendance.attendance_date <= to_date)
    if batch_id: q = q.filter_by(batch_id=batch_id)
    rows = q.order_by(Attendance.attendance_date, Attendance.batch, Attendance.class_name, Attendance.check_in).all()
    wb = Workbook(); ws = wb.active; ws.title = "Attendance"
    headers = ["Roll Number", "Student Name", "Batch", "Date", "Class", "Subject", "Attendance Status", "Attendance Time", "Check-in", "Check-out", "Face Verified", "Fingerprint Verified", "Face Capture Source", "Fingerprint Capture Source", "Biometric Scan Times", "Device"]
    ws.append(headers)
    for c in ws[1]: c.font = Font(bold=True)
    for r in rows:
        s = db.session.get(Student, r.student_id)
        def local_iso(v): return v.astimezone(LOCAL_TZ).strftime("%Y-%m-%d %H:%M:%S") if v else ""
        events = BiometricEvent.query.filter_by(attendance_id=r.id).order_by(BiometricEvent.timestamp).all()
        face_events = [e for e in events if e.method == "FACE" and e.success]
        fp_events = [e for e in events if e.method == "FINGERPRINT" and e.success]
        scan_times = "; ".join(f"{e.method} {e.source}: {local_iso(e.timestamp)}" for e in events)
        ws.append([s.student_code if s else "", s.name if s else "", r.batch or "", r.attendance_date.isoformat() if r.attendance_date else "",
                   r.class_name or "", r.subject or "", r.status, local_iso(r.check_in), local_iso(r.check_in), local_iso(r.check_out),
                   "Yes" if r.verified_by_face else "No", "Yes" if r.verified_by_fingerprint else "No",
                   face_events[-1].source if face_events else "", fp_events[-1].source if fp_events else "", scan_times, r.device_id or ""])
    ws.freeze_panes = "A2"; ws.auto_filter.ref = ws.dimensions
    for col in ws.columns:
        max_len = min(max(len(str(c.value or "")) for c in col) + 2, 40)
        ws.column_dimensions[col[0].column_letter].width = max_len
    out = io.BytesIO(); wb.save(out); out.seek(0)
    return send_file(out, as_attachment=True, download_name=f"SmartAttend_Attendance_{from_date}_{to_date}.xlsx",
                     mimetype="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet")


@api.get("/logs")
@admin_auth
def logs():
    rows = Log.query.order_by(Log.timestamp.desc()).limit(1000).all()
    return jsonify(success=True, logs=[{
        "id": r.id, "event": r.event, "method": ("FACE" if "face" in (r.event or "").lower() else "FINGERPRINT" if "fingerprint" in (r.event or "").lower() else None),
        "source": ("PC" if "face" in (r.event or "").lower() and "pc" in (r.details or "").lower() else "KIOSK" if ("fingerprint" in (r.event or "").lower() or "kiosk" in (r.details or "").lower()) else None),
        "fingerprint_id": r.fingerprint_id, "student_id": r.student_id, "student_name": (db.session.get(Student, r.student_id).name if r.student_id and db.session.get(Student, r.student_id) else None), "success": bool(r.success), "device_id": r.device_id,
        "details": r.details, "timestamp": r.timestamp.isoformat()} for r in rows])
