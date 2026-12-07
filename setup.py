"""Editable/installable setup for RUABoard (built on TensorBoard)."""

from setuptools import find_packages, setup

setup(
    name="ruaboard",
    version="0.1.0",
    description="TensorBoard-based Studio Dashboard & Structured Logger for Robot-Use Agents",
    packages=find_packages(include=["ruaboard", "ruaboard.*", "tensorboard", "tensorboard.*"]),
    include_package_data=True,
    package_data={
        "tensorboard": ["webfiles.zip"],
        "tensorboard.plugins.ruaboard": ["static/*"],
        "tensorboard.plugins.projector.tf_projector_plugin": ["projector_binary.*"],
    },
    entry_points={
        "console_scripts": [
            "ruaboard = ruaboard.cli:main",
        ],
        "tensorboard_plugins": [
            "ruaboard = tensorboard.plugins.ruaboard.plugin:RUABoardPluginLoader",
        ],
    },
)
