import os
from dotenv import load_dotenv
load_dotenv()

from app import create_app

app = create_app()

if __name__ == "__main__":
    # UDP discovery is intentionally disabled for cloud hosting.
    # It only works when the ESP32 and backend share a local network.
    app.run(host="0.0.0.0", port=int(os.getenv("PORT", "8000")), debug=False)
