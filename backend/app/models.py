from datetime import datetime, timezone
from . import db


def utcnow():
    return datetime.now(timezone.utc)


class Batch(db.Model):
    id = db.Column(db.Integer, primary_key=True)
    code = db.Column(db.String(64), unique=True, nullable=False)
    name = db.Column(db.String(120), nullable=False)
    active = db.Column(db.Boolean, default=True)
    created_at = db.Column(db.DateTime, default=utcnow)


class Student(db.Model):
    id = db.Column(db.Integer, primary_key=True)
    student_code = db.Column(db.String(64), unique=True, nullable=False)
    name = db.Column(db.String(160), nullable=False)
    phone = db.Column(db.String(32))
    email = db.Column(db.String(160))
    batch = db.Column(db.String(100))  # legacy/display value
    batch_id = db.Column(db.Integer, db.ForeignKey("batch.id"))
    fingerprint_id = db.Column(db.Integer, unique=True)
    face_enrolled = db.Column(db.Boolean, default=False)
    fingerprint_enrolled = db.Column(db.Boolean, default=False)
    created_at = db.Column(db.DateTime, default=utcnow)


class TimetableEntry(db.Model):
    id = db.Column(db.Integer, primary_key=True)
    batch_id = db.Column(db.Integer, db.ForeignKey("batch.id"), nullable=False)
    day_of_week = db.Column(db.Integer, nullable=False)  # Monday=0 ... Sunday=6
    subject = db.Column(db.String(160), nullable=False)
    class_name = db.Column(db.String(120), nullable=False)
    start_time = db.Column(db.String(5), nullable=False)  # HH:MM
    end_time = db.Column(db.String(5), nullable=False)
    late_after_minutes = db.Column(db.Integer, default=10)
    buffer_before_minutes = db.Column(db.Integer, default=0)
    buffer_after_minutes = db.Column(db.Integer, default=0)
    active = db.Column(db.Boolean, default=True)
    created_at = db.Column(db.DateTime, default=utcnow)


class Attendance(db.Model):
    id = db.Column(db.Integer, primary_key=True)
    student_id = db.Column(db.Integer, db.ForeignKey("student.id"), nullable=False)
    batch = db.Column(db.String(100))
    batch_id = db.Column(db.Integer, db.ForeignKey("batch.id"))
    timetable_id = db.Column(db.Integer, db.ForeignKey("timetable_entry.id"))
    class_name = db.Column(db.String(120))
    subject = db.Column(db.String(160))
    status = db.Column(db.String(32), default="PRESENT")
    verified_by_face = db.Column(db.Boolean, default=False)
    verified_by_fingerprint = db.Column(db.Boolean, default=False)
    device_id = db.Column(db.String(64))
    attendance_date = db.Column(db.Date)
    check_in = db.Column(db.DateTime)
    check_out = db.Column(db.DateTime)
    timestamp = db.Column(db.DateTime, default=utcnow)


class Log(db.Model):
    id = db.Column(db.Integer, primary_key=True)
    device_id = db.Column(db.String(64))
    event = db.Column(db.String(80))
    fingerprint_id = db.Column(db.Integer)
    student_id = db.Column(db.Integer)
    success = db.Column(db.Boolean, default=False)
    details = db.Column(db.String(1000))
    timestamp = db.Column(db.DateTime, default=utcnow)


class FingerprintEnrollmentCommand(db.Model):
    id = db.Column(db.Integer, primary_key=True)
    device_id = db.Column(db.String(64), nullable=False, index=True)
    student_id = db.Column(db.Integer, db.ForeignKey("student.id"), nullable=False)
    student_code = db.Column(db.String(64), nullable=False)
    fingerprint_id = db.Column(db.Integer, nullable=False)
    status = db.Column(db.String(16), default="PENDING", nullable=False)  # PENDING / CLAIMED
    created_at = db.Column(db.DateTime, default=utcnow)
    claimed_at = db.Column(db.DateTime)
    completed_at = db.Column(db.DateTime)
    result_success = db.Column(db.Boolean)
    result_details = db.Column(db.String(1000))


class FingerprintDeleteCommand(db.Model):
    id = db.Column(db.Integer, primary_key=True)
    device_id = db.Column(db.String(64), nullable=False, index=True)
    fingerprint_id = db.Column(db.Integer, nullable=False)
    student_code = db.Column(db.String(64))
    status = db.Column(db.String(16), default="PENDING", nullable=False)  # PENDING / CLAIMED / COMPLETED / FAILED
    created_at = db.Column(db.DateTime, default=utcnow)
    claimed_at = db.Column(db.DateTime)
    completed_at = db.Column(db.DateTime)
    result_success = db.Column(db.Boolean)
    result_details = db.Column(db.String(1000))


class Device(db.Model):
    id = db.Column(db.Integer, primary_key=True)
    device_id = db.Column(db.String(64), unique=True)
    name = db.Column(db.String(120))
    online = db.Column(db.Boolean, default=False)
    last_seen = db.Column(db.DateTime)
    pending_wifi_ssid = db.Column(db.String(160))
    pending_wifi_password = db.Column(db.String(200))
    wifi_command_at = db.Column(db.DateTime)


class AdminSession(db.Model):
    id = db.Column(db.Integer, primary_key=True)
    token = db.Column(db.String(100), unique=True, nullable=False)
    created_at = db.Column(db.DateTime, default=utcnow)


class SystemSetting(db.Model):
    key = db.Column(db.String(80), primary_key=True)
    value = db.Column(db.String(500), nullable=False)
    updated_at = db.Column(db.DateTime, default=utcnow, onupdate=utcnow)


class BiometricEvent(db.Model):
    id = db.Column(db.Integer, primary_key=True)
    attendance_id = db.Column(db.Integer, db.ForeignKey("attendance.id"))
    student_id = db.Column(db.Integer, db.ForeignKey("student.id"))
    method = db.Column(db.String(32), nullable=False)  # FACE / FINGERPRINT
    source = db.Column(db.String(32), nullable=False)  # PC / KIOSK
    success = db.Column(db.Boolean, default=False)
    device_id = db.Column(db.String(64))
    timestamp = db.Column(db.DateTime, default=utcnow)
    details = db.Column(db.String(1000))


class VerificationAttempt(db.Model):
    id = db.Column(db.Integer, primary_key=True)
    device_id = db.Column(db.String(64), nullable=False, index=True)
    student_id = db.Column(db.Integer, db.ForeignKey("student.id"), nullable=False, index=True)
    attendance_date = db.Column(db.Date, nullable=False)
    timetable_id = db.Column(db.Integer, db.ForeignKey("timetable_entry.id"))
    face_verified = db.Column(db.Boolean, default=False, nullable=False)
    fingerprint_verified = db.Column(db.Boolean, default=False, nullable=False)
    status = db.Column(db.String(24), default="PENDING", nullable=False)
    created_at = db.Column(db.DateTime, default=utcnow)
    updated_at = db.Column(db.DateTime, default=utcnow, onupdate=utcnow)
    expires_at = db.Column(db.DateTime)
    face_source = db.Column(db.String(32))
    fingerprint_source = db.Column(db.String(32))

