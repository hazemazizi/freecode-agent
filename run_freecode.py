"""Launcher: runs FreeCode from this folder without installing it as a package."""
import os
import sys

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "src"))

from freecode.cli import main  # noqa: E402

if __name__ == "__main__":
    main()
