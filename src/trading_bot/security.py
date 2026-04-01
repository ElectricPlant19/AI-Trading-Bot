from __future__ import annotations

import hashlib
from pathlib import Path


def sha256_file(path: str) -> str:
    content = Path(path).read_bytes()
    return hashlib.sha256(content).hexdigest()


def verify_file_hash(path: str, expected_hash: str) -> bool:
    return sha256_file(path) == expected_hash
