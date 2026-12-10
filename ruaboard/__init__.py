"""RUABoard: TensorBoard-based Studio Dashboard & Painless Logger for Robot-Use Agents."""

__version__ = "0.1.0"

from ruaboard.importer import import_cleanrua_directory, import_cleanrua_run
from ruaboard.parsers import (
    parse_execution,
    parse_model_response,
    parse_observation,
)
from ruaboard.writer import ExecCapture, RUAWriter

# Drop-in alias for scripts using `from ruaboard import SummaryWriter`
SummaryWriter = RUAWriter

__all__ = [
    "ExecCapture",
    "RUAWriter",
    "SummaryWriter",
    "import_cleanrua_run",
    "import_cleanrua_directory",
    "parse_observation",
    "parse_model_response",
    "parse_execution",
]
