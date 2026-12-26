"""Source text of the core catalogue: catalogue.py and the files of src/services/."""
from pathlib import Path

SRC = Path(__file__).resolve().parents[2] / "src"


def catalogue_text() -> str:
    parts = [(SRC / "catalogue.py").read_text()]
    parts += [p.read_text() for p in sorted((SRC / "services").glob("*.py"))]
    return "\n".join(parts)


def labctl_text() -> str:
    """Source text of the mlsk command: labctl.py and the files of src/cli/."""
    parts = [(SRC / "labctl.py").read_text()]
    parts += [p.read_text() for p in sorted((SRC / "cli").glob("*.py"))]
    return "\n".join(parts)
