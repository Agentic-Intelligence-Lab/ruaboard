"""Importer that converts existing CleanRUA runs into RUABoard event directories.

Uses `RUAWriter.add_xxx()` for every step so imported runs populate both the
RUABoard main studio page and TensorBoard's native Scalars, Custom Scalars,
Images, Text, and HParams dashboards.
"""

from __future__ import annotations

from pathlib import Path
from typing import Any

from tensorboard.plugins.ruaboard import cleanrua_parser
from ruaboard.writer import RUAWriter


def import_cleanrua_run(
    src_run_dir: str | Path,
    dst_run_dir: str | Path,
    *,
    display_name: str | None = None,
    copy_media: bool = False,
    tb_image_stride: int = 3,
) -> dict[str, Any]:
    """Convert one CleanRUA run folder (`trajectory.jsonl`) into a RUABoard logdir."""
    parsed = cleanrua_parser.parse_cleanrua_run(src_run_dir)
    if parsed is None:
        raise ValueError(f"No valid CleanRUA `trajectory.jsonl` in {src_run_dir}")

    meta = parsed["meta"]
    res = parsed["result"]
    steps = parsed["steps"]
    videos = parsed["videos"]

    with RUAWriter(
        dst_run_dir,
        display_name=display_name,
        write_tb_images=True,
        tb_image_stride=tb_image_stride,
        link_existing_media=not copy_media,
    ) as writer:
        writer.add_episode_meta(
            display_name=display_name or Path(dst_run_dir).name,
            task=meta.get("task"),
            instruction=meta.get("instruction"),
            task_prompt=meta.get("task_prompt"),
            requirements=meta.get("requirements"),
            initial_poses=meta.get("initial_poses"),
            model=meta.get("model"),
            algorithm=meta.get("algorithm"),
            paradigm=meta.get("paradigm"),
            commit=meta.get("commit"),
            cameras=meta.get("cameras"),
            has_depth=meta.get("has_depth"),
            depth_source=meta.get("depth_source"),
            step_limit=meta.get("step_limit"),
            hyperparameters=meta.get("hyperparameters"),
        )

        for vid in videos:
            writer.add_camera_video(
                vid.get("camera", "tiled"),
                vid["path"],
                fps=float(vid.get("fps", 25.0)),
                tiled_cameras=vid.get("tiled_cameras"),
            )

        for s in steps:
            idx = int(s["step"])
            wt = float(s.get("wall_time") or 0.0) or None
            cams = s.get("cameras") or {}
            rgb_paths = {
                slot: entry["path"]
                for slot, entry in (cams.get("rgb") or {}).items()
                if "path" in entry
            }
            depth_paths = {
                slot: entry["path"]
                for slot, entry in (cams.get("depth") or {}).items()
                if "path" in entry
            }

            writer.add_cameras(
                idx,
                rgb=rgb_paths,
                depth=depth_paths,
                point_queries=s.get("point_queries"),
                depth_errors=cams.get("depth_errors"),
                walltime=wt,
            )

            llm = s.get("llm") or {}
            writer.add_llm_turn(
                idx,
                model=llm.get("model"),
                reasoning=llm.get("reasoning"),
                intent_summary=llm.get("intent_summary"),
                content=llm.get("content"),
                action_name=llm.get("action_name"),
                action_args=llm.get("action_args"),
                code=llm.get("code"),
                usage=llm.get("usage"),
                point_queries=s.get("point_queries"),
                bridge=llm.get("bridge"),
                walltime=wt,
            )

            ex = s.get("execution") or {}
            fr = s.get("frames") or {}
            writer.add_execution(
                idx,
                tool_name=ex.get("tool_name"),
                ok=bool(ex.get("ok", True)),
                output=ex.get("output"),
                error=ex.get("error"),
                errors=ex.get("errors"),
                stop_reason=ex.get("stop_reason"),
                targets_reached=ex.get("targets_reached"),
                steps=int(ex.get("steps") or 0),
                start_native_step=fr.get("start_native_step"),
                native_steps=ex.get("native_steps"),
                arms=s.get("arms"),
                keypose_log=ex.get("keypose_log"),
                grippers=ex.get("grippers"),
                reward=float(ex.get("reward") or 0.0),
                terminated=bool(ex.get("terminated", False)),
                truncated=bool(ex.get("truncated", False)),
                walltime=wt,
            )

            tm = s.get("timing") or {}
            writer.add_step_timing(
                idx,
                think_time_s=float(tm.get("think_time_s") or 0.0),
                exec_time_s=float(tm.get("exec_time_s") or 0.0),
                walltime=wt,
            )

        writer.add_episode_result(
            success=bool(res.get("success", False)),
            score=float(res.get("score") or 0.0),
            stop_reason=str(res.get("stop_reason") or "completed"),
            decisions=int(res.get("decisions") or len(steps)),
            native_steps=int(res.get("native_steps") or 0),
            step_limit=int(res.get("step_limit") or 0),
            model_s=float(res.get("model_s") or 0.0),
            env_s=float(res.get("env_s") or 0.0),
            elapsed_s=float(res.get("elapsed_s") or 0.0),
            total_tokens=int(res.get("total_tokens") or 0),
            reasoning_tokens=int(res.get("reasoning_tokens") or 0),
            tool_calls=res.get("tool_calls"),
            tool_errors=res.get("tool_errors"),
            depth_queries=int(res.get("depth_queries") or 0),
            total_reward=float(res.get("total_reward") or 0.0),
        )

    return {
        "src": str(src_run_dir),
        "dst": str(dst_run_dir),
        "task": meta.get("task"),
        "algorithm": meta.get("algorithm"),
        "success": res.get("success"),
        "decisions": len(steps),
    }


def import_cleanrua_directory(
    src_root: str | Path,
    dst_root: str | Path,
    *,
    only_success: bool = False,
    task_filter: str | None = None,
    limit: int = 20,
    copy_media: bool = False,
) -> list[dict[str, Any]]:
    """Scan `src_root` for CleanRUA runs and convert matching episodes into `dst_root`."""
    src_path = Path(src_root).resolve()
    dst_path = Path(dst_root).resolve()
    dst_path.mkdir(parents=True, exist_ok=True)

    imported: list[dict[str, Any]] = []
    for traj in sorted(src_path.rglob("trajectory.jsonl")):
        if len(imported) >= limit:
            break
        run_dir = traj.parent
        parsed = cleanrua_parser.parse_cleanrua_run(run_dir)
        if parsed is None:
            continue
        if only_success and not parsed["result"].get("success"):
            continue
        if task_filter and task_filter not in str(parsed["meta"].get("task", "")):
            continue
        out_name = run_dir.name
        if (dst_path / out_name).exists():
            out_name = f"{run_dir.parent.parent.name}__{run_dir.name}"
        summary = import_cleanrua_run(
            run_dir, dst_path / out_name, copy_media=copy_media
        )
        imported.append(summary)
    return imported
