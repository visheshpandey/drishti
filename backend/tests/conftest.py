import os
import sys
import tempfile
from pathlib import Path

os.environ.setdefault("DRISHTI_MODE", "demo")
os.environ.setdefault("CACHE_DIR", tempfile.mkdtemp(prefix="drishti-test-"))
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
