"""Direct entrypoint for running the Export Container Tracker CLI."""

from __future__ import annotations

import sys
from pathlib import Path

# Allow running directly as `python container_tracker/track_containers.py ...`
ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from container_tracker.cli import main  # noqa: E402

if __name__ == "__main__":
    raise SystemExit(main())
