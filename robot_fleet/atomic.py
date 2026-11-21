"""Write a text file atomically: a temp file in the same folder, fsync, then rename over the target.

What: `write_text_atomic(path, text)`. Why: a crash or a full disk never leaves a half-written yaml or history file.
How to switch off: nothing to switch; it is a helper (fleet.yaml save and the goal history use it).
"""

from __future__ import annotations

import os
import shutil
import tempfile
from pathlib import Path


def write_text_atomic(path, text: str) -> None:
    p = Path(path)
    fd, tmp = tempfile.mkstemp(dir=p.parent, prefix=p.name + ".", suffix=".tmp")
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as f:
            f.write(text)
            f.flush()
            os.fsync(f.fileno())
        if p.exists():
            shutil.copymode(p, tmp)
        os.replace(tmp, p)
    except BaseException:
        Path(tmp).unlink(missing_ok=True)
        raise
