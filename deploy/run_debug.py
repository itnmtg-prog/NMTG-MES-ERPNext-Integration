# --- path shim: lets this file run from a subfolder ---
import os as _os
import sys as _sys
_sys.path.insert(0, _os.path.dirname(_os.path.dirname(_os.path.abspath(__file__))))
# --- end path shim ---

import sys
import os
import logging
import traceback
import threading
import faulthandler

# 1. Dump low-level fatal crashes (segfaults, native crashes) to a file
faulthandler.enable(file=open("crash_native.log", "a"), all_threads=True)

# 2. Catch ANY uncaught exception in the MAIN thread
def log_unhandled(exc_type, exc_value, exc_tb):
    with open("crash_main.log", "a") as f:
        f.write("\n--- MAIN THREAD CRASH ---\n")
        traceback.print_exception(exc_type, exc_value, exc_tb, file=f)
    sys.__excepthook__(exc_type, exc_value, exc_tb)


sys.excepthook = log_unhandled

# 3. Catch uncaught exceptions in ANY background thread (Python 3.8+)
def log_thread_exception(args):
    with open("crash_thread.log", "a") as f:
        f.write(f"\n--- THREAD CRASH: {args.thread.name} ---\n")
        traceback.print_exception(args.exc_type, args.exc_value, args.exc_traceback, file=f)

threading.excepthook = log_thread_exception

# 4. Full logging setup — capture everything Flask/Werkzeug logs
logging.basicConfig(
    filename="jms_full.log",
    level=logging.DEBUG,
    format="%(asctime)s [%(levelname)s] %(name)s: %(message)s",
)
console = logging.StreamHandler()
console.setLevel(logging.DEBUG)
logging.getLogger().addHandler(console)

# 5. Log every atexit call — tells us if something is deliberately calling exit
import atexit
def log_exit():
    with open("crash_exit.log", "a") as f:
        f.write(f"\n--- ATEXIT TRIGGERED at {os.getpid()} ---\n")
        traceback.print_stack(file=f)
atexit.register(log_exit)

print(f"[run_debug] Starting with PID {os.getpid()}")

# 6. Now actually import and run the real app
from app import app

if __name__ == "__main__":
    app.run(
        host="0.0.0.0",
        port=5000,
        debug=False,
        use_reloader=False,
        threaded=True,
    )
