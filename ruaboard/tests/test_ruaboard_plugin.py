"""Self-contained end-to-end test for RUABoard Writer API and TensorBoard Studio plugin."""

from __future__ import annotations

import json
from pathlib import Path

import numpy as np
from werkzeug.test import Client

from ruaboard import RUAWriter
from tensorboard import default as tb_default
from tensorboard import program as tb_program
from tensorboard.backend import application


def _make_tb_client(logdir: Path) -> Client:
    tb = tb_program.TensorBoard(plugins=tb_default.get_plugins())
    tb.configure(argv=["ruaboard", "--logdir", str(logdir), "--load_fast=false"])
    data_provider, deprecated_mux = tb._make_data_provider()
    if deprecated_mux is not None:
        deprecated_mux.Reload()
    app = application.TensorBoardWSGIApp(
        tb.flags,
        tb.plugin_loaders,
        data_provider,
        tb.assets_zip_provider,
        deprecated_mux,
    )
    return Client(app)


def test_ruaboard_studio_plugin_and_writer(tmp_path: Path) -> None:
    run_dir = tmp_path / "episode_001"
    rgb = np.zeros((120, 160, 3), dtype=np.uint8)
    rgb[:, :, 1] = 180
    depth = np.linspace(0.4, 1.2, 120 * 160, dtype=np.float32).reshape(120, 160)

    with RUAWriter(
        run_dir,
        model="gpt-5.4-codex",
        task="stack_bowls",
        instruction="Stack the three bowls together.",
    ) as writer:
        writer.add_rua_step(
            1,
            rgb={"left_wrist": rgb, "egocentric": rgb, "right_wrist": rgb},
            depth={"egocentric": depth},
            reasoning="Compute pre-grasp pose and move left arm.",
            action_name="run_code",
            action_args={"code": "print(robot.state())"},
            ok=True,
            output="{'targets_reached': True}",
            think_time_s=3.5,
            exec_time_s=1.2,
        )

    # Before add_episode_result, status should be "running"
    client = _make_tb_client(tmp_path)
    r_runs = client.get("/data/plugin/ruaboard/runs")
    assert r_runs.status_code == 200
    runs = json.loads(r_runs.get_data(as_text=True))["runs"]
    assert len(runs) == 1
    assert runs[0]["status"] == "running"

    # Finalize episode and verify "success" status + Studio tab first
    with RUAWriter(run_dir) as writer:
        writer.add_episode_result(success=True, score=100.0)

    client = _make_tb_client(tmp_path)
    plugins = json.loads(client.get("/data/plugins_listing").get_data(as_text=True))
    assert list(plugins.keys())[0] == "ruaboard"
    assert plugins["ruaboard"]["tab_name"] == "Studio"

    runs = json.loads(client.get("/data/plugin/ruaboard/runs").get_data(as_text=True))["runs"]
    assert runs[0]["status"] == "success"
    ep = json.loads(
        client.get(f"/data/plugin/ruaboard/episode?run={runs[0]['run_id']}").get_data(as_text=True)
    )
    assert ep["result"]["status"] == "success"
    assert len(ep["steps"]) == 1
