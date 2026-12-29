"""Stand-ins only: no test touches real lights, Spotify, systemd or a relay."""
import os
import sys
import tempfile

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
HOME = tempfile.mkdtemp(prefix="puca-test-")
# set before server modules are imported: they read these at import time
# Playwright keeps its browsers under the real home folder: note where before moving HOME
os.environ.setdefault("PLAYWRIGHT_BROWSERS_PATH", os.path.expanduser("~/.cache/ms-playwright"))
os.environ["HOME"] = HOME
os.environ["PUCA_ENV"] = os.path.join(HOME, "env")
os.environ.pop("PUCA_SPOTIFY_TOKEN", None)
open(os.environ["PUCA_ENV"], "w").close()
sys.path.insert(0, os.path.join(ROOT, "server"))
