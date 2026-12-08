# --- path shim: lets this file run from a subfolder ---
import os as _os
import sys as _sys
_sys.path.insert(0, _os.path.dirname(_os.path.dirname(_os.path.abspath(__file__))))
# --- end path shim ---

import os
import traceback
from waitress import serve

BASE_DIR = os.path.dirname(os.path.abspath(__file__))
LOG_FILE = os.path.join(BASE_DIR, "jms_server_error.log")

try:
    from app import app

    print("==========================================")
    print("NMTG JMS PRODUCTION SERVER STARTED")
    print("URL: http://127.0.0.1:5000")
    print("LAN: http://192.168.1.29:5000")
    print("==========================================")

    serve(
        app,
        host="0.0.0.0",
        port=5000,
        threads=16,
        connection_limit=1000,
        cleanup_interval=30,
        channel_timeout=120
    )

except Exception:
    error_text = traceback.format_exc()
    print(error_text)

    with open(LOG_FILE, "a", encoding="utf-8") as f:
        f.write(error_text)
        f.write("\n\n")

    input("Server error. Press Enter to close...")
