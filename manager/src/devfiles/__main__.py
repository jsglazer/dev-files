"""Command line entry point."""

import argparse
import sys
from pathlib import Path

from devfiles import __version__


def main() -> int:
    parser = argparse.ArgumentParser(prog="devfiles", description="A keyboard-first file manager.")
    parser.add_argument(
        "folder", nargs="?", type=Path, help="a folder to show; the last tabs open without one"
    )
    parser.add_argument("--version", action="version", version=f"DevFiles {__version__}")
    arguments = parser.parse_args()
    if arguments.folder and not arguments.folder.is_dir():
        parser.error(f"{arguments.folder} is not a folder")

    from devfiles.app import DevFilesApp

    app = DevFilesApp(start=arguments.folder)
    app.run()
    return app.return_code or 0


if __name__ == "__main__":
    sys.exit(main())
