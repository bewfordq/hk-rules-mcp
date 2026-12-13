"""Setuptools build hook bundling repo-root `facts/*.json` and `server.json` into wheels."""

from __future__ import annotations

import shutil
from pathlib import Path

from setuptools import setup
from setuptools.command.build_py import build_py


class BundleFactsBuildPy(build_py):
    """Copy SHA-256-locked `facts/*.json` and `server.json` into `server/_data/` inside wheels."""

    def run(self) -> None:
        super().run()
        root = Path(__file__).resolve().parent
        target_dir = Path(self.build_lib) / "server" / "_data"
        facts_dst = target_dir / "facts"
        facts_dst.mkdir(parents=True, exist_ok=True)

        facts_src = root / "facts"
        if facts_src.is_dir():
            for src_file in sorted(facts_src.glob("*.json")):
                shutil.copy2(src_file, facts_dst / src_file.name)

        server_json_src = root / "server.json"
        if server_json_src.is_file():
            shutil.copy2(server_json_src, target_dir / "server.json")


setup(cmdclass={"build_py": BundleFactsBuildPy})
