"""Publication guard tests; never contact PyPI or upload real files."""

import hashlib
import importlib.util
from pathlib import Path
import subprocess
from unittest.mock import Mock

import pytest

spec = importlib.util.spec_from_file_location("release", Path(__file__).resolve().parents[1] / "scripts/release.py")
release = importlib.util.module_from_spec(spec)
spec.loader.exec_module(release)


def test_version_is_read_without_importing_application(tmp_path):
    (tmp_path / "ruaboard").mkdir()
    (tmp_path / "ruaboard/__init__.py").write_text('__version__ = "1.2.3rc1"\nraise RuntimeError("do not import")\n')
    assert release.read_version(tmp_path) == "1.2.3rc1"


def test_existing_release_stops_before_build_or_upload(monkeypatch, tmp_path):
    monkeypatch.setattr(release, "read_version", lambda root: "0.1.0")
    monkeypatch.setattr(release, "pypi_release", lambda version: {"urls": []})
    monkeypatch.setattr("twine.utils.get_repository_from_config", lambda *args: {"repository": "https://upload.pypi.org/legacy/"})
    run = Mock()
    monkeypatch.setattr(release, "run", run)
    with pytest.raises(RuntimeError, match="already on PyPI"):
        release.release(tmp_path, tmp_path / "dist", True)
    run.assert_not_called()


def test_published_hashes_must_match_both_artifacts(monkeypatch, tmp_path):
    artifacts = [tmp_path / "ruaboard.whl", tmp_path / "ruaboard.tar.gz"]
    for artifact in artifacts:
        artifact.write_bytes(artifact.name.encode())
    urls = [{"filename": path.name, "digests": {"sha256": hashlib.sha256(path.read_bytes()).hexdigest()}} for path in artifacts]
    monkeypatch.setattr(release, "pypi_release", lambda version: {"urls": urls})
    release.verify_published("0.1.0", artifacts)
    artifacts[1].write_bytes(b"changed")
    with pytest.raises(RuntimeError, match="hashes differ"):
        release.verify_published("0.1.0", artifacts)


def test_upload_waits_for_both_artifacts(monkeypatch, tmp_path):
    artifact = tmp_path / "ruaboard.whl"
    artifact.write_bytes(b"wheel")
    monkeypatch.setattr(release, "pypi_release", lambda version: {"urls": []})
    monkeypatch.setattr(release.time, "sleep", lambda seconds: None)
    with pytest.raises(RuntimeError, match="not exposed both artifacts"):
        release.verify_published("0.1.0", [artifact])


def test_failed_installation_tests_prevent_upload(monkeypatch, tmp_path):
    (tmp_path / "ruaboard/tests").mkdir(parents=True)
    monkeypatch.setattr(release, "read_version", lambda root: "0.1.1")
    monkeypatch.setattr(release, "pypi_release", lambda version: None)
    monkeypatch.setattr("twine.utils.get_repository_from_config", lambda *args: {"repository": "https://upload.pypi.org/legacy/"})
    monkeypatch.setattr(release.venv, "create", lambda *args, **kwargs: None)
    calls = []

    def run(*args, **kwargs):
        calls.append(args)
        if "build" in args:
            staging = args[4]
            staging.mkdir()
            for filename in ("ruaboard-0.1.1-py3-none-any.whl", "ruaboard-0.1.1.tar.gz"):
                (staging / filename).write_bytes(b"artifact")
        if "pytest" in args and "install" not in args:
            raise subprocess.CalledProcessError(1, ["pytest"])

    monkeypatch.setattr(release, "run", run)
    with pytest.raises(subprocess.CalledProcessError):
        release.release(tmp_path, tmp_path / "dist", True)
    assert not any("upload" in args for args in calls)
    assert not (tmp_path / "dist").exists()
