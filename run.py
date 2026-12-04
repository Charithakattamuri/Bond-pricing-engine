"""Entry point shim: `python run.py <demo|price-csv|make-sample>` (adds ./src to sys.path)."""
import pathlib
import sys

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent / "src"))
from bondengine.cli import main  # noqa: E402

if __name__ == "__main__":
    sys.exit(main())
