"""Identify the engine actually running, independently of the enclosing runner."""
from hashlib import sha256
from pathlib import Path
import json


def engine_digest():
    root = Path(__file__).resolve().parent
    hashes = {p.name: sha256(p.read_bytes()).hexdigest() for p in root.glob('*.py')}
    return sha256(json.dumps(hashes,sort_keys=True,separators=(',',':')).encode()).hexdigest()

