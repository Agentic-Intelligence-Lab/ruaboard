# RUABoard

**RUABoard** is a visual inspection dashboard and structured logger for **Robot-Use Agents (RUA)**—such as [CleanRUA](https://github.com/Agentic-Intelligence-Lab/CleanRUA)—built directly on top of [TensorBoard](https://github.com/tensorflow/tensorboard).

It introduces a dedicated **Studio** landing tab for multimodal agent debugging across both real-world robots and simulations, while keeping all native TensorBoard dashboards (**Time Series**, **Scalars**, **Custom Scalars**, **Images**, **Text**, and **HParams**) intact and automatically populated.

## Studio Highlights

- **Episode & Status**: Compact run selector paired with a three-part status bar (`Running / Success / Failure` | `Global Steps` | execution health `OK · Err`).
- **Task Description & Visual Observations**: Unified task prompt alongside synchronized multi-view RGB feeds (`Left Wrist`, `Egocentric`, `Right Wrist`, supporting per-step keyframes and horizontally tiled MP4 streams) plus an optional **Geometry** depth view.
- **Multi-Track Latency (`Tracks`)**: Dual horizontal tracks separating **Model** inference latency from **Code** / robot execution time, with interactive scrubbing, playback (`Space`, `←` / `→`), and a `|`-divided latency summary bar.
- **Model Reasoning & Code Stream**: Provider-badged uniform cards (OpenAI, Qwen, Gemini, Claude, DeepSeek, ByteDance, Zhipu GLM, Meta Llama) with fixed-height previews and expandable **Reasoning** callouts, syntax-highlighted **Python / JSON** editors, and terminal **Execution** consoles.

## Quick Start

```bash
# Editable install (uses existing Python / TensorBoard dependencies in your environment)
pip install -e . --no-build-isolation --no-deps

# Start RUABoard on http://localhost:6006
ruaboard --logdir /path/to/runs --port 6006
```

> [!TIP]
> **Zero-config CleanRUA support**: `--logdir` accepts both `RUAWriter` (`tfevents`) directories and raw CleanRUA run folders containing `trajectory.jsonl`, `images/`, and `videos/`. To batch-convert existing `trajectory.jsonl` runs into `tfevents` (unlocking native TensorBoard `Scalars` and `HParams` tabs), run:
> ```bash
> ruaboard import --src /path/to/cleanrua_runs --dst /path/to/ruaboard_logs
> ```

## Python Logging API

`RUAWriter` (also exported as `SummaryWriter`) is drop-in compatible with `SummaryWriter.add_scalar / add_image / add_text` and provides structured `.add_xxx()` methods keyed by `Global Step`:

```python
from ruaboard import RUAWriter

with RUAWriter(
    log_dir="runs/exp_01/episode_001",
    model="gpt-5.4-codex",
    task="stack_bowls",
    instruction="Stack the three bowls together.",
) as writer:
    # Log a complete Global Step (or call add_cameras / add_llm_turn / add_execution separately)
    writer.add_rua_step(
        step=1,
        rgb={
            "left_wrist": left_rgb,      # HWC uint8 ndarray, PIL.Image, or file path
            "egocentric": head_rgb,
            "right_wrist": right_rgb,
        },
        depth={"egocentric": head_depth},  # Optional float32 metric depth (m) or image
        reasoning="Project bowl rims to 3D workspace coordinates and move left arm to pre-grasp.",
        action_name="run_code",
        action_args={"code": "print(robot.move([{'arm': 'left', 'pose': [-0.28, -0.08, 0.86, 0, 0.65, 1.57], 'gripper': 1}]))"},
        ok=True,
        output="{'targets_reached': True}",
        think_time_s=4.20,
        exec_time_s=1.35,
    )

    # Optional full-episode camera video
    writer.add_camera_video(
        "tiled",
        "videos/episode.mp4",
        fps=25.0,
        tiled_cameras=["head", "left_wrist", "right_wrist"],
    )

    # Finalize episode status (Running -> Success / Failure) & write HParams
    writer.add_episode_result(success=True, score=100.0)
```

## Acknowledgements & License

RUABoard is built on [TensorBoard](https://github.com/tensorflow/tensorboard) without removing upstream TensorBoard code, and is distributed under the [Apache License 2.0](LICENSE).
