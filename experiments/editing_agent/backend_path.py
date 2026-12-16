"""Let the scripts import the backend's plan format (`backend.plan`).

The worker and developers run them as `python experiments/editing_agent/plan.py`:
Python then searches the script's folder, not the repository root, and the project
is not installed as a package. Import this module before `backend`. It appends the
root, so a module of this folder is never shadowed. See decision 0015.
"""

import sys
from pathlib import Path

ROOT = str(Path(__file__).resolve().parents[2])
if ROOT not in sys.path:
    sys.path.append(ROOT)
