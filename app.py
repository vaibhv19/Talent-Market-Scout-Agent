"""Streamlit root entrypoint for Talent Market Scout (Phase 9, Task 67, FR-24).

Launch with:
    streamlit run app.py
"""

from __future__ import annotations

from pathlib import Path
import sys

_SRC_DIR = Path(__file__).resolve().parent / "src"
if str(_SRC_DIR) not in sys.path:
    sys.path.insert(0, str(_SRC_DIR))

from talent_scout.ui.app import main  # noqa: E402

if __name__ == "__main__":
    main()
