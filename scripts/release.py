#!/usr/bin/env python3
"""Build and test RUABoard; add --publish to upload the verified artifacts to PyPI."""

from __future__ import annotations

import argparse
import ast
import hashlib
import importlib.util
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import time
from urllib.error import HTTPError
from urllib.request import urlopen
import venv

ROOT = Path(__file__).resolve().parent.parent


def read_version(root: Path) -> str:
    # Do not import RUABoard: release tooling needs no application dependencies.
    module = ast.parse((root / "ruaboard/__init__.py").read_text(encoding="utf-8"))
    for node in module.body:
        if isinstance(node, ast.Assign) and any(
            isinstance(target, ast.Name) and target.id == "__version__"
            for target in node.targets
        ):
            from packaging.version import Version

            return str(Version(ast.literal_eval(node.value)))
    raise RuntimeError("No __version__ found in ruaboard/__init__.py")


def pypi_release(version: str) -> dict | None:
    try:
        with urlopen(f"https://pypi.org/pypi/ruaboard/{version}/json", timeout=30) as response:
            return json.load(response)
    except HTTPError as error:
        if error.code == 404:
            return None
        raise


def verify_published(version: str, artifacts: list[Path]) -> None:
    expected = {path.name: hashlib.sha256(path.read_bytes()).hexdigest() for path in artifacts}
    for attempt in range(15):
        release = pypi_release(version)
        actual = {
            item["filename"]: item["digests"]["sha256"]
            for item in (release or {}).get("urls", [])
        }
        if all(actual.get(name) == digest for name, digest in expected.items()):
            return
        if any(name in actual and actual[name] != digest for name, digest in expected.items()):
            raise RuntimeError("Published artifact hashes differ from the tested files")
        if attempt < 14:
            time.sleep(2)
    raise RuntimeError("Upload finished, but PyPI has not exposed both artifacts; inspect PyPI before retrying")


def run(*args: str | Path, cwd: Path, env: dict[str, str]) -> None:
    subprocess.run([str(arg) for arg in args], cwd=cwd, env=env, check=True)


def release(root: Path, output: Path, publish: bool) -> None:
    for module in ("build", "twine"):
        if importlib.util.find_spec(module) is None:
            raise RuntimeError("Install release dependencies: python -m pip install build twine")
    version = read_version(root)
    env = os.environ.copy()
    env.pop("PYTHONPATH", None)
    env["PIP_DISABLE_PIP_VERSION_CHECK"] = "1"
    if publish:
        # An explicit --repository-url bypasses .pypirc credentials in Twine.
        from twine.utils import get_repository_from_config

        config_file = env.get("TWINE_CONFIG_FILE", str(Path.home() / ".pypirc"))
        config = get_repository_from_config(config_file, "pypi", None)
        if config["repository"] != "https://upload.pypi.org/legacy/":
            raise RuntimeError("The [pypi] repository must point to https://upload.pypi.org/legacy/")
        env.pop("TWINE_REPOSITORY_URL", None)
        env.pop("TWINE_REPOSITORY", None)
        if pypi_release(version) is not None:
            raise RuntimeError(f"RUABoard {version} is already on PyPI; update __version__ before publishing")

    print(f"Building RUABoard {version}", flush=True)
    with tempfile.TemporaryDirectory(prefix="ruaboard-release-") as directory:
        work = Path(directory)
        staging = work / "dist"
        run(sys.executable, "-m", "build", "--outdir", staging, root, cwd=work, env=env)
        artifacts = [
            staging / f"ruaboard-{version}-py3-none-any.whl",
            staging / f"ruaboard-{version}.tar.gz",
        ]
        if not all(path.is_file() for path in artifacts):
            raise RuntimeError("Build did not produce the expected wheel and source archive")
        run(sys.executable, "-m", "twine", "check", "--strict", *artifacts, cwd=work, env=env)

        print("Testing the wheel in a clean environment outside the checkout", flush=True)
        venv.create(work / "venv", with_pip=True)
        python = work / "venv" / ("Scripts/python.exe" if os.name == "nt" else "bin/python")
        run(python, "-m", "pip", "install", artifacts[0], "pytest", cwd=work, env=env)
        run(python, "-m", "pip", "check", cwd=work, env=env)
        shutil.copytree(root / "ruaboard/tests", work / "tests", ignore=shutil.ignore_patterns("__pycache__"))
        run(python, "-m", "pytest", "-q", "tests", cwd=work, env=env)

        output.mkdir(parents=True, exist_ok=True)
        for artifact in artifacts:
            shutil.copy2(artifact, output / artifact.name)
        if publish:
            print("Uploading the tested artifacts to PyPI", flush=True)
            run(sys.executable, "-m", "twine", "upload", "--non-interactive",
                "--repository", "pypi", *artifacts, cwd=work, env=env)
            verify_published(version, artifacts)
            print(f"Published: https://pypi.org/project/ruaboard/{version}/", flush=True)
        else:
            print(f"Build and tests passed. Artifacts: {output}. Nothing uploaded.", flush=True)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--publish", action="store_true", help="Upload to PyPI after build and tests pass")
    parser.add_argument("--output-dir", type=Path, default=ROOT / "dist", help="Artifact directory (default: repository dist/)")
    args = parser.parse_args(argv)
    try:
        release(ROOT, args.output_dir.resolve(), args.publish)
    except (OSError, RuntimeError, ValueError, subprocess.CalledProcessError) as error:
        print(f"Release failed: {error}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
