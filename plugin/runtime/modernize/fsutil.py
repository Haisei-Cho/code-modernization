"""Atomic file replacement that tolerates Windows.

On Windows, ``os.replace`` fails with a PermissionError while another process (a reader, an indexer, an antivirus
scan) has the target open for a moment. Retrying for a short while is the usual remedy; on other systems the first
attempt succeeds.
"""

from __future__ import annotations

import os
import time
from pathlib import Path


def replace(source: str | Path, target: str | Path, attempts: int = 40, pause: float = 0.05) -> None:
    for attempt in range(attempts):
        try:
            os.replace(source, target)
            return
        except PermissionError:
            if attempt == attempts - 1:
                raise
            time.sleep(pause * (1 + attempt // 10))
