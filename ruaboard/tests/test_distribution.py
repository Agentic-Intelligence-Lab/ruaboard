"""Installation tests: run against an installed wheel, sdist, or editable build.

For release checks, copy this test directory outside the checkout before running
pytest so Python cannot silently import unpackaged files from the source tree.
"""

from __future__ import annotations

from importlib import metadata, resources
import json
import os
from pathlib import Path
import re
import subprocess
import sys
import sysconfig
import time
from urllib.error import URLError
from urllib.parse import urlencode
from urllib.request import urlopen
import zipfile

import numpy as np
import pytest

import ruaboard
from ruaboard import SummaryWriter


def _command(entry_point: str) -> list[str]:
    if entry_point == "module":
        return [sys.executable, "-m", "ruaboard"]
    suffix = ".exe" if os.name == "nt" else ""
    executable = Path(sysconfig.get_path("scripts")) / f"ruaboard{suffix}"
    assert executable.is_file(), "The ruaboard console script was not installed"
    return [str(executable)]


def _env() -> dict[str, str]:
    env = os.environ.copy()
    env.pop("PYTHONPATH", None)
    env["PYTHONUNBUFFERED"] = "1"
    return env


def test_distribution_metadata_and_resources() -> None:
    dist = metadata.distribution("ruaboard")
    assert dist.version == ruaboard.__version__
    assert dist.metadata["Requires-Python"] == ">=3.10"
    plugins = {ep.name: ep.load() for ep in dist.entry_points if ep.group == "tensorboard_plugins"}
    assert set(plugins) == {"ruaboard", "projector"}

    with resources.files("tensorboard").joinpath("webfiles.zip").open("rb") as stream:
        with zipfile.ZipFile(stream) as assets:
            assert "index.html" in assets.namelist()
            assert assets.testzip() is None

    static = resources.files("tensorboard.plugins.ruaboard").joinpath("static")
    for name in ("index.js", "styles.css", "logo.svg", "icons/openai.svg", "icons/qwen.svg"):
        assert static.joinpath(name).read_bytes(), name
    projector = resources.files("tensorboard.plugins.projector").joinpath("tf_projector_plugin")
    for name in ("index.js", "projector_binary.html", "projector_binary.js"):
        assert projector.joinpath(name).read_bytes(), name


@pytest.mark.parametrize("entry_point", ["console", "module"])
def test_cli_version_and_import_help(entry_point: str, tmp_path: Path) -> None:
    command = _command(entry_point)
    version = subprocess.run(
        [*command, "--version"], cwd=tmp_path, env=_env(),
        capture_output=True, text=True, check=True, timeout=30,
    )
    assert version.stdout.strip() == f"RUABoard {ruaboard.__version__}"
    help_result = subprocess.run(
        [*command, "import", "--help"], cwd=tmp_path, env=_env(),
        capture_output=True, text=True, check=True, timeout=30,
    )
    assert "--src" in help_result.stdout
    assert "--dst" in help_result.stdout


@pytest.mark.parametrize("entry_point", ["console", "module"])
def test_installed_server_round_trip(entry_point: str, tmp_path: Path) -> None:
    logdir = tmp_path / "runs"
    with SummaryWriter(logdir / "episode", task="Package smoke test") as writer:
        writer.add_rua_step(
            observation=np.full((24, 32, 3), 128, dtype=np.uint8),
            model_response="<think>Check the camera.</think>\n```python\nrobot.stop()\n```",
            execution={"ok": True, "output": "done"},
        )
        writer.add_episode_result(success=True)

    command = [*_command(entry_point), "--logdir", str(logdir), "--host", "127.0.0.1", "--port", "0"]
    # Exercise the default data server and the portable Python reader.
    if entry_point == "module":
        command.append("--load_fast=false")
    server_log = tmp_path / "server.log"
    with server_log.open("w", encoding="utf-8") as output:
        process = subprocess.Popen(
            command, cwd=tmp_path, env=_env(), stdout=output, stderr=subprocess.STDOUT,
        )
        try:
            deadline = time.monotonic() + 45
            base_url = None
            while time.monotonic() < deadline:
                log = server_log.read_text(encoding="utf-8")
                assert process.poll() is None, log
                match = re.search(r"http://127\.0\.0\.1:\d+", log)
                if match:
                    base_url = match.group()
                    try:
                        with urlopen(base_url + "/data/plugin/ruaboard/runs", timeout=2) as response:
                            runs = json.load(response)["runs"]
                        if runs and runs[0].get("success") is True:
                            break
                    except (URLError, TimeoutError):
                        pass
                time.sleep(0.1)
            else:
                pytest.fail(f"Server did not load the episode:\n{server_log.read_text(encoding='utf-8')}")

            for route in (
                "/", "/data/plugin/ruaboard/index.js", "/data/plugin/ruaboard/styles.css",
                "/data/plugin/ruaboard/logo.svg", "/data/plugin/ruaboard/icon?name=openai",
                "/data/plugin/projector/index.js", "/data/plugin/projector/projector_binary.html",
                "/data/plugin/projector/projector_binary.js",
            ):
                with urlopen(base_url + route, timeout=10) as response:
                    assert response.status == 200, route
                    assert response.read(), route

            with urlopen(base_url + "/data/plugins_listing", timeout=10) as response:
                plugins = json.load(response)
            assert list(plugins)[0] == "ruaboard"
            assert plugins["ruaboard"]["enabled"]
            assert plugins["scalars"]["enabled"]
            query = urlencode({"run": runs[0]["run_id"]})
            with urlopen(base_url + "/data/plugin/ruaboard/episode?" + query, timeout=10) as response:
                episode = json.load(response)
            assert episode["result"]["success"] is True
            assert len(episode["steps"]) == 1
            camera = next(iter(episode["steps"][0]["cameras"]["rgb"].values()))
            media_query = camera["url"].split("?", 1)[1]
            with urlopen(base_url + "/data/plugin/ruaboard/media?" + media_query, timeout=10) as response:
                assert response.headers.get_content_type() == "image/png"
                assert response.read().startswith(b"\x89PNG")
        finally:
            process.terminate()
            try:
                process.wait(timeout=10)
            except subprocess.TimeoutExpired:
                process.kill()
                process.wait(timeout=10)
