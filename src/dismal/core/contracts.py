"""What every dismal output contract shares: the head, the bytes, the schema and the write.

A contract is a versioned JSON document a program lands as it is (ADR 0022 §9):
it names itself by ``contract`` and an integer ``contract_version``, carries the
dismal version that wrote it, holds no wall-clock time and no key, and keeps
every value as the agency's text. Each source builds its own documents
(:mod:`dismal.fred.contracts`, :mod:`dismal.bls.contracts`,
:mod:`dismal.bea.contracts`); this module gives them one serialisation, so the
same responses give the same bytes whichever source wrote them.
"""

from __future__ import annotations

import json
import sys
from importlib import resources
from pathlib import Path
from typing import Any

from dismal import __version__


def head(contract: str, version: int) -> dict[str, Any]:
    """The three fields every document starts with."""
    return {"contract": contract, "contract_version": version, "dismal_version": __version__}


def dumps(document: dict[str, Any]) -> bytes:
    """The document's bytes: the key order it was built in, UTF-8, one trailing newline.

    ``allow_nan=False`` and the absence of any float in a document (every value
    is text, every count an integer) keep the bytes exact.
    """
    text = json.dumps(document, indent=2, ensure_ascii=False, allow_nan=False)
    return (text + "\n").encode("utf-8")


def schema_path(package: str, filename: str) -> Path:
    """The installed JSON Schema ``filename`` under ``<package>/schemas/``."""
    resource = resources.files(package).joinpath("schemas").joinpath(filename)
    return Path(str(resource))


def load_schema(package: str, filename: str) -> dict[str, Any]:
    schema: dict[str, Any] = json.loads(schema_path(package, filename).read_text(encoding="utf-8"))
    return schema


def write_document(document: dict[str, Any], output: Path | None) -> bool:
    """Write a document's exact bytes to stdout or ``output``; True if a file was written."""
    data = dumps(document)
    if output is None or str(output) == "-":
        sys.stdout.flush()
        sys.stdout.buffer.write(data)
        sys.stdout.buffer.flush()
        return False
    output.write_bytes(data)
    return True


__all__ = ["dumps", "head", "load_schema", "schema_path", "write_document"]
