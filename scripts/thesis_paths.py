"""Shared data locations. Large RWGPS data lives on F: (moved off C: on 2026-11-29).

Override with the environment variable THESIS_RWGPS_DIR if the drive letter changes.
"""
import os
from pathlib import Path

RWGPS_DIR = Path(os.environ.get("THESIS_RWGPS_DIR", r"F:\UPENN\Thesis\data\rwgps"))
