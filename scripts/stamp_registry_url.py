#!/usr/bin/env python3
"""Validate or stamp the live remote MCP URL and PyPI metadata in Official MCP Registry `server.json`."""

from __future__ import annotations

import argparse
import json
import re
import sys
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parent.parent
SERVER_JSON_PATH = REPO_ROOT / "server.json"
PYPROJECT_PATH = REPO_ROOT / "pyproject.toml"
SERVER_INIT_PATH = REPO_ROOT / "server" / "__init__.py"
README_PATH = REPO_ROOT / "README.md"

EXPECTED_SCHEMA = "https://static.modelcontextprotocol.io/schemas/2025-12-11/server.schema.json"
VERSION_RE = re.compile(r'^version\s*=\s*"([^"]+)"', re.MULTILINE)
NAME_RE = re.compile(r'^name\s*=\s*"([^"]+)"', re.MULTILINE)
INIT_VERSION_RE = re.compile(r'^__version__\s*=\s*"([^"]+)"', re.MULTILINE)


def read_pyproject_meta() -> tuple[str, str]:
    raw = PYPROJECT_PATH.read_text(encoding="utf-8")
    n_match = NAME_RE.search(raw)
    v_match = VERSION_RE.search(raw)
    if not n_match or not v_match:
        raise ValueError("Could not parse name/version from pyproject.toml")
    return n_match.group(1), v_match.group(1)


def read_server_init_version() -> str:
    m = INIT_VERSION_RE.search(SERVER_INIT_PATH.read_text(encoding="utf-8"))
    if not m:
        raise ValueError("Could not parse __version__ from server/__init__.py")
    return m.group(1)


def validate_manifest(doc: dict) -> list[str]:
    errors: list[str] = []
    pkg_name, expected_ver = read_pyproject_meta()
    init_ver = read_server_init_version()
    if init_ver != expected_ver:
        errors.append(f"server/__init__.py __version__ {init_ver!r} != pyproject.toml {expected_ver!r}")

    if doc.get("$schema") != EXPECTED_SCHEMA:
        errors.append(f"$schema must equal {EXPECTED_SCHEMA!r}")
    name = str(doc.get("name", ""))
    if not name.startswith("io.github.DUCKJAIII/"):
        errors.append("name must start with verified GitHub namespace 'io.github.DUCKJAIII/'")
    desc = str(doc.get("description", ""))
    if not (1 <= len(desc) <= 100):
        errors.append(f"description length must be 1..100 chars for MCP Registry (got {len(desc)})")
    if doc.get("version") != expected_ver:
        errors.append(f"server.json version {doc.get('version')!r} != pyproject.toml {expected_ver!r}")

    readme_raw = README_PATH.read_text(encoding="utf-8")
    expected_marker = f"mcp-name: {name}"
    if expected_marker not in readme_raw:
        errors.append(f"README.md missing PyPI MCP Registry ownership marker {expected_marker!r}")

    packages = doc.get("packages")
    if not isinstance(packages, list) or not packages:
        errors.append("packages must be a non-empty list registering the PyPI stdio distribution")
    else:
        p0 = packages[0]
        if p0.get("registryType") != "pypi":
            errors.append("packages[0].registryType must be 'pypi'")
        if p0.get("identifier") != pkg_name:
            errors.append(f"packages[0].identifier {p0.get('identifier')!r} != pyproject.toml {pkg_name!r}")
        if p0.get("version") != expected_ver:
            errors.append(f"packages[0].version {p0.get('version')!r} != pyproject.toml {expected_ver!r}")
        transport = p0.get("transport")
        if not isinstance(transport, dict) or transport.get("type") != "stdio":
            errors.append("packages[0].transport.type must be 'stdio'")

    remotes = doc.get("remotes")
    if not isinstance(remotes, list) or not remotes:
        errors.append("remotes must be a non-empty list")
    else:
        r0 = remotes[0]
        if r0.get("type") != "streamable-http":
            errors.append("remotes[0].type must be 'streamable-http'")
        url = str(r0.get("url", ""))
        if not (url.startswith("https://") and url.endswith("/mcp")):
            errors.append(f"remotes[0].url must be https://.../mcp (got {url!r})")
    return errors


def main() -> int:
    parser = argparse.ArgumentParser(description="Validate or stamp remote URL in server.json.")
    parser.add_argument("remote_url", nargs="?", help="Optional https://.../mcp URL to stamp.")
    parser.add_argument("--check", action="store_true", help="Validate server.json without modifying.")
    args = parser.parse_args()

    doc = json.loads(SERVER_JSON_PATH.read_text(encoding="utf-8"))
    if args.remote_url and not args.check:
        url = args.remote_url.strip()
        doc["remotes"] = [{"type": "streamable-http", "url": url}]
        errs = validate_manifest(doc)
        if errs:
            for e in errs:
                print(f"FAIL: {e}", file=sys.stderr)
            return 1
        SERVER_JSON_PATH.write_text(json.dumps(doc, indent=2) + "\n", encoding="utf-8")
        print(f"Stamped {url} into {SERVER_JSON_PATH}")
        return 0

    errs = validate_manifest(doc)
    if errs:
        for e in errs:
            print(f"FAIL: {e}", file=sys.stderr)
        return 1
    print(f"PASS: server.json valid ({doc['name']} v{doc['version']}, desc={len(doc['description'])}/100 chars)")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
