"""RUABoard: TensorBoard-based Studio Dashboard & Structured Logger for Robot-Use Agents."""

from ruaboard.importer import import_cleanrua_directory, import_cleanrua_run
from ruaboard.writer import RUAWriter

# Drop-in alias for CleanRL / CleanRUA scripts using `from ruaboard import SummaryWriter`
SummaryWriter = RUAWriter

__all__ = [
    "RUAWriter",
    "SummaryWriter",
    "import_cleanrua_run",
    "import_cleanrua_directory",
]
