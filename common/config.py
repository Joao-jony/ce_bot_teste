import json
from pathlib import Path

_HERE = Path(__file__).resolve().parent  # common/

# Procura config.json: primeiro ao lado do config.py, depois na pasta pai (bot/)
_candidates = [
    _HERE / "config.json",           # common/config.json
    _HERE.parent / "config.json",    # bot/config.json
]

_config_path = next((p for p in _candidates if p.exists()), None)

if _config_path is None:
    raise FileNotFoundError(
        f"config.json não encontrado. Locais procurados:\n"
        + "\n".join(f"  {p}" for p in _candidates)
    )

CONFIG = json.loads(_config_path.read_text())