"""Every third-party Docker image is pinned by digest, not only by tag (#561).

A tag can be repointed by its owner at any time; a digest cannot. Images we build ourselves are exempt.
"""

import re
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
FILES = [
    ".github/workflows/ci.yml",
    "docker-compose.yml",
    "docker-compose.demo.yml",
    "demo/Dockerfile",
    "demo/emulator/Dockerfile",
]
OWN_IMAGES = {"gstdemo-api", "gstdemo-web", "gstdemo-renderer", "kartaa-aws-emulator"}
REF = re.compile(r"^\s*(?:FROM\s+(?:--platform=\S+\s+)?|image:\s*)(\S+)", re.MULTILINE)
DIGEST = re.compile(r"^[\w./-]+:[\w.-]+@sha256:[0-9a-f]{64}$")


def _refs():
    for name in FILES:
        for ref in REF.findall((ROOT / name).read_text()):
            yield name, ref


def test_third_party_images_are_pinned_by_digest():
    unpinned = []
    for name, ref in _refs():
        if ref in OWN_IMAGES:
            continue
        if not DIGEST.match(ref):
            unpinned.append(f"{name}: {ref}")
    assert not unpinned, "pin these as name:tag@sha256:<index digest>: " + ", ".join(unpinned)


def test_ci_postgres_matches_compose():
    """ci.yml's Postgres service has no Dependabot coverage, so it must move with docker-compose.yml by hand."""
    compose = {ref for _, ref in _refs() if ref.startswith("postgres:")}
    assert len(compose) == 1, f"one Postgres image everywhere, found {sorted(compose)}"


def test_scan_finds_the_known_references():
    refs = [ref for _, ref in _refs()]
    assert sum(r.startswith("postgres:") for r in refs) >= 8
    assert any(r.startswith("python:") for r in refs) and any(r.startswith("rust:") for r in refs)
