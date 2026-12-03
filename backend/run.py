import os
from dotenv import load_dotenv
load_dotenv()

from app import create_app, start_discovery_responder

app = create_app()

# UDP discovery lets ESP32 kiosks on the same LAN find this backend automatically.
# It is off by default because cloud hosts (Render, etc.) don't forward LAN broadcasts.
if os.getenv("ENABLE_DISCOVERY", "0") == "1":
    start_discovery_responder()

if __name__ == "__main__":
    app.run(host=os.getenv("HOST", "0.0.0.0"), port=int(os.getenv("PORT", "8000")), debug=False)
