"""Add series bibles to the library so reviews recognise them from the faces in an upload.

    python add_series.py "/path/to/<Series>"        # a folder with series.json and cast/
    python add_series.py /path/to/examples --all     # every series folder inside
"""
import sys
from pathlib import Path

from app.pipeline import series


def main() -> None:
    src = Path(sys.argv[1]).expanduser()
    folders = [p for p in sorted(src.iterdir()) if (p / "series.json").exists()] if "--all" in sys.argv else [src]
    for f in folders:
        dst = series.import_folder(f)
        entry = series._load(dst)
        n = {k: len(v) for k, v in (entry or {}).get("cast", {}).items()}
        print(f"{dst.name}: {sum(n.values())} reference faces for {len(n)} characters {n}")


if __name__ == "__main__":
    main()
