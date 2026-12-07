"""RUAWriter: SummaryWriter-compatible structured logger for RUABoard.

Provides familiar `.add_scalar()` / `.add_text()` / `.add_image()` methods alongside
purpose-built `.add_xxx()` APIs for Robot-Use Agents:

- `writer.add_episode_meta(...)`
- `writer.add_cameras(step, rgb={...}, depth={...}, point_queries=[...])`
- `writer.add_camera_video(camera, video_path_or_array, ...)`
- `writer.add_llm_turn(step, model=..., reasoning=..., action_name=..., ...)`
- `writer.add_execution(step, tool_name=..., ok=..., output=..., arms=..., ...)`
- `writer.add_step_timing(step, think_time_s=..., exec_time_s=...)`
- `writer.add_rua_step(step, ...)`
- `writer.add_episode_result(success=..., score=..., ...)`
"""

from __future__ import annotations

import io
import json
import os
import shutil
import subprocess
import time
from pathlib import Path
from typing import Any

import numpy as np
from PIL import Image

from tensorboard.compat.proto import event_pb2
from tensorboard.plugins.ruaboard import cleanrua_parser
from tensorboard.plugins.ruaboard import metadata as rua_metadata
from tensorboard.plugins.ruaboard import summary as rua_summary
from tensorboard.summary.writer.event_file_writer import EventFileWriter


def _colorize_metric_depth(depth_m: np.ndarray) -> np.ndarray:
    """Convert a 2D float metric depth array (meters) into an RGB uint8 visualization."""
    arr = np.asarray(depth_m, dtype=np.float32)
    if arr.ndim == 3 and arr.shape[-1] == 1:
        arr = arr[..., 0]
    valid = np.isfinite(arr) & (arr > 0)
    h, w = arr.shape[:2]
    rgb = np.zeros((h, w, 3), dtype=np.uint8)
    if not valid.any():
        return rgb

    vmin = float(np.percentile(arr[valid], 2))
    vmax = float(np.percentile(arr[valid], 98))
    if vmax <= vmin + 1e-6:
        vmax = vmin + 1.0
    # Invert so closer surfaces glow warmer/brighter
    norm = np.clip(1.0 - (arr - vmin) / (vmax - vmin), 0.0, 1.0)
    # Smooth perceptual ramp (deep navy -> cyan -> emerald -> amber -> coral)
    r = np.clip(1.5 - np.abs(4.0 * norm - 3.0), 0.0, 1.0)
    g = np.clip(1.5 - np.abs(4.0 * norm - 2.0), 0.0, 1.0)
    b = np.clip(1.5 - np.abs(4.0 * norm - 1.0), 0.0, 1.0)
    rgb[..., 0] = (r * 255).astype(np.uint8)
    rgb[..., 1] = (g * 255).astype(np.uint8)
    rgb[..., 2] = (b * 255).astype(np.uint8)
    rgb[~valid] = (18, 22, 30)
    return rgb


class RUAWriter:
    """TensorBoard writer extended with `.add_xxx()` methods for Robot-Use Agents."""

    def __init__(
        self,
        log_dir: str | Path | None = None,
        *,
        display_name: str | None = None,
        model: str | None = None,
        algorithm: str | None = None,
        task: str | None = None,
        instruction: str | None = None,
        cameras: list[str] | tuple[str, ...] | None = None,
        has_depth: bool = False,
        step_limit: int = 0,
        write_tb_images: bool = True,
        tb_image_stride: int = 1,
        write_custom_scalars: bool = True,
        link_existing_media: bool = True,
        flush_secs: int = 10,
        filename_suffix: str = "",
    ):
        if log_dir is None:
            ts = time.strftime("%Y%m%d-%H%M%S")
            log_dir = Path("runs") / f"rua_{ts}"
        self.log_dir = Path(log_dir).resolve()
        self.log_dir.mkdir(parents=True, exist_ok=True)
        self.assets_dir = self.log_dir / "ruaboard_assets"

        self._writer = EventFileWriter(
            str(self.log_dir),
            max_queue_size=100,
            flush_secs=flush_secs,
            filename_suffix=filename_suffix,
        )
        self._write_tb_images = write_tb_images
        self._tb_image_stride = max(1, int(tb_image_stride))
        self._link_existing_media = link_existing_media
        self._start_walltime = time.time()

        self._cum_think_s = 0.0
        self._cum_exec_s = 0.0
        self._last_native_steps = 0
        self._max_step = 0
        self._step_timings: dict[int, dict[str, float]] = {}

        self._meta: dict[str, Any] = {
            "display_name": display_name,
            "model": model or "unknown",
            "algorithm": algorithm or "rua",
            "paradigm": cleanrua_parser.infer_paradigm(algorithm or ""),
            "task": task or "unknown",
            "instruction": instruction or "",
            "cameras": list(cameras or ["left_wrist", "egocentric", "right_wrist"]),
            "has_depth": bool(has_depth),
            "has_depth_images": False,
            "step_limit": int(step_limit or 0),
        }

        if write_custom_scalars:
            self._add_summary(
                rua_summary.make_default_custom_scalars_layout(),
                step=0,
                walltime=self._start_walltime,
            )

        if any([model, algorithm, task, instruction]):
            self.add_episode_meta(
                display_name=display_name,
                model=model,
                algorithm=algorithm,
                task=task,
                instruction=instruction,
                cameras=cameras,
                has_depth=has_depth,
                step_limit=step_limit,
            )

    def _add_summary(
        self, summary_pb, step: int = 0, walltime: float | None = None
    ) -> None:
        wt = float(walltime) if walltime is not None else time.time()
        self._max_step = max(self._max_step, int(step))
        ev = event_pb2.Event(wall_time=wt, step=int(step), summary=summary_pb)
        self._writer.add_event(ev)

    # ------------------------------------------------------------------
    # Standard TensorBoard SummaryWriter API
    # ------------------------------------------------------------------

    def add_scalar(
        self,
        tag: str,
        scalar_value: float | int | bool,
        global_step: int | None = None,
        walltime: float | None = None,
    ) -> None:
        """Write a scalar value just like `torch.utils.tensorboard.SummaryWriter.add_scalar`."""
        if hasattr(scalar_value, "item"):
            scalar_value = scalar_value.item()
        self._add_summary(
            rua_summary.make_scalar_summary(tag, float(scalar_value)),
            step=int(global_step or 0),
            walltime=walltime,
        )

    def add_scalars(
        self,
        main_tag: str,
        tag_scalar_dict: dict[str, float | int],
        global_step: int | None = None,
        walltime: float | None = None,
    ) -> None:
        for sub_tag, val in tag_scalar_dict.items():
            self.add_scalar(
                f"{main_tag}/{sub_tag}", val, global_step=global_step, walltime=walltime
            )

    def add_text(
        self,
        tag: str,
        text_string: str,
        global_step: int | None = None,
        walltime: float | None = None,
    ) -> None:
        """Write a Markdown text summary to TensorBoard's native Text plugin."""
        self._add_summary(
            rua_summary.make_text_summary(tag, str(text_string)),
            step=int(global_step or 0),
            walltime=walltime,
        )

    def add_image(
        self,
        tag: str,
        img_tensor: np.ndarray | Image.Image | str | Path,
        global_step: int | None = None,
        walltime: float | None = None,
        dataformats: str = "HWC",
    ) -> None:
        """Write an image summary to TensorBoard's native Images plugin."""
        pil_img = self._to_pil_image(img_tensor, is_depth=False, dataformats=dataformats)
        buf = io.BytesIO()
        pil_img.save(buf, format="PNG")
        self._add_summary(
            rua_summary.make_image_summary(
                tag, buf.getvalue(), pil_img.width, pil_img.height
            ),
            step=int(global_step or 0),
            walltime=walltime,
        )

    # ------------------------------------------------------------------
    # Structured RUABoard `.add_xxx()` APIs
    # ------------------------------------------------------------------

    def add_episode_meta(
        self,
        *,
        task: str | None = None,
        instruction: str | None = None,
        task_prompt: str | None = None,
        requirements: list[str] | None = None,
        initial_poses: dict[str, Any] | None = None,
        model: str | None = None,
        algorithm: str | None = None,
        paradigm: str | None = None,
        embodiment: str | None = None,
        commit: str | None = None,
        cameras: list[str] | tuple[str, ...] | None = None,
        has_depth: bool | None = None,
        depth_source: str | None = None,
        step_limit: int | None = None,
        display_name: str | None = None,
        hyperparameters: dict[str, Any] | None = None,
        extra: dict[str, Any] | None = None,
        walltime: float | None = None,
    ) -> None:
        """Record episode-level metadata for the RUABoard main header & HParams."""
        updates: dict[str, Any] = {}
        if display_name is not None:
            updates["display_name"] = display_name
        if task is not None:
            updates["task"] = task
        if instruction is not None:
            updates["instruction"] = instruction
        if task_prompt is not None:
            updates["task_prompt"] = task_prompt
        if requirements is not None:
            updates["requirements"] = list(requirements)
        if initial_poses is not None:
            updates["initial_poses"] = initial_poses
        if model is not None:
            updates["model"] = model
        if algorithm is not None:
            updates["algorithm"] = algorithm
            if paradigm is None:
                updates["paradigm"] = cleanrua_parser.infer_paradigm(algorithm)
        if paradigm is not None:
            updates["paradigm"] = paradigm
        if embodiment is not None:
            updates["embodiment"] = embodiment
        if commit is not None:
            updates["commit"] = commit
        if cameras is not None:
            updates["cameras"] = list(cameras)
            updates["camera_slots"] = [
                cleanrua_parser.canonical_camera_slot(c) for c in cameras
            ]
        if has_depth is not None:
            updates["has_depth"] = bool(has_depth)
        if depth_source is not None:
            updates["depth_source"] = depth_source
        if step_limit is not None:
            updates["step_limit"] = int(step_limit)
        if hyperparameters is not None:
            updates["hyperparameters"] = {
                k: (str(v) if isinstance(v, Path) else v)
                for k, v in hyperparameters.items()
            }
        if extra:
            updates.update(extra)

        self._meta.update(updates)
        self._add_summary(
            rua_summary.make_rua_summary(
                rua_metadata.TAG_EPISODE_META, self._meta
            ),
            step=0,
            walltime=walltime,
        )

        if hyperparameters:
            md_table = "| Parameter | Value |\n|---|---|\n" + "\n".join(
                f"| `{k}` | `{v}` |" for k, v in hyperparameters.items()
            )
            self.add_text("hyperparameters", md_table, global_step=0, walltime=walltime)

        if task_prompt or instruction:
            self.add_text(
                "rua/task_instruction",
                f"### Task: `{self._meta.get('task')}`\n\n{task_prompt or instruction}",
                global_step=0,
                walltime=walltime,
            )

    def _to_pil_image(
        self,
        source: np.ndarray | Image.Image | str | Path,
        *,
        is_depth: bool = False,
        dataformats: str = "HWC",
    ) -> Image.Image:
        if isinstance(source, Image.Image):
            return source.convert("RGB")
        if isinstance(source, (str, Path)):
            return Image.open(source).convert("RGB")
        if hasattr(source, "detach"):
            source = source.detach().cpu().numpy()
        arr = np.asarray(source)
        if is_depth and (arr.ndim == 2 or (arr.ndim == 3 and arr.shape[-1] == 1)):
            arr = _colorize_metric_depth(arr)
        else:
            if arr.ndim == 3 and dataformats.upper() == "CHW":
                arr = np.transpose(arr, (1, 2, 0))
            if arr.dtype != np.uint8:
                if np.issubdtype(arr.dtype, np.floating) and arr.max() <= 1.0:
                    arr = (np.clip(arr, 0.0, 1.0) * 255).astype(np.uint8)
                else:
                    arr = np.clip(arr, 0, 255).astype(np.uint8)
        return Image.fromarray(arr).convert("RGB")

    def _persist_image_asset(
        self,
        step: int,
        slot: str,
        source: np.ndarray | Image.Image | str | Path,
        *,
        is_depth: bool,
    ) -> tuple[str, Image.Image | None]:
        """Store or link an image asset and return `(path_str, optional_pil)`."""
        if isinstance(source, (str, Path)):
            src_path = Path(source).resolve()
            if src_path.is_file() and self._link_existing_media:
                try:
                    rel = src_path.relative_to(self.log_dir).as_posix()
                    return rel, None
                except ValueError:
                    return str(src_path), None

        pil_img = self._to_pil_image(source, is_depth=is_depth)
        img_dir = self.assets_dir / "images"
        img_dir.mkdir(parents=True, exist_ok=True)
        suffix = "_depth" if is_depth else ""
        out_path = img_dir / f"{step:03d}_{slot}{suffix}.png"
        pil_img.save(out_path, format="PNG")
        return out_path.relative_to(self.log_dir).as_posix(), pil_img

    def add_cameras(
        self,
        step: int,
        rgb: dict[str, np.ndarray | Image.Image | str | Path] | None = None,
        depth: dict[str, np.ndarray | Image.Image | str | Path] | None = None,
        *,
        point_queries: list[dict[str, Any]] | None = None,
        depth_errors: dict[str, Any] | None = None,
        write_tb_images: bool | None = None,
        walltime: float | None = None,
    ) -> None:
        """Log multi-view camera frames (`left_wrist`, `egocentric`, `right_wrist`) and optional `depth`."""
        emit_tb_img = (
            self._write_tb_images if write_tb_images is None else write_tb_images
        ) and (step == 1 or step % self._tb_image_stride == 0)

        rgb_payload: dict[str, Any] = {}
        for cam_name, img_src in (rgb or {}).items():
            if img_src is None:
                continue
            slot = cleanrua_parser.canonical_camera_slot(cam_name)
            path_ref, pil_cached = self._persist_image_asset(
                step, slot, img_src, is_depth=False
            )
            rgb_payload[slot] = {
                "camera": cam_name,
                "slot": slot,
                "path": path_ref,
            }
            if emit_tb_img:
                pil_img = pil_cached or Image.open(
                    self.log_dir / path_ref if not Path(path_ref).is_absolute() else path_ref
                ).convert("RGB")
                # Lightweight preview for native TensorBoard Images tab
                thumb = pil_img.copy()
                thumb.thumbnail((480, 360))
                buf = io.BytesIO()
                thumb.save(buf, format="PNG")
                self._add_summary(
                    rua_summary.make_image_summary(
                        f"cameras/{slot}", buf.getvalue(), thumb.width, thumb.height
                    ),
                    step=step,
                    walltime=walltime,
                )

        depth_payload: dict[str, Any] = {}
        for cam_name, depth_src in (depth or {}).items():
            if depth_src is None:
                continue
            slot = cleanrua_parser.canonical_camera_slot(cam_name)
            path_ref, pil_cached = self._persist_image_asset(
                step, slot, depth_src, is_depth=True
            )
            depth_payload[slot] = {
                "camera": cam_name,
                "slot": slot,
                "path": path_ref,
            }
            if emit_tb_img and slot == "egocentric":
                pil_img = pil_cached or Image.open(
                    self.log_dir / path_ref if not Path(path_ref).is_absolute() else path_ref
                ).convert("RGB")
                thumb = pil_img.copy()
                thumb.thumbnail((480, 360))
                buf = io.BytesIO()
                thumb.save(buf, format="PNG")
                self._add_summary(
                    rua_summary.make_image_summary(
                        "cameras/geometry_depth",
                        buf.getvalue(),
                        thumb.width,
                        thumb.height,
                    ),
                    step=step,
                    walltime=walltime,
                )

        if depth_payload:
            self._meta["has_depth"] = True
            self._meta["has_depth_images"] = True

        payload: dict[str, Any] = {"rgb": rgb_payload, "depth": depth_payload}
        if point_queries:
            payload["point_queries"] = point_queries
        if depth_errors:
            payload["depth_errors"] = depth_errors

        self._add_summary(
            rua_summary.make_rua_summary(rua_metadata.TAG_CAMERAS, payload),
            step=step,
            walltime=walltime,
        )

    def add_camera_video(
        self,
        camera: str,
        video: str | Path | np.ndarray,
        *,
        fps: float = 25.0,
        tiled_cameras: list[str] | tuple[str, ...] | None = None,
        step: int = 0,
        walltime: float | None = None,
    ) -> None:
        """Attach a camera MP4 stream (single-camera or horizontally tiled episode video)."""
        slot = (
            "tiled"
            if camera == "tiled" or tiled_cameras
            else cleanrua_parser.canonical_camera_slot(camera)
        )

        if isinstance(video, (str, Path)):
            src_path = Path(video).resolve()
            if not src_path.is_file():
                raise FileNotFoundError(f"Video file not found: {src_path}")
            if self._link_existing_media:
                try:
                    path_ref = src_path.relative_to(self.log_dir).as_posix()
                except ValueError:
                    path_ref = str(src_path)
            else:
                vid_dir = self.assets_dir / "videos"
                vid_dir.mkdir(parents=True, exist_ok=True)
                dst_path = vid_dir / f"{slot}_{src_path.name}"
                shutil.copy2(src_path, dst_path)
                path_ref = dst_path.relative_to(self.log_dir).as_posix()
        else:
            # Encode (T, H, W, 3) uint8 numpy array to H.264 MP4 via ffmpeg
            frames = np.asarray(video, dtype=np.uint8)
            if frames.ndim != 4 or frames.shape[-1] != 3:
                raise ValueError(
                    f"Expected video array of shape (T, H, W, 3), got {frames.shape}"
                )
            vid_dir = self.assets_dir / "videos"
            vid_dir.mkdir(parents=True, exist_ok=True)
            dst_path = vid_dir / f"{slot}_step{step:03d}.mp4"
            _, h, w, _ = frames.shape
            cmd = [
                shutil.which("ffmpeg") or "ffmpeg",
                "-y",
                "-f",
                "rawvideo",
                "-vcodec",
                "rawvideo",
                "-s",
                f"{w}x{h}",
                "-pix_fmt",
                "rgb24",
                "-r",
                str(fps),
                "-i",
                "-",
                "-an",
                "-vcodec",
                "libx264",
                "-pix_fmt",
                "yuv420p",
                "-movflags",
                "+faststart",
                str(dst_path),
            ]
            proc = subprocess.run(
                cmd, input=frames.tobytes(), capture_output=True, check=False
            )
            if proc.returncode != 0:
                raise RuntimeError(
                    f"ffmpeg video encoding failed: {proc.stderr.decode(errors='replace')[:300]}"
                )
            path_ref = dst_path.relative_to(self.log_dir).as_posix()

        payload: dict[str, Any] = {
            "camera": camera,
            "slot": slot,
            "path": path_ref,
            "fps": float(fps),
        }
        if tiled_cameras:
            payload["tiled_cameras"] = list(tiled_cameras)
            payload["tiled_slots"] = [
                cleanrua_parser.canonical_camera_slot(c) for c in tiled_cameras
            ]

        self._add_summary(
            rua_summary.make_rua_summary(rua_metadata.TAG_CAMERA_VIDEO, payload),
            step=step,
            walltime=walltime,
        )

    def add_llm_turn(
        self,
        step: int,
        *,
        model: str | None = None,
        reasoning: str | None = None,
        content: str | None = None,
        action_name: str | None = None,
        action_args: dict[str, Any] | str | None = None,
        code: str | None = None,
        intent_summary: str | None = None,
        usage: dict[str, Any] | None = None,
        think_time_s: float | None = None,
        point_queries: list[dict[str, Any]] | None = None,
        bridge: dict[str, Any] | None = None,
        walltime: float | None = None,
    ) -> None:
        """Log an MLLM decision turn (model badge, reasoning trace, tool/code output, tokens)."""
        if isinstance(action_args, str):
            try:
                args_dict = json.loads(action_args)
            except Exception:
                args_dict = {"raw": action_args}
        else:
            args_dict = dict(action_args or {})

        if code is None and action_name == "run_code":
            code = args_dict.get("code")
        if intent_summary is None and action_name:
            intent_summary = cleanrua_parser._summarize_intent(action_name, args_dict)

        usage_clean = dict(usage or {})
        payload: dict[str, Any] = {
            "model": model or self._meta.get("model"),
            "reasoning": reasoning,
            "intent_summary": intent_summary,
            "content": content,
            "action_name": action_name or "action",
            "action_args": args_dict,
            "code": code,
            "usage": usage_clean,
        }
        if think_time_s is not None:
            payload["think_time_s"] = round(float(think_time_s), 3)
            self._step_timings.setdefault(step, {})["think_time_s"] = float(think_time_s)
        if point_queries:
            payload["point_queries"] = point_queries
        if bridge:
            payload["bridge"] = bridge

        self._add_summary(
            rua_summary.make_rua_summary(rua_metadata.TAG_LLM_TURN, payload),
            step=step,
            walltime=walltime,
        )

        # Native TensorBoard Scalars & Text integration
        if usage_clean:
            cum_tok = usage_clean.get("cumulative_tokens") or usage_clean.get("total_tokens")
            if cum_tok is not None:
                self.add_scalar("charts/total_tokens", cum_tok, step, walltime)
            for src_k, dst_k in (
                ("prompt_tokens", "rua/tokens/step_prompt"),
                ("completion_tokens", "rua/tokens/step_completion"),
                ("reasoning_tokens", "rua/tokens/step_reasoning"),
            ):
                if usage_clean.get(src_k) is not None:
                    self.add_scalar(dst_k, usage_clean[src_k], step, walltime)

        trace_md = f"**Step {step}** · `{payload['model']}` · `{payload['action_name']}`\n\n"
        if reasoning:
            trace_md += f"> {reasoning}\n\n"
        elif intent_summary:
            trace_md += f"*{intent_summary}*\n\n"
        if code:
            trace_md += f"```python\n{code}\n```"
        else:
            trace_md += f"```json\n{json.dumps(args_dict, ensure_ascii=False, indent=2)}\n```"
        self.add_text("rua/llm_trace", trace_md, global_step=step, walltime=walltime)

    def add_execution(
        self,
        step: int,
        *,
        tool_name: str | None = None,
        ok: bool = True,
        output: str | None = None,
        error: str | None = None,
        errors: dict[str, Any] | None = None,
        stop_reason: str | None = None,
        targets_reached: bool | None = None,
        steps: int = 0,
        native_steps: int | None = None,
        start_native_step: int | None = None,
        exec_time_s: float | None = None,
        arms: dict[str, Any] | None = None,
        keypose_log: list[dict[str, Any]] | None = None,
        grippers: dict[str, Any] | None = None,
        point_queries: list[dict[str, Any]] | None = None,
        reward: float = 0.0,
        terminated: bool = False,
        truncated: bool = False,
        walltime: float | None = None,
    ) -> None:
        """Log tool/program execution results, robot arm telemetry, and environment progress."""
        s_start = (
            int(start_native_step)
            if start_native_step is not None
            else self._last_native_steps
        )
        s_end = (
            int(native_steps)
            if native_steps is not None
            else s_start + int(steps or 0)
        )
        step_delta = max(0, s_end - s_start)
        self._last_native_steps = s_end

        arms_clean: dict[str, Any] = {}
        max_pos_err: float | None = None
        max_rot_err: float | None = None
        err_dict = errors or {}
        for arm_name, arm_state in (arms or {}).items():
            if not isinstance(arm_state, dict):
                continue
            pose = arm_state.get("pose") or arm_state.get("ee_pose") or []
            if hasattr(pose, "tolist"):
                pose = pose.tolist()
            err = err_dict.get(arm_name) or []
            pos_e = arm_state.get("pos_error_m")
            rot_e = arm_state.get("rot_error_rad")
            if pos_e is None and len(err) >= 1:
                pos_e = float(err[0])
            if rot_e is None and len(err) >= 2:
                rot_e = float(err[1])
            if pos_e is not None:
                max_pos_err = max(max_pos_err or 0.0, float(pos_e))
            if rot_e is not None:
                max_rot_err = max(max_rot_err or 0.0, float(rot_e))

            grip = float(arm_state.get("gripper", 1.0))
            arms_clean[arm_name] = {
                "pose": [round(float(x), 4) for x in list(pose)[:6]],
                "gripper": round(grip, 4),
                "gripper_command": round(
                    float(arm_state.get("gripper_command", grip)), 4
                ),
                "pos_error_m": round(float(pos_e), 5) if pos_e is not None else None,
                "rot_error_rad": round(float(rot_e), 5) if rot_e is not None else None,
            }
            if arm_name in ("left", "right"):
                self.add_scalar(f"rua/arms/{arm_name}_gripper", grip, step, walltime)

        if max_pos_err is None and err_dict:
            for err in err_dict.values():
                if isinstance(err, (list, tuple)) and len(err) >= 1:
                    max_pos_err = max(max_pos_err or 0.0, float(err[0]))
                if isinstance(err, (list, tuple)) and len(err) >= 2:
                    max_rot_err = max(max_rot_err or 0.0, float(err[1]))

        payload: dict[str, Any] = {
            "tool_name": tool_name or "tool",
            "ok": bool(ok),
            "steps": int(steps if steps else step_delta),
            "native_steps": s_end,
            "stop_reason": stop_reason,
            "targets_reached": targets_reached,
            "output": output,
            "error": error,
            "errors": errors,
            "keypose_log": keypose_log,
            "grippers": grippers,
            "reward": float(reward),
            "terminated": bool(terminated),
            "truncated": bool(truncated),
            "arms": arms_clean,
            "frames": {
                "start_native_step": s_start,
                "end_native_step": s_end,
                "step_delta": step_delta,
            },
        }
        if point_queries:
            payload["point_queries"] = point_queries
        if exec_time_s is not None:
            payload["exec_time_s"] = round(float(exec_time_s), 3)
            self._step_timings.setdefault(step, {})["exec_time_s"] = float(exec_time_s)
            if "think_time_s" in self._step_timings[step]:
                self.add_step_timing(
                    step,
                    think_time_s=self._step_timings[step]["think_time_s"],
                    exec_time_s=float(exec_time_s),
                    walltime=walltime,
                )

        self._add_summary(
            rua_summary.make_rua_summary(rua_metadata.TAG_EXECUTION, payload),
            step=step,
            walltime=walltime,
        )

        # Native TensorBoard scalars
        self.add_scalar("charts/reward", float(reward), step, walltime)
        self.add_scalar("charts/native_steps", s_end, step, walltime)
        self.add_scalar("charts/tool_ok", 1.0 if ok else 0.0, step, walltime)
        self.add_scalar("rua/control/step_delta", step_delta, step, walltime)
        if max_pos_err is not None:
            self.add_scalar("rua/control/pos_error_m", max_pos_err, step, walltime)
        if max_rot_err is not None:
            self.add_scalar("rua/control/rot_error_rad", max_rot_err, step, walltime)

    def add_step_timing(
        self,
        step: int,
        *,
        think_time_s: float,
        exec_time_s: float,
        phase_breakdown: dict[str, float] | None = None,
        walltime: float | None = None,
    ) -> None:
        """Log per-step model thinking vs program execution latency for the timeline bar."""
        th = max(0.0, float(think_time_s))
        ex = max(0.0, float(exec_time_s))
        tot = th + ex
        self._cum_think_s += th
        self._cum_exec_s += ex

        payload: dict[str, Any] = {
            "think_time_s": round(th, 3),
            "exec_time_s": round(ex, 3),
            "total_time_s": round(tot, 3),
            "cum_think_s": round(self._cum_think_s, 3),
            "cum_exec_s": round(self._cum_exec_s, 3),
        }
        if phase_breakdown:
            payload["phase_breakdown"] = phase_breakdown

        self._add_summary(
            rua_summary.make_rua_summary(rua_metadata.TAG_STEP_TIMING, payload),
            step=step,
            walltime=walltime,
        )

        self.add_scalar("rua/timing/think_s", th, step, walltime)
        self.add_scalar("rua/timing/exec_s", ex, step, walltime)
        self.add_scalar("rua/timing/step_total_s", tot, step, walltime)
        self.add_scalar(
            "rua/timing/cumulative_think_s", self._cum_think_s, step, walltime
        )
        self.add_scalar(
            "rua/timing/cumulative_exec_s", self._cum_exec_s, step, walltime
        )
        self.add_scalar(
            "rua/timing/cumulative_total_s",
            self._cum_think_s + self._cum_exec_s,
            step,
            walltime,
        )

    def add_rua_step(
        self,
        step: int,
        *,
        rgb: dict[str, Any] | None = None,
        depth: dict[str, Any] | None = None,
        model: str | None = None,
        reasoning: str | None = None,
        content: str | None = None,
        action_name: str | None = None,
        action_args: dict[str, Any] | str | None = None,
        code: str | None = None,
        usage: dict[str, Any] | None = None,
        ok: bool = True,
        output: str | None = None,
        error: str | None = None,
        errors: dict[str, Any] | None = None,
        stop_reason: str | None = None,
        steps: int = 0,
        native_steps: int | None = None,
        arms: dict[str, Any] | None = None,
        point_queries: list[dict[str, Any]] | None = None,
        reward: float = 0.0,
        terminated: bool = False,
        truncated: bool = False,
        think_time_s: float = 0.0,
        exec_time_s: float = 0.0,
        walltime: float | None = None,
    ) -> None:
        """All-in-one convenience logger for one complete RUA perceive-think-act cycle."""
        if rgb or depth or point_queries:
            self.add_cameras(
                step,
                rgb=rgb,
                depth=depth,
                point_queries=point_queries,
                walltime=walltime,
            )
        self.add_llm_turn(
            step,
            model=model,
            reasoning=reasoning,
            content=content,
            action_name=action_name,
            action_args=action_args,
            code=code,
            usage=usage,
            point_queries=point_queries,
            walltime=walltime,
        )
        self.add_execution(
            step,
            tool_name=action_name,
            ok=ok,
            output=output,
            error=error,
            errors=errors,
            stop_reason=stop_reason,
            steps=steps,
            native_steps=native_steps,
            arms=arms,
            reward=reward,
            terminated=terminated,
            truncated=truncated,
            walltime=walltime,
        )
        self.add_step_timing(
            step,
            think_time_s=think_time_s,
            exec_time_s=exec_time_s,
            walltime=walltime,
        )

    def add_episode_result(
        self,
        *,
        success: bool,
        status: str | None = None,
        score: float = 0.0,
        stop_reason: str = "completed",
        decisions: int | None = None,
        native_steps: int | None = None,
        step_limit: int | None = None,
        model_s: float | None = None,
        env_s: float | None = None,
        elapsed_s: float | None = None,
        total_tokens: int = 0,
        reasoning_tokens: int = 0,
        tool_calls: dict[str, int] | None = None,
        tool_errors: dict[str, int] | None = None,
        depth_queries: int = 0,
        total_reward: float = 0.0,
        extra: dict[str, Any] | None = None,
        write_hparams: bool = True,
        walltime: float | None = None,
    ) -> None:
        """Log final episode verdict and populate TensorBoard Scalars & HParams."""
        final_step = int(decisions if decisions is not None else self._max_step)
        m_s = round(float(model_s if model_s is not None else self._cum_think_s), 2)
        e_s = round(float(env_s if env_s is not None else self._cum_exec_s), 2)
        el_s = round(float(elapsed_s if elapsed_s is not None else (m_s + e_s)), 2)
        ns = int(native_steps if native_steps is not None else self._last_native_steps)

        resolved_status = (
            str(status).strip().lower()
            if status in ("running", "success", "failure")
            else ("success" if bool(success) else "failure")
        )
        payload: dict[str, Any] = {
            "status": resolved_status,
            "success": bool(success),
            "score": float(score),
            "stop_reason": stop_reason,
            "decisions": final_step,
            "native_steps": ns,
            "step_limit": int(step_limit or self._meta.get("step_limit") or 0),
            "model_s": m_s,
            "env_s": e_s,
            "elapsed_s": el_s,
            "total_tokens": int(total_tokens),
            "reasoning_tokens": int(reasoning_tokens),
            "tool_calls": dict(tool_calls or {}),
            "tool_errors": dict(tool_errors or {}),
            "depth_queries": int(depth_queries),
            "total_reward": float(total_reward),
        }
        if extra:
            payload.update(extra)

        self._add_summary(
            rua_summary.make_rua_summary(rua_metadata.TAG_EPISODE_RESULT, payload),
            step=final_step,
            walltime=walltime,
        )

        self.add_scalar("charts/success", 1.0 if success else 0.0, final_step, walltime)
        self.add_scalar("charts/score", float(score), final_step, walltime)
        self.add_scalar("rua/episode/model_s", m_s, final_step, walltime)
        self.add_scalar("rua/episode/env_s", e_s, final_step, walltime)
        self.add_scalar("rua/episode/elapsed_s", el_s, final_step, walltime)

        if write_hparams:
            hp_dict = {
                "task": str(self._meta.get("task", "unknown")),
                "algorithm": str(self._meta.get("algorithm", "rua")),
                "paradigm": str(self._meta.get("paradigm", "rua")),
                "model": str(self._meta.get("model", "unknown")),
                "has_depth": bool(self._meta.get("has_depth", False)),
            }
            metric_tags = [
                "charts/success",
                "charts/score",
                "charts/native_steps",
                "rua/episode/model_s",
                "rua/episode/env_s",
                "rua/episode/elapsed_s",
            ]
            for hp_pb in rua_summary.make_hparams_session_summaries(
                hp_dict,
                metric_tags,
                trial_id=self.log_dir.name,
                start_time_secs=self._start_walltime,
                end_time_secs=walltime or time.time(),
                success=bool(success),
            ):
                self._add_summary(hp_pb, step=final_step, walltime=walltime)

        self.flush()

    def flush(self) -> None:
        self._writer.flush()

    def close(self) -> None:
        self._writer.flush()
        self._writer.close()

    def __enter__(self) -> RUAWriter:
        return self

    def __exit__(self, exc_type, exc_val, exc_tb) -> None:
        self.close()
