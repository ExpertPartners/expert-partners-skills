#!/usr/bin/env python3
"""Marketplace entry for the one canonical owned-window lifecycle hook."""

from pathlib import Path
import os
import runpy

os.environ["EP_NATIVE_TAB_TRACKING"] = "1"

runpy.run_path(
    str(
        Path(__file__).resolve().parents[1]
        / "skills/browser-automation/scripts/browser_window_cleanup.py"
    ),
    run_name="__main__",
)
