"""Distribution, wheel/sdist self-containment, CLI stdio default, and release workflow supply-chain tests."""

from __future__ import annotations

import hashlib
import json
import os
import re
import subprocess
import sys
import tarfile
import zipfile
from pathlib import Path

import pytest

REPO_ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(REPO_ROOT))

import server  # noqa: E402
from server.mcp_server import SERVER_INFO, cli_main, main  # noqa: E402


def test_cli_version_and_mutually_exclusive_transport_flags(capsys: pytest.CaptureFixture[str]) -> None:
    with pytest.raises(SystemExit) as exc_cli:
        cli_main(["--version"])
    assert exc_cli.value.code == 0
    out_cli = capsys.readouterr().out.strip()
    assert out_cli == f"hk-rules-mcp {server.__version__}"
    assert SERVER_INFO["version"] == server.__version__

    with pytest.raises(SystemExit) as exc_mod:
        main(["--version"])
    assert exc_mod.value.code == 0
    assert capsys.readouterr().out.strip() == f"hk-rules-mcp {server.__version__}"

    with pytest.raises(SystemExit) as exc_conflict:
        cli_main(["--stdio", "--http"])
    assert exc_conflict.value.code == 2
    capsys.readouterr()


def test_cli_main_defaults_to_stdio_without_flags() -> None:
    req_lines = (
        "\n".join(
            [
                json.dumps({"jsonrpc": "2.0", "id": 1, "method": "initialize", "params": {}}),
                json.dumps({"jsonrpc": "2.0", "method": "notifications/initialized"}),
                json.dumps(
                    {
                        "jsonrpc": "2.0",
                        "id": 2,
                        "method": "tools/call",
                        "params": {
                            "name": "hk_stamp_duty_eval",
                            "arguments": {
                                "instrument_type": "residential",
                                "consideration_cents": 10_500_000_000,
                                "execution_date": "2026-06-15",
                            },
                        },
                    }
                ),
            ]
        )
        + "\n"
    )
    proc = subprocess.run(
        [sys.executable, "-c", "from server.mcp_server import cli_main; raise SystemExit(cli_main([]))"],
        cwd=str(REPO_ROOT),
        input=req_lines,
        text=True,
        capture_output=True,
        check=True,
        timeout=15,
    )
    assert proc.stderr == ""
    responses = [json.loads(ln) for ln in proc.stdout.strip().splitlines()]
    assert len(responses) == 2
    assert responses[0]["result"]["serverInfo"] == {"name": "hk-rules-mcp", "version": server.__version__}
    assert responses[1]["result"]["structuredContent"]["duty_cents"] == 575_000_000


def test_wheel_and_sdist_bundle_locked_facts_and_run_outside_repo(tmp_path: Path) -> None:
    build_root = tmp_path / "build_work"
    dist_dir = tmp_path / "dist"
    build_proc = subprocess.run(
        [
            sys.executable,
            "setup.py",
            "build",
            "--build-base",
            str(build_root),
            "bdist_wheel",
            "--dist-dir",
            str(dist_dir),
            "--bdist-dir",
            str(tmp_path / "bdist_tmp"),
            "sdist",
            "--dist-dir",
            str(dist_dir),
        ],
        cwd=str(REPO_ROOT),
        capture_output=True,
        text=True,
        timeout=30,
    )
    assert build_proc.returncode == 0, f"Wheel/sdist build failed:\n{build_proc.stderr}"

    # Working tree must remain completely untouched (no server/_data generated in-place)
    assert not (REPO_ROOT / "server" / "_data").exists()

    wheels = list(dist_dir.glob("hk_rules_mcp-*.whl"))
    sdists = list(dist_dir.glob("hk_rules_mcp-*.tar.gz"))
    assert len(wheels) == 1
    assert len(sdists) == 1

    lock_doc = json.loads((REPO_ROOT / "facts" / "lock.json").read_text(encoding="utf-8"))

    with tarfile.open(sdists[0], "r:gz") as tf:
        sdist_names = set(tf.getnames())
    prefix = f"hk_rules_mcp-{server.__version__}"
    for rel in ("LICENSE", "README.md", "pyproject.toml", "setup.py", "server.json", "facts/lock.json"):
        assert f"{prefix}/{rel}" in sdist_names, f"Missing {rel} in sdist archive"
    for pin in lock_doc["pins"]:
        assert f"{prefix}/{pin['file']}" in sdist_names, f"Missing {pin['file']} in sdist archive"

    site_pkgs = tmp_path / "isolated_site_packages"
    site_pkgs.mkdir(parents=True, exist_ok=True)

    with zipfile.ZipFile(wheels[0]) as zf:
        wheel_names = set(zf.namelist())
        assert "server/_data/server.json" in wheel_names
        assert "server/_data/facts/lock.json" in wheel_names
        # Never pollute top-level site-packages with bare facts/ or server.json
        assert not any(n.startswith("facts/") or n == "server.json" for n in wheel_names)

        ep_files = [n for n in wheel_names if n.endswith(".dist-info/entry_points.txt")]
        assert len(ep_files) == 1
        ep_text = zf.read(ep_files[0]).decode("utf-8")
        assert "hk-rules-mcp = server.mcp_server:cli_main" in ep_text

        for pin in lock_doc["pins"]:
            rel_name = Path(pin["file"]).name
            bundled_path = f"server/_data/facts/{rel_name}"
            assert bundled_path in wheel_names, f"Missing bundled fact {bundled_path} in wheel"
            raw_bytes = zf.read(bundled_path)
            assert hashlib.sha256(raw_bytes).hexdigest() == pin["sha256"]

        zf.extractall(site_pkgs)

    isolated_cwd = tmp_path / "empty_cwd"
    isolated_cwd.mkdir()
    env = os.environ.copy()
    existing_pp = env.get("PYTHONPATH", "")
    env["PYTHONPATH"] = f"{site_pkgs}{os.pathsep}{existing_pp}" if existing_pp else str(site_pkgs)

    probe_code = """
import json, pathlib, sys
import server
from fastapi.testclient import TestClient
from server import mcp_server

pkg_file = pathlib.Path(mcp_server.__file__).resolve()
assert str(pkg_file).startswith(sys.argv[1]), f"Loaded non-isolated module: {pkg_file}"
assert not (pkg_file.parent.parent / "facts").exists()

manifest = mcp_server.execute_tool("hk_rules_manifest", {})
assert manifest["gazetted_holidays_loaded"] >= 50
assert len(manifest["fact_lock"]["pins"]) >= 4

stamp = mcp_server.execute_tool(
    "hk_stamp_duty_eval",
    {"instrument_type": "residential", "consideration_cents": 460_000_000, "execution_date": "2026-06-15"},
)
assert stamp["duty_cents"] == 7_750_000
assert stamp["fact_provenance"][0]["file"] == "facts/cap117_stamp_duty_20260226.json"

nar1 = mcp_server.execute_tool(
    "hk_deadline_penalty_eval",
    {"regime": "cap622_nar1", "anchor_date": "2026-11-13", "submission_date": "2026-12-28", "company_category": "private"},
)
assert nar1["is_on_time"] is True
assert nar1["fee_cents"] == 10_500

wk = TestClient(mcp_server.app).get("/.well-known/mcp.json")
assert wk.status_code == 200
assert wk.json()["name"] == "io.github.DUCKJAIII/hk-rules-mcp"
assert wk.json()["packages"][0]["identifier"] == "hk-rules-mcp"
print("ISOLATED_WHEEL_OK")
"""
    proc = subprocess.run(
        [sys.executable, "-I", "-c", f"import sys; sys.path.insert(0, sys.argv[1])\n{probe_code}", str(site_pkgs)],
        cwd=str(isolated_cwd),
        env=env,
        text=True,
        capture_output=True,
        check=True,
        timeout=15,
    )
    assert "ISOLATED_WHEEL_OK" in proc.stdout


def test_release_workflow_supply_chain_pins_and_readme_marker() -> None:
    wf_path = REPO_ROOT / ".github" / "workflows" / "release.yml"
    assert wf_path.is_file()
    wf_text = wf_path.read_text(encoding="utf-8")

    uses_targets = re.findall(r"^\s*-?\s*uses:\s*([^\s#]+)", wf_text, re.MULTILINE)
    assert len(uses_targets) >= 5
    sha_pin_re = re.compile(r"^[A-Za-z0-9_.-]+/[A-Za-z0-9_.-]+@[0-9a-f]{40}$")
    for target in uses_targets:
        assert sha_pin_re.match(target), f"Unpinned GitHub Action in release.yml: {target!r}"

    assert re.search(r"MCP_PUBLISHER_LINUX_AMD64_SHA256:\s*[0-9a-f]{64}", wf_text)
    assert "sha256sum -c -" in wf_text
    assert "id-token: write" in wf_text

    readme_text = (REPO_ROOT / "README.md").read_text(encoding="utf-8")
    assert "mcp-name: io.github.DUCKJAIII/hk-rules-mcp" in readme_text
