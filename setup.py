"""Setuptools packaging configuration for RUABoard."""

from pathlib import Path
from setuptools import find_packages, setup

ROOT = Path(__file__).resolve().parent

setup(
    name="ruaboard",
    version="0.1.0",
    description="TensorBoard-based Studio Dashboard & Structured Logger for Robot-Use Agents",
    long_description=(ROOT / "README.md").read_text(encoding="utf-8"),
    long_description_content_type="text/markdown",
    url="https://github.com/Agentic-Intelligence-Lab/ruaboard",
    license="Apache-2.0",
    python_requires=">=3.10",
    packages=find_packages(
        include=["ruaboard", "ruaboard.*", "tensorboard", "tensorboard.*"]
    ),
    include_package_data=False,
    package_data={
        "tensorboard": ["webfiles.zip"],
        "tensorboard.plugins.ruaboard": ["static/*", "static/icons/*"],
        "tensorboard.plugins.projector": [
            "tf_projector_plugin/index.js",
            "tf_projector_plugin/projector_binary.html",
            "tf_projector_plugin/projector_binary.js",
        ],
    },
    install_requires=[
        "absl-py>=0.4",
        "grpcio>=1.48.2",
        "markdown>=2.6.8",
        "numpy>=1.20.0",
        "packaging",
        "pillow>=8.0.0",
        "protobuf>=3.19.6",
        "setuptools>=41.0.0",
        "tensorboard-data-server>=0.7.0,<0.8.0",
        "werkzeug>=1.0.1",
    ],
    entry_points={
        "console_scripts": [
            "ruaboard = ruaboard.cli:main",
        ],
        "tensorboard_plugins": [
            "ruaboard = tensorboard.plugins.ruaboard.plugin:RUABoardPluginLoader",
            "projector = tensorboard.plugins.projector.projector_plugin:ProjectorPlugin",
        ],
    },
)
