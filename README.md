<div align="center">

# SmartAttend

**A biometric attendance prototype combining a web-based admin dashboard and an ESP32-S3 kiosk.**

![React](https://img.shields.io/badge/React-20232A?logo=react&logoColor=61DAFB)
![Flask](https://img.shields.io/badge/Flask-000000?logo=flask&logoColor=white)
![ESP32](https://img.shields.io/badge/ESP32--S3-E7352C?logo=espressif&logoColor=white)
![SQLite](https://img.shields.io/badge/SQLite-003B57?logo=sqlite&logoColor=white)

[Architecture](#architecture) · [Local setup](#local-development-setup) · [Kiosk setup](#esp32-kiosk-setup)

</div>

## Overview

SmartAttend is a multi-device biometric attendance prototype. It combines a React admin interface, a Flask API, a local SQLite database, and an ESP32-S3 kiosk with camera and fingerprint hardware. The system is designed so administrators can manage attendance and device settings from a central interface while supported kiosk devices communicate with the backend over the local network.

The project includes configurable verification modes, including face-only, fingerprint-only, and combined face-plus-fingerprint verification. It also supports selecting whether biometric capture is performed by the PC or kiosk, according to the supplied project configuration.

## Features

- Admin dashboard for student, attendance, timetable, device, settings, logs, and export workflows.
- Face-recognition workflow using the backend face engine and camera input.
- Fingerprint sensor integration through the ESP32-S3 kiosk firmware.
- Configurable face/fingerprint verification rules and capture sources.
- Multi-device kiosk discovery over UDP on the local network.
- Kiosk HTTP communication with the backend.
- SQLite persistence through Flask-SQLAlchemy.
- Attendance export and optional Telegram notification settings.
- Light/dark appearance and responsive admin UI.

## Architecture

```text
React + Vite Admin UI
        |
        | HTTP API
        v
Flask + SQLAlchemy backend  <---- UDP discovery (port 4210)
        |                              ^
        v                              |
SQLite database                  ESP32-S3 kiosk
                                       ├── Camera (OV3660)
                                       ├── AS608 fingerprint sensor
                                       ├── OLED display
                                       ├── LEDs / buzzer
                                       └── Wi-Fi HTTP interface
```

The supplied configuration uses the Flask API on TCP port `8000`, UDP discovery on port `4210`, the Vite development server on port `5173`, and the kiosk HTTP interface on port `80`.

## Technology stack

- React 18 and Vite
- JavaScript, HTML, CSS
- Python and Flask
- Flask-CORS and Flask-SQLAlchemy
- SQLite
- OpenCV (contrib build)
- ESP32-S3 Arduino firmware
- OV3660 camera, AS608 fingerprint sensor, SSD1306 OLED, LEDs, buzzer

## Demo and privacy

- **Walkthrough video:** `<!-- Add video URL -->`
- **Screenshots:** `assets/screenshots/` (use synthetic test records only)
- **Live demo:** Add the deployed frontend URL here after testing with synthetic records only.
- **Deployment note:** The hosted dashboard/API is a portfolio demo. Cloud hosting does not support the firmware's LAN UDP auto-discovery; ESP32 cloud connectivity requires a separate authenticated HTTPS device-registration redesign.

Never put real face images, biometric templates, fingerprint records, student details, or a database dump in screenshots, sample data, or the public repository. A public demo should use synthetic identities and a clearly separated demo database.

## Repository structure

```text
smartattend/
├── backend/
│   ├── app/
│   ├── requirements.txt
│   ├── run.py
│   ├── .env.example
│   ├── data/              # runtime-only biometric files; keep private/ignored
│   └── instance/           # runtime database; ignored
├── frontend/
│   ├── package.json
│   ├── index.html
│   └── src/
├── esp32/
│   └── SmartAttend_Kiosk_Realtime/
│       └── SmartAttend_Kiosk_Realtime.ino
├── docs/
│   ├── hardware-and-pins.md
│   └── screenshots/
├── README.md
└── .gitignore
```

## Local development setup

### Prerequisites

- Python 3.10+ compatible with the pinned backend dependencies.
- Node.js and npm.
- Git.
- A local network shared by the development computer and kiosk for device discovery.

### 1. Clone the repository

```bash
git clone https://github.com/vijayadi090405/smartattend.git
cd smartattend
```

### 2. Configure the backend

```bash
cd backend
python -m venv .venv
```

Windows PowerShell:

```powershell
.venv\Scripts\Activate.ps1
Copy-Item .env.example .env
```

macOS/Linux:

```bash
source .venv/bin/activate
cp .env.example .env
```

Edit `.env` and replace all development credentials and kiosk keys. Do not use the sample defaults outside an isolated local test. Then install and run:

```bash
pip install -r requirements.txt
python run.py
```

The backend listens on `0.0.0.0:8000` by default and starts the UDP discovery responder on port `4210`.

### 3. Start the frontend

In a second terminal:

```bash
cd frontend
npm install
npm run dev
```

Open the Vite URL shown in the terminal (normally `http://localhost:5173`).

## ESP32 kiosk setup

The supplied firmware targets an ESP32-S3 build with the listed camera and peripheral wiring. Check `docs/hardware-and-pins.md` and the board-specific pin reference before wiring.

1. Install Arduino IDE and the ESP32 board support package.
2. Install the firmware's required camera, fingerprint, OLED, and networking libraries.
3. Open `esp32/SmartAttend_Kiosk_Realtime/SmartAttend_Kiosk_Realtime.ino`.
4. Configure the device's Wi-Fi and kiosk authentication settings using a secure local configuration method.
5. Select the correct ESP32-S3 board and serial port, then upload the firmware.
6. Connect the kiosk and backend to the same local network.
7. Confirm the backend receives the kiosk heartbeat and that the device appears in the admin UI.

The supplied README describes automatic backend discovery over UDP `4210`; normal operation depends on network broadcast/discovery being permitted by the LAN.

## Security and deployment notes

- Biometric information is highly sensitive. Minimise collection, encrypt data at rest and in transit, restrict administrator access, and define retention/deletion policies.
- Never commit `backend/instance/*.db`, `backend/data/faces/`, fingerprint data, real student records, or production exports.
- Replace default admin credentials and kiosk API keys before use.
- Do not expose the development Flask server directly to the public internet.
- UDP discovery is a local-network feature and may not work across hosted/cloud networks. A cloud deployment would require a redesigned secure device-registration and communication flow.
- Public demo should use fake identities and non-biometric sample records.

## Roadmap

- [ ] Add synthetic demo mode with no real biometric collection.
- [ ] Add tests for enrolment, matching, duplicate scans, and attendance rules.
- [ ] Document the exact firmware library versions and wiring.
- [ ] Add TLS/authenticated device communication for deployments beyond a trusted LAN.
- [ ] Add privacy, retention, and deletion documentation.


## Free portfolio deployment (dashboard/API only)

This deployment is intended for a public portfolio demonstration with synthetic records. Do not enter real student data, face images, fingerprint data, or other biometric information. The hosted SQLite database on Render Free is temporary and can be reset on restarts, redeploys, or spin-downs.

### Backend — Render

Create a Render **Web Service** from this repository:

- Root Directory: `backend`
- Build Command: `pip install -r requirements.txt`
- Start Command: `gunicorn run:app --workers 1 --threads 4 --timeout 120`
- Health Check Path: `/health`
- Instance: Free

Set these environment variables in Render before deployment:

- `APP_ENV=production`
- `ADMIN_USERNAME` = a private username
- `ADMIN_PASSWORD` = a unique password of at least 16 characters
- `KIOSK_API_KEY` = a random key of at least 24 characters
- `CORS_ORIGINS` = your Netlify site origin, e.g. `https://your-site.netlify.app`
- `DATABASE_URL=sqlite:///smartattend.db` (demo-only; data is ephemeral)

Do not use the example credentials. Keep the kiosk key private.

### Frontend — Netlify

Import this repository as a Netlify site:

- Base directory: `frontend`
- Build command: `npm ci && npm run build`
- Publish directory: `dist`
- Environment variable: `VITE_API_BASE=https://YOUR-RENDER-SERVICE.onrender.com/api`

Replace the value with the actual Render service URL, then redeploy. Set the Render `CORS_ORIGINS` variable to the exact Netlify site origin and redeploy the backend.

### ESP32 hardware limitation

The current firmware discovers the backend using UDP broadcast on the same local network and then communicates over plain HTTP. Public cloud hosts do not forward LAN UDP broadcast, and plain HTTP is not suitable for sending biometric/device traffic over the internet. The firmware therefore remains a **local-network prototype** and is not connected to this hosted demo. Do not flash the placeholder kiosk key or setup AP password; configure unique values first. A future cloud-connected version needs HTTPS/TLS, secure device provisioning, and a device-authentication flow.
