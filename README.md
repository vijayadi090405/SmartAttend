<div align="center">

# 🪪 SmartAttend

**A biometric attendance system with face recognition and fingerprint verification. An ESP32-S3 kiosk captures attendance and a React dashboard manages everything.**

![React](https://img.shields.io/badge/React-18-20232A?style=flat-square&logo=react&logoColor=61DAFB)
![Vite](https://img.shields.io/badge/Vite-646CFF?style=flat-square&logo=vite&logoColor=white)
![Flask](https://img.shields.io/badge/Flask-3.1-000000?style=flat-square&logo=flask&logoColor=white)
![OpenCV](https://img.shields.io/badge/OpenCV-LBPH-5C3EE8?style=flat-square&logo=opencv&logoColor=white)
![SQLite](https://img.shields.io/badge/SQLite-003B57?style=flat-square&logo=sqlite&logoColor=white)
![ESP32-S3](https://img.shields.io/badge/ESP32--S3-kiosk-E7352C?style=flat-square&logo=espressif&logoColor=white)

### [🌐 Live demo](https://vsmartattend.netlify.app) · [Quick start](#-quick-start) · [Kiosk setup](#-esp32-s3-kiosk-setup) · [Architecture](#%EF%B8%8F-architecture)

</div>

---

## 💡 What it does

Students walk up to a kiosk, show their **face** and/or scan a **fingerprint**, and attendance is recorded against the current class in the timetable, with duplicate scans blocked. Admins manage students, batches, timetables, devices and exports from a web dashboard.

## ✨ Features

**Admin dashboard**
- 📊 Live dashboard of today's attendance
- 👩‍🎓 Students and batches: add, edit, enrol face and fingerprint
- 🗓️ Timetable: attendance is linked to the scheduled class
- 📥 **Excel export** of attendance (`.xlsx`)
- 🖥️ Device management: kiosk status, mode switching and Wi-Fi config
- 🔔 Optional **Telegram notifications**
- 📜 Activity logs, light/dark theme, responsive layout

**Biometrics**
- 🙂 **Face recognition** with OpenCV (Haar cascade detection + LBPH recognition, configurable threshold)
- 👆 **Fingerprint** enrol, verify and delete on an AS608 sensor
- 🔀 Three verification modes: **face only**, **fingerprint only** or **face + fingerprint**
- 📷 Capture from the kiosk camera or the PC

**Kiosk (ESP32-S3)**
- 📡 Finds the backend on its own over **UDP broadcast**, with no hard-coded IP
- 📶 First-boot **Wi-Fi setup portal** (`SmartAttend-Kiosk` access point → `http://192.168.4.1`)
- 🖥️ OLED status screen, RGB LEDs and buzzer feedback
- 💓 Heartbeats so the dashboard shows which kiosks are online

## 🏗️ Architecture

```mermaid
flowchart LR
    UI[React Admin UI<br/>:5173] -- REST /api --> API[Flask + SQLAlchemy<br/>:8000]
    API --> DB[(SQLite)]
    API --> FE[OpenCV face engine]
    K[ESP32-S3 Kiosk<br/>OV3660 cam · AS608 · OLED] -- UDP 4210 discovery --> API
    K -- HTTP + kiosk key --> API
    API -. optional .-> TG[Telegram]
```

## 🚀 Quick start

**Prerequisites:** Python 3.11, Node.js 18+ and Git.

```bash
git clone https://github.com/vijayadi090405/smartattend.git
cd smartattend
```

**Terminal 1: backend**

```bash
cd backend
python -m venv .venv
# Windows:      .venv\Scripts\activate
# macOS/Linux:  source .venv/bin/activate
pip install -r requirements.txt
cp .env.example .env           # Windows PowerShell: Copy-Item .env.example .env
```

Edit `backend/.env` and set your own `ADMIN_USERNAME`, `ADMIN_PASSWORD` and `KIOSK_API_KEY`. Then:

```bash
python run.py                  # → http://localhost:8000  (health check: /health)
```

**Terminal 2: frontend**

```bash
cd frontend
echo VITE_API_BASE=http://localhost:8000/api > .env.local
npm install
npm run dev                    # → http://localhost:5173
```

Sign in with the admin credentials from your `.env`. 🎉

<details>
<summary><b>⚙️ All backend environment variables</b></summary>

| Variable | Default | Purpose |
|---|---|---|
| `APP_ENV` | `development` | In `production`, the app refuses to start with weak credentials |
| `ADMIN_USERNAME` / `ADMIN_PASSWORD` | – | Dashboard login (password must be 16+ characters in production) |
| `KIOSK_API_KEY` | – | Shared secret between backend and kiosk (24+ characters in production) |
| `DATABASE_URL` | `sqlite:///smartattend.db` | SQLAlchemy database URL |
| `CORS_ORIGINS` | `http://localhost:5173` | Allowed frontend origins |
| `HOST` / `PORT` | `0.0.0.0` / `8000` | Bind address |
| `FACE_THRESHOLD` | `70` | LBPH match threshold (lower = stricter) |
| `ENABLE_DISCOVERY` | `0` | Set to `1` to answer kiosk UDP discovery on port 4210 (LAN only) |
| `TELEGRAM_BOT_TOKEN` / `TELEGRAM_CHAT_ID` | – | Optional notifications |

</details>

## 🔧 ESP32-S3 kiosk setup

**Hardware:** ESP32-S3 with an OV3660 camera, AS608 fingerprint sensor, SSD1306 OLED (I²C), RGB LEDs and a buzzer.

| Peripheral | GPIO |
|---|---|
| Fingerprint RX / TX | 4 / 5 |
| OLED SDA / SCL | 26 / 25 |
| LED red / green / blue | 27 / 14 / 12 |
| Buzzer | 13 |

1. In the **Arduino IDE**, install the **esp32** board package (Espressif) and these libraries: **Adafruit Fingerprint Sensor**, **Adafruit SSD1306** and **Adafruit GFX**.
2. Open `esp32/SmartAttend_Kiosk_Realtime/SmartAttend_Kiosk_Realtime.ino` and set:
   - `KEY` to the **same value** as `KIOSK_API_KEY` in `backend/.env`
   - `SETUP_AP_PASSWORD` to your own setup-portal password
3. Select your ESP32-S3 board with **PSRAM enabled**, then upload.
4. On first boot, connect to the **`SmartAttend-Kiosk`** Wi-Fi network, open **http://192.168.4.1** and enter your Wi-Fi details.
5. Start the backend with `ENABLE_DISCOVERY=1` on the **same network**. The kiosk finds it automatically and shows up under **Devices** in the dashboard.

## 📁 Project structure

```text
smartattend/
├── backend/
│   ├── app/
│   │   ├── __init__.py      # app factory, config checks, UDP discovery
│   │   ├── routes.py        # REST API (/api/...)
│   │   ├── models.py        # SQLAlchemy models
│   │   └── face_engine.py   # OpenCV detection + LBPH recognition
│   ├── run.py
│   └── .env.example
├── frontend/                # React + Vite admin dashboard
├── esp32/SmartAttend_Kiosk_Realtime/   # kiosk firmware
└── netlify.toml
```

## ☁️ Deploy your own (dashboard + API)

| | Backend → **Render** | Frontend → **Netlify** |
|---|---|---|
| Root / base dir | `backend` | `frontend` |
| Build | `pip install -r requirements.txt` | `npm ci && npm run build` |
| Start / publish | `gunicorn run:app --workers 1 --threads 4 --timeout 120` | `dist` |
| Env vars | `APP_ENV=production`, admin credentials, `KIOSK_API_KEY`, `CORS_ORIGINS=https://<your-site>.netlify.app` | `VITE_API_BASE=https://<your-render-app>.onrender.com/api` |

> [!NOTE]
> The hosted demo is **dashboard-only with synthetic data**. Kiosks connect over the local network (UDP discovery + HTTP), so the hardware works with a backend on your LAN, not the cloud one. Render's free SQLite storage also resets on restart.

## 🔒 Privacy

Biometric data is sensitive. Never commit `instance/*.db`, face images or real student records. Use fake identities for demos.

## 🗺️ Roadmap

- [ ] HTTPS and per-device keys so kiosks can talk to a cloud backend
- [ ] Tests for enrolment, matching and duplicate-scan rules
- [ ] Encrypted storage for face templates
