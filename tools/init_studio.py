"""Create both private stores on a fresh Windows installation only."""
import os
from pathlib import Path
from studio_memory import Store, BASE
from evolution_store import Evolution
if __name__ == "__main__":
    if os.name != "nt":
        raise SystemExit("This beta targets Windows.")
    paths = [BASE/"memory/studio/studio.sqlite3", BASE/"evolution/studio/ledger.sqlite3"]
    if any(p.exists() for p in paths):
        raise SystemExit("Existing studio detected. Inspect or restore the existing stores instead.")
    for cls, path in zip((Store, Evolution), paths):
        db=cls().db
        try:
            if db.execute("pragma integrity_check").fetchone()[0] != "ok":
                raise RuntimeError(path)
            print("Initialized",path)
        finally:
            db.close()
