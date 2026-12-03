import os
import socket
import threading
from flask import Flask
from flask_cors import CORS
from flask_sqlalchemy import SQLAlchemy
from sqlalchemy import text

db = SQLAlchemy()


def start_discovery_responder(port=4210):
    def worker():
        s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        s.setsockopt(socket.SOL_SOCKET, socket.SO_BROADCAST, 1)
        s.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
        s.bind(("0.0.0.0", port))
        print(f"[Discovery] UDP {port}")
        while True:
            data, addr = s.recvfrom(1024)
            if data.decode(errors="ignore").strip() != "SMARTATTEND_DISCOVER_V1":
                continue
            local = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
            try:
                local.connect((addr[0], 1))
                server_ip = local.getsockname()[0]
            except OSError:
                server_ip = None
            finally:
                local.close()
            if server_ip:
                response = f"SMARTATTEND_BACKEND_V1|{server_ip}|{os.getenv('PORT','8000')}"
                s.sendto(response.encode(), addr)
                print(f"[Discovery] {addr[0]} -> backend {server_ip}:{os.getenv('PORT','8000')}")
    threading.Thread(target=worker, daemon=True).start()


def _ensure_column(conn, table, column, ddl):
    cols = {row[1] for row in conn.execute(text(f"PRAGMA table_info({table})")).fetchall()}
    if column not in cols:
        conn.execute(text(f"ALTER TABLE {table} ADD COLUMN {column} {ddl}"))


def create_app():
    app = Flask(__name__)
    app.config["SQLALCHEMY_DATABASE_URI"] = os.getenv("DATABASE_URL", "sqlite:///smartattend.db")
    app.config["SQLALCHEMY_TRACK_MODIFICATIONS"] = False
    app.config["KIOSK_API_KEY"] = os.getenv("KIOSK_API_KEY", "smartattend-dev-key")
    app.config["ADMIN_USERNAME"] = os.getenv("ADMIN_USERNAME", "admin")
    app.config["ADMIN_PASSWORD"] = os.getenv("ADMIN_PASSWORD", "smartattend")
    if os.getenv("APP_ENV", "development").lower() == "production":
        if app.config["ADMIN_PASSWORD"] == "smartattend" or len(app.config["ADMIN_PASSWORD"]) < 16:
            raise RuntimeError("Set a unique ADMIN_PASSWORD of at least 16 characters")
        if app.config["KIOSK_API_KEY"] == "smartattend-dev-key" or len(app.config["KIOSK_API_KEY"]) < 24:
            raise RuntimeError("Set a unique KIOSK_API_KEY of at least 24 characters")
    app.config["FACE_THRESHOLD"] = float(os.getenv("FACE_THRESHOLD", "70"))
    db.init_app(app)
    allowed_origins = os.getenv("CORS_ORIGINS", "*")
    CORS(app, resources={r"/api/*": {"origins": [x.strip() for x in allowed_origins.split(",") if x.strip()]}})

    from .models import Student, Attendance, Log, Device, AdminSession, Batch, TimetableEntry, SystemSetting, BiometricEvent, VerificationAttempt
    from .routes import api, ensure_seed_data
    app.register_blueprint(api, url_prefix="/api")

    @app.get("/health")
    def health():
        return {"ok": True, "service": "smartattend-api"}

    with app.app_context():
        db.create_all()
        # Additive migrations for databases produced by the earlier MVP builds.
        if "sqlite" in app.config["SQLALCHEMY_DATABASE_URI"]:
            try:
                with db.engine.begin() as conn:
                    _ensure_column(conn, "student", "phone", "VARCHAR(32)")
                    _ensure_column(conn, "student", "email", "VARCHAR(160)")
                    _ensure_column(conn, "student", "batch_id", "INTEGER")
                    _ensure_column(conn, "attendance", "batch_id", "INTEGER")
                    _ensure_column(conn, "attendance", "timetable_id", "INTEGER")
                    _ensure_column(conn, "attendance", "class_name", "VARCHAR(120)")
                    _ensure_column(conn, "attendance", "attendance_date", "DATE")
                    _ensure_column(conn, "attendance", "check_in", "DATETIME")
                    _ensure_column(conn, "attendance", "check_out", "DATETIME")
                    _ensure_column(conn, "attendance", "subject", "VARCHAR(160)")
                    _ensure_column(conn, "log", "details", "VARCHAR(1000)")
                    _ensure_column(conn, "timetable_entry", "buffer_before_minutes", "INTEGER DEFAULT 0")
                    _ensure_column(conn, "timetable_entry", "buffer_after_minutes", "INTEGER DEFAULT 0")
            except Exception as exc:
                print(f"[DB] Additive migration warning: {exc}")
        # Backfill legacy attendance dates and batch mappings where possible.
        for s in Student.query.all():
            if s.batch_id is None and s.batch:
                b = Batch.query.filter((Batch.name == s.batch) | (Batch.code == s.batch)).first()
                if b: s.batch_id = b.id
        for r in Attendance.query.all():
            if r.attendance_date is None and r.timestamp:
                r.attendance_date = r.timestamp.date()
        db.session.commit()
        ensure_seed_data()
        db.session.commit()
    return app
