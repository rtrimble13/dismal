"""What the BLS and BEA contract tests share: replaying recorded exchanges, and the expected bytes.

A fixture is a JSON file written by hand with invented ids and values: the
command's ``args``, its ``exit_code``, phrases its stderr must hold, and the
``exchanges`` (each request dismal must send, and the answer) replayed strictly
in order. A successful run's stdout must equal the committed file under
``expected/``; rewrite those with ``DISMAL_REGENERATE_CONTRACTS=1`` and review
the diff (docs/development.md, "Contract fixtures").
"""

from __future__ import annotations

import json
import os
import re
from collections.abc import Callable
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

import httpx
import jsonschema

import dismal

VERSION_TOKEN = "@DISMAL_VERSION@"
REGENERATE = os.environ.get("DISMAL_REGENERATE_CONTRACTS") == "1"

#: Turns a request into what a fixture records of it (the key left out).
Recorder = Callable[[httpx.Request], dict[str, Any]]


@dataclass
class Replay:
    """Serves recorded exchanges in order; any request that differs fails the test."""

    exchanges: list[dict[str, Any]]
    recorded: Recorder
    key: str
    served: int = 0
    mismatches: list[str] = field(default_factory=list)

    def handler(self, request: httpx.Request) -> httpx.Response:
        got = self.recorded(request)
        if self.served >= len(self.exchanges):
            self.mismatches.append(f"unexpected request {got}")
            return httpx.Response(599, text="no recorded exchange left")
        exchange = self.exchanges[self.served]
        self.served += 1
        want = {k: v for k, v in exchange.items() if k in got}
        if got != want:
            self.mismatches.append(f"request {self.served}: got {got}, recorded {want}")
            return httpx.Response(599, text="request differs from the recording")
        return httpx.Response(exchange["status"], json=exchange["body"])

    @property
    def transport(self) -> httpx.MockTransport:
        return httpx.MockTransport(self.handler)

    def assert_complete(self) -> None:
        assert not self.mismatches, self.mismatches
        assert self.served == len(self.exchanges), (
            f"{len(self.exchanges) - self.served} recorded exchange(s) never requested"
        )


def plain(text: str) -> str:
    """A usage error as words: no ANSI styling, no panel border, one space between words.

    Typer draws errors in a Rich panel and styles option names when it thinks it is
    writing to a terminal, which it assumes on CI (``GITHUB_ACTIONS``), so a phrase
    such as ``--years`` arrives split by escape codes and can wrap across lines.
    """
    text = re.sub(r"\x1b\[[0-9;]*m", "", text)
    return " ".join(re.sub(r"[\u2500-\u257f]", " ", text).split())


def load_fixture(directory: Path, name: str) -> dict[str, Any]:
    fixture: dict[str, Any] = json.loads((directory / f"{name}.json").read_text("utf-8"))
    return fixture


def normalised(stdout: bytes) -> bytes:
    """The version is the release's, not the fixture's: compare it as a token."""
    return stdout.replace(
        f'"dismal_version": "{dismal.__version__}"'.encode(),
        f'"dismal_version": "{VERSION_TOKEN}"'.encode(),
    )


def check_expected(path: Path, stdout: bytes) -> None:
    got = normalised(stdout)
    if REGENERATE:
        path.write_bytes(got)
    assert path.exists(), f"no expected file {path}; regenerate and review it"
    assert got == path.read_bytes()


def validate(document: dict[str, Any], schema: dict[str, Any]) -> None:
    jsonschema.Draft202012Validator.check_schema(schema)
    jsonschema.Draft202012Validator(schema).validate(document)


def floats_in(node: Any) -> list[Any]:
    """Every float anywhere in a decoded document (there must be none)."""
    if isinstance(node, float):
        return [node]
    if isinstance(node, dict):
        return [f for v in node.values() for f in floats_in(v)]
    if isinstance(node, list):
        return [f for v in node for f in floats_in(v)]
    return []
