"""Offline .eprj3 / .epro JLCEDA Pro project archive inspector (zero GUI dependency)."""

from __future__ import annotations

import json
import zipfile
from pathlib import Path
from typing import Any


def inspect_eprj3(archive_path: str | Path) -> dict[str, Any]:
    """Inspect a JLCEDA Pro .eprj3 / .epro archive offline and extract structured metadata."""
    p = Path(archive_path)
    if not p.is_file():
        raise FileNotFoundError(f"工程文件不存在: {p}")
    if not zipfile.is_zipfile(p):
        raise ValueError(f"文件不是有效的 ZIP/.eprj3 归档格式: {p}")

    summary: dict[str, Any] = {
        "file": str(p),
        "sizeBytes": p.stat().st_size,
        "entryCount": 0,
        "projectJson": None,
        "schematics": [],
        "pcbs": [],
        "symbols": 0,
        "footprints": 0,
        "devices": 0,
        "otherEntries": [],
    }

    with zipfile.ZipFile(p, "r") as zf:
        names = zf.namelist()
        summary["entryCount"] = len(names)
        for name in names:
            low = name.lower()
            if low == "project.json" or low.endswith("/project.json"):
                try:
                    summary["projectJson"] = json.loads(zf.read(name).decode("utf-8", errors="replace"))
                except Exception:
                    summary["projectJson"] = {"rawError": "Failed to parse project.json"}
            elif low.endswith(".esch") or "/sheet/" in low:
                summary["schematics"].append(name)
            elif low.endswith(".epcb") or "/pcb/" in low:
                summary["pcbs"].append(name)
            elif low.endswith(".esym") or "/symbol/" in low:
                summary["symbols"] += 1
            elif low.endswith(".efoo") or "/footprint/" in low:
                summary["footprints"] += 1
            elif "/device/" in low:
                summary["devices"] += 1
            else:
                if len(summary["otherEntries"]) < 20:
                    summary["otherEntries"].append(name)

    return summary
