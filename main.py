#!/usr/bin/env python3
"""Sandbox entrypoint: copy the bind receipt to /output, nothing else.

The live bot is bot.py and runs on the entrant's own machine; the
grader sandbox has no network and no secrets, so this file only hands
over PREDICTED.json byte for byte.
"""

import os
import shutil
from pathlib import Path


def main() -> None:
    source = Path(__file__).with_name("PREDICTED.json")
    out_dir = Path(os.environ.get("MAKEFUN_OUTPUT_DIR", "/output"))
    out_dir.mkdir(parents=True, exist_ok=True)
    shutil.copyfile(source, out_dir / "PREDICTED.json")


if __name__ == "__main__":
    main()
