"""Self-contained tests for painless `RUAWriter`, built-in parsers, and 2-tab layout."""

from __future__ import annotations

import json
from importlib.metadata import EntryPoint
from pathlib import Path

import numpy as np
from werkzeug.test import Client

from ruaboard import RUAWriter, SummaryWriter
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


def test_duplicate_plugin_registrations_do_not_prevent_startup(monkeypatch, tmp_path: Path) -> None:
    # Reproduce RUABoard and upstream TensorBoard registering the same projector
    # entry point, as well as a dynamic registration of the built-in RUA loader.
    registrations = [
        EntryPoint(
            name="projector",
            value="tensorboard.plugins.projector.projector_plugin:ProjectorPlugin",
            group="tensorboard_plugins",
        ),
        EntryPoint(
            name="projector",
            value="tensorboard.plugins.projector.projector_plugin:ProjectorPlugin",
            group="tensorboard_plugins",
        ),
        EntryPoint(
            name="ruaboard",
            value="tensorboard.plugins.ruaboard.plugin:RUABoardPluginLoader",
            group="tensorboard_plugins",
        ),
    ]
    monkeypatch.setattr(tb_default, "_iter_entry_points", lambda group: registrations)

    client = _make_tb_client(tmp_path)
    plugins = client.get("/data/plugins_listing").get_json()
    assert list(plugins)[0] == "ruaboard"
    assert plugins["ruaboard"]["enabled"] is True
    assert "scalars" in plugins
    assert client.get("/data/plugin/projector/index.js").status_code == 200


def test_painless_api_parsers_and_only_studio_scalars_tabs(tmp_path: Path) -> None:
    run_dir = tmp_path / "painless_episode"
    rgb = np.zeros((96, 128, 3), dtype=np.uint8)
    rgb[:, :, 1] = 200
    depth = np.linspace(0.3, 1.1, 96 * 128, dtype=np.float32).reshape(96, 128)

    # Zero-metadata init (`model` is auto-inferred from the first LLM response!)
    with SummaryWriter(
        run_dir,
        task="Stack the three bowls together.",
        reasoning_effort="high",
    ) as writer:
        # Step 1: OpenAI ChatCompletion dict + nested Gym observation + JSON feedback string
        openai_reply = {
            "id": "chatcmpl-1",
            "model": "gpt-5.4-codex",
            "choices": [
                {
                    "index": 0,
                    "message": {
                        "role": "assistant",
                        "reasoning_content": "Move left arm above the first bowl.",
                        "content": None,
                        "tool_calls": [
                            {
                                "id": "call_1",
                                "type": "function",
                                "function": {
                                    "name": "run_code",
                                    "arguments": json.dumps(
                                        {"code": "res = robot.move(target)\nprint(res)"}
                                    ),
                                },
                            }
                        ],
                    },
                }
            ],
            "usage": {
                "prompt_tokens": 1200,
                "completion_tokens": 80,
                "total_tokens": 1280,
                "completion_tokens_details": {"reasoning_tokens": 30},
            },
        }
        gym_obs = {
            "cameras": {
                "left_wrist": {"rgb": rgb},
                "head": {"rgb": rgb, "depth": depth},
                "right_wrist": {"rgb": rgb},
            },
            "fps": 30.0,
        }
        with writer.time_model():
            pass
        with writer.time_exec():
            pass
        s1 = writer.add_rua_step(
            observation=gym_obs,
            model_response=openai_reply,
            execution='{"ok": true, "output": "{\'targets_reached\': True}"}',
            model_time_s=2.0,
            exec_time_s=0.5,
        )
        assert s1 == 1

        # Step 2: Raw Markdown string (`<think>` + ```python```) + single-image obs + Exception
        raw_markdown_reply = (
            "<think>Try grasping the bowl rim.</think>\n"
            "```python\n"
            "robot.grasp('left')\n"
            "```"
        )
        s2 = writer.add_rua_step(
            observation=rgb,
            model_response=raw_markdown_reply,
            execution=RuntimeError("IK solver failed"),
            model_time_s=1.5,
            exec_time_s=0.2,
        )
        assert s2 == 2

        # Step 3: Anthropic Message dict (`thinking` + `tool_use`) + Gym 5-tuple execution
        anthropic_reply = {
            "model": "gpt-5.4-codex",
            "content": [
                {"type": "thinking", "thinking": "Adjust wrist orientation and retry."},
                {
                    "type": "tool_use",
                    "name": "move",
                    "input": {"targets": [{"arm": "left", "pose": [0, 0, 0.8, 0, 0, 0]}]},
                },
            ],
            "usage": {"input_tokens": 1400, "output_tokens": 60},
        }
        gym_step_tuple = (
            {"feedback": {"ok": True, "stop_reason": "targets_reached"}},
            1.0,
            True,
            False,
            {},
        )
        s3 = writer.add_rua_step(
            observation={"left": rgb, "front": rgb, "right": rgb},
            model_response=anthropic_reply,
            execution=gym_step_tuple,
            model_time_s=1.8,
            exec_time_s=0.9,
        )
        assert s3 == 3

        writer.add_episode_result(success=True, score=100.0)

    client = _make_tb_client(tmp_path)

    # 1. Strictly ONLY `ruaboard` (Studio) and `scalars` tabs are enabled!
    plugins = json.loads(client.get("/data/plugins_listing").get_data(as_text=True))
    enabled_tabs = [k for k, v in plugins.items() if v.get("enabled")]
    assert enabled_tabs == ["ruaboard", "scalars"], f"Unexpected active tabs: {enabled_tabs}"
    assert plugins["ruaboard"]["tab_name"] == "Studio"

    # 2. Verify Studio auto-detected model, code, reasoning, and error tracking
    runs = json.loads(client.get("/data/plugin/ruaboard/runs").get_data(as_text=True))["runs"]
    assert len(runs) == 1
    assert runs[0]["model"] == "gpt-5.4-codex"
    assert runs[0]["reasoning_effort"] == "high"
    assert runs[0]["status"] == "success"

    # Official brand vector SVGs are served offline & CSP-safe via /icon
    icon_resp = client.get("/data/plugin/ruaboard/icon?name=openai")
    assert icon_resp.status_code == 200
    assert "image/svg+xml" in icon_resp.content_type
    assert "<svg" in icon_resp.get_data(as_text=True)

    ep = json.loads(
        client.get(f"/data/plugin/ruaboard/episode?run={runs[0]['run_id']}").get_data(as_text=True)
    )
    assert ep["meta"]["reasoning_effort"] == "high"
    assert len(ep["steps"]) == 3
    assert ep["steps"][0]["llm"]["code"] == "res = robot.move(target)\nprint(res)"
    assert ep["steps"][1]["llm"]["action_name"] == "run_code"
    assert ep["steps"][1]["llm"]["reasoning"] == "Try grasping the bowl rim."
    assert ep["steps"][1]["execution"]["ok"] is False
    assert "RuntimeError" in ep["steps"][1]["execution"]["error"]
    assert ep["steps"][2]["llm"]["action_name"] == "move"

    # 3. Verify SCALARS tags belong strictly to `System/*`, `Model/*`, and `Execution/*`
    scalar_tags_resp = json.loads(
        client.get("/data/plugin/scalars/tags").get_data(as_text=True)
    )
    run_tags = set(scalar_tags_resp[runs[0]["run_id"]].keys())
    categories = {t.split("/", 1)[0] for t in run_tags}
    assert categories == {"System", "Model", "Execution"}, f"Unexpected categories: {categories}"
    assert "System/observation_fps" in run_tags
    assert "System/exec_latency_s" in run_tags
    assert "System/tokens_per_sec" in run_tags
    assert "Model/response_length_chars" in run_tags
    assert "Model/code_lines" in run_tags
    assert "Execution/health_rate" in run_tags


def test_realtime_live_streaming_running_to_success(tmp_path: Path) -> None:
    """Verify open RUAWriter flushes steps live (`running` -> step 1 -> step 2 -> `success`)."""
    run_dir = tmp_path / "live_run"
    rgb = np.zeros((64, 80, 3), dtype=np.uint8)
    writer = SummaryWriter(run_dir, task="Stack the three bowls together.", model="gpt-5.4-codex")
    try:
        # Step 0: initialized, 0 steps completed -> status == 'running'
        c0 = _make_tb_client(tmp_path)
        runs0 = json.loads(c0.get("/data/plugin/ruaboard/runs").get_data(as_text=True))["runs"]
        assert len(runs0) == 1
        assert runs0[0]["status"] == "running"
        assert runs0[0]["decisions"] == 0

        # Live Step 1 arrives while writer is still open
        writer.add_rua_step(
            observation=rgb,
            model_response="```python\nprint(robot.state())\n```",
            execution="ok",
            model_time_s=1.2,
            exec_time_s=0.3,
        )
        c1 = _make_tb_client(tmp_path)
        ep1 = json.loads(c1.get("/data/plugin/ruaboard/episode?run=live_run").get_data(as_text=True))
        assert ep1["result"]["status"] == "running"
        assert len(ep1["steps"]) == 1

        # Live Step 2 arrives + episode completes
        writer.add_rua_step(
            observation=rgb,
            model_response="```python\nrobot.move([])\n```",
            execution="targets_reached",
            model_time_s=1.5,
            exec_time_s=0.8,
        )
        writer.add_episode_result(success=True)
        c2 = _make_tb_client(tmp_path)
        ep2 = json.loads(c2.get("/data/plugin/ruaboard/episode?run=live_run").get_data(as_text=True))
        assert ep2["result"]["status"] == "success"
        assert len(ep2["steps"]) == 2
    finally:
        writer.close()


def test_execution_formats_and_time_exec_auto_capture(tmp_path: Path) -> None:
    """Verify arbitrary custom dicts, LLM/MCP tool messages, tuples, and time_exec capture."""
    from ruaboard.parsers import parse_execution

    # 1. Arbitrary custom robot controller dict (no `output`/`result` key) is preserved as JSON
    p_custom = parse_execution({"grasped": True, "pos_err": 0.0018, "gripper": 0.32})
    assert p_custom.ok is True
    assert '"pos_err": 0.0018' in (p_custom.output or "")

    # 2. OpenAI `role="tool"` message
    p_oai_tool = parse_execution(
        {"role": "tool", "tool_call_id": "call_1", "name": "move", "content": '{"ok": true, "output": "done"}'}
    )
    assert p_oai_tool.ok is True
    assert p_oai_tool.tool_name == "move"
    assert p_oai_tool.output == "done"

    # 3. Anthropic `tool_result` with `is_error=True`
    p_anth_err = parse_execution(
        {"type": "tool_result", "tool_use_id": "tu_1", "is_error": True, "content": "Joint limit exceeded"}
    )
    assert p_anth_err.ok is False
    assert p_anth_err.error == "Joint limit exceeded"

    # 4. MCP `CallToolResult` & `(ok, msg)` 2-tuple & plain traceback string
    p_mcp = parse_execution(
        {"content": [{"type": "text", "text": "gripper closed"}], "isError": False}
    )
    assert p_mcp.ok is True
    assert p_mcp.output == "gripper closed"

    p_tuple = parse_execution((False, "Collision detected on left wrist"))
    assert p_tuple.ok is False
    assert p_tuple.error == "Collision detected on left wrist"

    p_tb_str = parse_execution("Traceback (most recent call last):\nValueError: bad pose")
    assert p_tb_str.ok is False
    assert "ValueError: bad pose" in (p_tb_str.error or "")

    # 5. `time_exec(capture_output=True, suppress_errors=True)` zero-variable CaP capture
    run_dir = tmp_path / "cap_capture_run"
    rgb = np.zeros((64, 80, 3), dtype=np.uint8)
    with SummaryWriter(run_dir, task="CaP stdout/error capture test") as writer:
        with writer.time_exec(capture_output=True):
            print("gripper=0.31, target_reached=True")
        writer.add_rua_step(
            observation=rgb,
            model_response="```python\nprint('gripper=0.31, target_reached=True')\n```",
        )

        with writer.time_exec(capture_output=True, suppress_errors=True) as exec_result:
            print("attempting risky move")
            raise RuntimeError("Singularity encountered")
        writer.add_rua_step(
            observation=rgb,
            model_response="```python\nrobot.move(bad_target)\n```",
            execution=exec_result,
        )
        writer.add_episode_result(success=False)

    client = _make_tb_client(tmp_path)
    ep = json.loads(
        client.get("/data/plugin/ruaboard/episode?run=cap_capture_run").get_data(as_text=True)
    )
    assert len(ep["steps"]) == 2
    assert ep["steps"][0]["execution"]["ok"] is True
    assert "gripper=0.31" in ep["steps"][0]["execution"]["output"]
    assert ep["steps"][1]["execution"]["ok"] is False
    assert "attempting risky move" in (ep["steps"][1]["execution"]["output"] or "")
    assert "RuntimeError: Singularity encountered" in ep["steps"][1]["execution"]["error"]


