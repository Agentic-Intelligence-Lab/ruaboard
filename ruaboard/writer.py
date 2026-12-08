"""RUAWriter: Painless SummaryWriter-compatible logger for Robot-Use Agents.

Designed to be as effortless as TensorBoard's `SummaryWriter`:

```python
from ruaboard import RUAWriter  # or SummaryWriter

with RUAWriter("runs/exp_01", task="Stack the three bowls together.") as writer:
    for step in range(1, max_steps + 1):
        with writer.time_model():
            reply = client.chat.completions.create(...)
        with writer.time_exec():
            obs_next, reward, terminated, truncated, info = env.step(action)

        writer.add_rua_step(
            step,
            observation=obs,
            model_response=reply,
            execution=obs_next.get("feedback"),
        )
        obs = obs_next

    writer.add_episode_result(success=True)
```

Out of the box, RUABoard generates ONLY two clean tabs:
1. **STUDIO** — Synchronized multi-view cameras, Tracks timeline, and syntax-highlighted cards.
2. **SCALARS** — Structured curves automatically grouped into `System/*`, `Model/*`, and `Execution/*`.
"""

from __future__ import annotations

import contextlib
from dataclasses import dataclass
import io
import json
from pathlib import Path
import shutil
import subprocess
import sys
import time
from typing import Any, Iterator

import numpy as np
from PIL import Image

from ruaboard.parsers import (
    parse_execution,
    parse_model_response,
    parse_observation,
)
from tensorboard.compat.proto import event_pb2
from tensorboard.plugins.ruaboard import cleanrua_parser
from tensorboard.plugins.ruaboard import metadata as rua_metadata
from tensorboard.plugins.ruaboard import summary as rua_summary
from tensorboard.summary.writer.event_file_writer import EventFileWriter


class _TeeStream:
    """Tee writes to both the original terminal stream and an in-memory buffer."""

    def __init__(self, primary: Any, buf: io.StringIO) -> None:
        self._primary = primary
        self._buf = buf

    def write(self, s: str) -> int:
        self._buf.write(s)
        if self._primary is not None:
            return self._primary.write(s)
        return len(s)

    def flush(self) -> None:
        if self._primary is not None and hasattr(self._primary, "flush"):
            self._primary.flush()

    def __getattr__(self, name: str) -> Any:
        return getattr(self._primary, name)


@dataclass
class ExecCapture:
    """Captured execution feedback returned by `with writer.time_exec(...):`."""

    ok: bool = True
    output: str | None = None
    error: str | None = None
    elapsed_s: float = 0.0

    def to_dict(self) -> dict[str, Any]:
        return {
            "ok": self.ok,
            "output": self.output,
            "error": self.error,
            "exec_time_s": self.elapsed_s,
        }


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
    norm = np.clip(1.0 - (arr - vmin) / (vmax - vmin), 0.0, 1.0)
    r = np.clip(1.5 - np.abs(4.0 * norm - 3.0), 0.0, 1.0)
    g = np.clip(1.5 - np.abs(4.0 * norm - 2.0), 0.0, 1.0)
    b = np.clip(1.5 - np.abs(4.0 * norm - 1.0), 0.0, 1.0)
    rgb[..., 0] = (r * 255).astype(np.uint8)
    rgb[..., 1] = (g * 255).astype(np.uint8)
    rgb[..., 2] = (b * 255).astype(np.uint8)
    rgb[~valid] = (18, 22, 30)
    return rgb


class RUAWriter:
    """Drop-in `SummaryWriter` replacement with zero-boilerplate RUA step logging."""

    def __init__(
        self,
        log_dir: str | Path | None = None,
        *,
        task: str | None = None,
        instruction: str | None = None,
        model: str | None = None,
        reasoning_effort: str | None = None,
        display_name: str | None = None,
        algorithm: str | None = None,
        cameras: list[str] | tuple[str, ...] | None = None,
        has_depth: bool = False,
        step_limit: int = 0,
        write_tb_images: bool = False,
        tb_image_stride: int = 1,
        write_tb_text: bool = False,
        write_custom_scalars: bool = False,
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
        self._write_tb_images = bool(write_tb_images)
        self._tb_image_stride = max(1, int(tb_image_stride))
        self._write_tb_text = bool(write_tb_text)
        self._link_existing_media = bool(link_existing_media)
        self._start_walltime = time.time()
        self._last_step_walltime = self._start_walltime

        self._cum_think_s = 0.0
        self._cum_exec_s = 0.0
        self._last_native_steps = 0
        self._max_step = 0
        self._auto_step = 0
        self._logged_steps = 0
        self._cum_errors = 0
        self._cum_tokens = 0
        self._cum_reward = 0.0
        self._pending_model_time_s: float | None = None
        self._pending_exec_time_s: float | None = None
        self._pending_exec_capture: dict[str, Any] | None = None
        self._step_timings: dict[int, dict[str, float]] = {}

        resolved_instruction = instruction if instruction is not None else (task or "")
        self._meta: dict[str, Any] = {
            "display_name": display_name,
            "model": model or "unknown",
            "reasoning_effort": reasoning_effort,
            "algorithm": algorithm or "rua",
            "paradigm": cleanrua_parser.infer_paradigm(algorithm or ""),
            "task": task or "task",
            "instruction": resolved_instruction,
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

        if any([display_name, model, reasoning_effort, algorithm, task, instruction]):
            self.add_episode_meta(
                display_name=display_name,
                model=model,
                reasoning_effort=reasoning_effort,
                algorithm=algorithm,
                task=task,
                instruction=resolved_instruction,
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
    # Lightweight Zero-Variable Timing Context Managers
    # ------------------------------------------------------------------

    @contextlib.contextmanager
    def time_model(self) -> Iterator[None]:
        """Measure LLM/VLM inference latency for the next `add_rua_step()` call."""
        t0 = time.perf_counter()
        try:
            yield
        finally:
            dt = max(0.0, time.perf_counter() - t0)
            self._pending_model_time_s = (self._pending_model_time_s or 0.0) + dt

    @contextlib.contextmanager
    def time_exec(
        self,
        *,
        capture_output: bool = False,
        suppress_errors: bool = False,
    ) -> Iterator[ExecCapture]:
        """Measure execution latency and optionally capture `stdout`/`stderr`/exceptions.

        Args:
            capture_output: If True, tees `stdout` and `stderr` during the block (still
                printing to the terminal) so Code-as-Policies `exec(code)` calls without
                an explicit return value are automatically captured for `add_rua_step()`.
            suppress_errors: If True, catches exceptions raised inside the block, marks
                the step as `ok=False` with the exception message, and lets the agent
                loop continue cleanly.
        """
        cap = ExecCapture()
        out_buf = io.StringIO() if capture_output else None
        err_buf = io.StringIO() if capture_output else None
        t0 = time.perf_counter()
        with contextlib.ExitStack() as stack:
            if capture_output and out_buf is not None and err_buf is not None:
                stack.enter_context(contextlib.redirect_stdout(_TeeStream(sys.stdout, out_buf)))
                stack.enter_context(contextlib.redirect_stderr(_TeeStream(sys.stderr, err_buf)))
            try:
                yield cap
            except BaseException as exc:
                cap.ok = False
                err_msg = f"{type(exc).__name__}: {exc}"
                if err_buf is not None and err_buf.getvalue().strip():
                    err_msg = f"{err_buf.getvalue().strip()}\n{err_msg}"
                cap.error = err_msg
                if not suppress_errors or not isinstance(exc, Exception):
                    raise
            finally:
                dt = max(0.0, time.perf_counter() - t0)
                cap.elapsed_s = dt
                self._pending_exec_time_s = (self._pending_exec_time_s or 0.0) + dt
                if out_buf is not None:
                    stdout_txt = out_buf.getvalue().strip()
                    stderr_txt = err_buf.getvalue().strip() if err_buf is not None else ""
                    if stdout_txt and cap.output is None:
                        cap.output = stdout_txt
                    if stderr_txt:
                        if not cap.ok and not cap.error:
                            cap.error = stderr_txt
                        elif cap.ok:
                            cap.output = (
                                f"{cap.output}\n{stderr_txt}".strip()
                                if cap.output
                                else stderr_txt
                            )
                if capture_output or not cap.ok or cap.output is not None or cap.error is not None:
                    self._pending_exec_capture = cap.to_dict()

    # Backward-compatible alias
    time_code = time_exec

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
        """Write a scalar value just like `SummaryWriter.add_scalar`."""
        if hasattr(scalar_value, "item"):
            scalar_value = scalar_value.item()
        self._add_summary(
            rua_summary.make_scalar_summary(tag, float(scalar_value)),
            step=int(global_step if global_step is not None else self._max_step),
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
        """Explicitly write a Markdown text summary to TensorBoard's native Text tab."""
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
        """Explicitly write an image summary to TensorBoard's native Images tab."""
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
    # Painless Primary RUA Step Logger (`add_rua_step`)
    # ------------------------------------------------------------------

    def add_rua_step(
        self,
        global_step: int | None = None,
        *,
        observation: Any = None,
        model_response: Any = None,
        execution: Any = None,
        model_time_s: float | None = None,
        exec_time_s: float | None = None,
        system_metrics: dict[str, float | int] | None = None,
        walltime: float | None = None,
        **extra: Any,
    ) -> int:
        """Log one complete RUA perceive-think-act cycle with automatic parsing.

        Args:
            global_step: Step index (`1, 2, ...`). Auto-increments if omitted.
            observation: Raw Gym `obs` dict (`{"cameras": ...}`), flat `{cam: img}`
                dict, list of images, or single HWC/PIL/path image.
            model_response: Raw OpenAI / Anthropic / Gemini / LiteLLM response object
                or dict, assistant `message` dict, or raw Markdown/code string.
            execution: Raw tool feedback JSON/dict, stdout string, `Exception`,
                `CompletedProcess`, or Gym `env.step()` return tuple.
            model_time_s: Optional LLM inference duration (auto-filled if `with writer.time_model():`
                was used, or extracted from response metadata / wall-clock delta).
            exec_time_s: Optional action/robot execution duration (auto-filled if
                `with writer.time_exec():` was used).
            code_time_s: Backwards-compatible alias for `exec_time_s`.
            system_metrics: Optional extra `System/<key>` scalar metrics (e.g. `{"gpu_util": 82}`).
            walltime: Optional Unix timestamp.
            **extra: Optional explicit overrides (`rgb`, `depth`, `model`, `reasoning`,
                `action_name`, `action_args`, `code`, `usage`, `ok`, `output`, `error`,
                `reward`, `think_time_s`, `exec_time_s`, `fps`, etc.).

        Returns:
            The resolved `global_step` integer.
        """
        now_wt = float(walltime) if walltime is not None else time.time()
        if global_step is None:
            if "step" in extra and extra["step"] is not None:
                step = int(extra.pop("step"))
            else:
                self._auto_step = max(self._auto_step, self._max_step) + 1
                step = self._auto_step
        else:
            step = int(global_step)
            self._auto_step = max(self._auto_step, step)

        # 1. Parse observation, model_response, and execution via built-in parsers
        pending_capture = self._pending_exec_capture
        self._pending_exec_capture = None
        if execution is None and pending_capture is not None:
            execution = pending_capture

        p_obs = parse_observation(observation)
        p_resp = parse_model_response(model_response)
        p_exec = parse_execution(execution)

        # Merge optional explicit/legacy overrides cleanly
        rgb = dict(p_obs.rgb)
        if isinstance(extra.get("rgb"), dict):
            rgb.update(extra["rgb"])
        elif extra.get("rgb") is not None:
            rgb.update(parse_observation(extra["rgb"]).rgb)

        depth = dict(p_obs.depth)
        for aux_override_key in ("aux", "auxiliary", "depth"):
            ov = extra.get(aux_override_key)
            if isinstance(ov, dict):
                depth.update(ov)
            elif ov is not None:
                depth.update(parse_observation({aux_override_key: ov}).depth)

        point_queries = extra.get("point_queries") or p_obs.point_queries
        depth_errors = extra.get("depth_errors")

        resolved_model = extra.get("model") or p_resp.model
        resolved_effort = extra.get("reasoning_effort") or p_resp.reasoning_effort
        meta_updates: dict[str, Any] = {}
        if resolved_model and self._meta.get("model") in (None, "", "unknown"):
            meta_updates["model"] = str(resolved_model)
        if resolved_effort and not self._meta.get("reasoning_effort"):
            meta_updates["reasoning_effort"] = str(resolved_effort)
        if meta_updates:
            self.add_episode_meta(walltime=now_wt, **meta_updates)

        reasoning = extra.get("reasoning") if extra.get("reasoning") is not None else p_resp.reasoning
        content = extra.get("content") if extra.get("content") is not None else p_resp.content
        action_name = extra.get("action_name") or p_resp.action_name or p_exec.tool_name or "action"
        action_args = (
            extra.get("action_args")
            if extra.get("action_args") is not None
            else p_resp.action_args
        )
        code = extra.get("code") if extra.get("code") is not None else p_resp.code
        intent_summary = extra.get("intent_summary")

        usage = dict(p_resp.usage)
        if isinstance(extra.get("usage"), dict):
            for k, v in extra["usage"].items():
                if v is not None:
                    usage[k] = v

        ok = bool(extra["ok"]) if "ok" in extra and extra["ok"] is not None else p_exec.ok
        output = extra.get("output") if extra.get("output") is not None else p_exec.output
        error = extra.get("error") if extra.get("error") is not None else p_exec.error
        errors = extra.get("errors") if extra.get("errors") is not None else p_exec.errors
        stop_reason = (
            extra.get("stop_reason") if extra.get("stop_reason") is not None else p_exec.stop_reason
        )
        targets_reached = (
            extra.get("targets_reached")
            if extra.get("targets_reached") is not None
            else p_exec.targets_reached
        )
        sub_steps = int(extra["steps"]) if extra.get("steps") is not None else p_exec.steps
        native_steps = (
            int(extra["native_steps"])
            if extra.get("native_steps") is not None
            else (
                p_exec.native_steps
                if p_exec.native_steps is not None
                else p_obs.frame_index
            )
        )
        start_native_step = extra.get("start_native_step")
        arms = extra.get("arms") or p_exec.arms or p_obs.arms
        reward = extra.get("reward") if "reward" in extra else p_exec.reward
        terminated = (
            bool(extra["terminated"]) if "terminated" in extra else p_exec.terminated
        )
        truncated = bool(extra["truncated"]) if "truncated" in extra else p_exec.truncated

        # 2. Resolve Model vs Exec latency (context managers -> explicit args -> parsed -> wall-clock)
        pending_m = self._pending_model_time_s
        pending_c = self._pending_exec_time_s
        self._pending_model_time_s = None
        self._pending_exec_time_s = None

        m_time = (
            model_time_s
            if model_time_s is not None
            else (
                extra.get("think_time_s")
                if extra.get("think_time_s") is not None
                else (pending_m if pending_m is not None else p_resp.think_time_s)
            )
        )
        c_time = (
            exec_time_s
            if exec_time_s is not None
            else (
                extra.get("code_time_s")
                if extra.get("code_time_s") is not None
                else (pending_c if pending_c is not None else p_exec.exec_time_s)
            )
        )

        wall_delta = max(0.0, now_wt - self._last_step_walltime)
        self._last_step_walltime = now_wt

        if m_time is None and c_time is None:
            m_s = wall_delta if model_response is not None else 0.0
            c_s = 0.0 if model_response is not None else wall_delta
        elif m_time is None:
            c_s = max(0.0, float(c_time or 0.0))
            m_s = max(0.0, wall_delta - c_s) if walltime is None else 0.0
        elif c_time is None:
            m_s = max(0.0, float(m_time or 0.0))
            c_s = max(0.0, wall_delta - m_s) if walltime is None else 0.0
        else:
            m_s = max(0.0, float(m_time))
            c_s = max(0.0, float(c_time))

        prev_frames = self._last_native_steps

        # 3. Write Studio plugin records
        if rgb or depth or point_queries:
            self.add_cameras(
                step,
                rgb=rgb,
                depth=depth,
                point_queries=point_queries,
                depth_errors=depth_errors,
                walltime=now_wt,
            )

        self.add_llm_turn(
            step,
            model=resolved_model,
            reasoning=reasoning,
            intent_summary=intent_summary,
            content=content,
            action_name=action_name,
            action_args=action_args,
            code=code,
            usage=usage,
            point_queries=point_queries,
            bridge=extra.get("bridge"),
            walltime=now_wt,
            _emit_scalars=False,
        )

        self.add_execution(
            step,
            tool_name=action_name,
            ok=ok,
            output=output,
            error=error,
            errors=errors,
            stop_reason=stop_reason,
            targets_reached=targets_reached,
            steps=sub_steps,
            start_native_step=start_native_step,
            native_steps=native_steps,
            arms=arms,
            keypose_log=extra.get("keypose_log"),
            grippers=extra.get("grippers"),
            reward=float(reward or 0.0),
            terminated=terminated,
            truncated=truncated,
            walltime=now_wt,
            _emit_scalars=False,
        )

        self.add_step_timing(
            step,
            think_time_s=m_s,
            exec_time_s=c_s,
            walltime=now_wt,
            _emit_scalars=False,
        )

        # 4. Emit categorized SCALARS (`System/*`, `Model/*`, `Execution/*`)
        frame_delta = max(0, self._last_native_steps - prev_frames) or max(0, sub_steps)
        explicit_fps = extra.get("fps") or p_exec.fps or p_obs.fps
        self._emit_categorized_scalars(
            step=step,
            walltime=now_wt,
            model_s=m_s,
            code_s=c_s,
            reasoning=reasoning,
            content=content,
            code=code,
            action_args=action_args,
            usage=usage,
            ok=ok,
            output=output,
            error=error,
            reward=reward,
            frame_delta=frame_delta,
            explicit_fps=float(explicit_fps) if explicit_fps is not None else None,
            system_metrics=system_metrics,
        )
        self._writer.flush()
        return step

    def _emit_categorized_scalars(
        self,
        *,
        step: int,
        walltime: float,
        model_s: float,
        code_s: float,
        reasoning: str | None,
        content: str | None,
        code: str | None,
        action_args: Any,
        usage: dict[str, Any],
        ok: bool,
        output: str | None,
        error: str | None,
        reward: float | None,
        frame_delta: int = 0,
        explicit_fps: float | None = None,
        system_metrics: dict[str, float | int] | None = None,
    ) -> None:
        """Write clean categorized scalars under `System/*`, `Model/*`, and `Execution/*`."""
        self._logged_steps += 1
        if not ok:
            self._cum_errors += 1

        step_s = max(0.0, model_s + code_s)

        # ---------------- 1. System/* ----------------
        self.add_scalar("System/step_latency_s", step_s, step, walltime)
        self.add_scalar("System/model_latency_s", model_s, step, walltime)
        self.add_scalar("System/exec_latency_s", code_s, step, walltime)
        if step_s > 1e-6:
            self.add_scalar("System/model_time_ratio", model_s / step_s, step, walltime)
            self.add_scalar(
                "System/throughput_steps_per_min", 60.0 / step_s, step, walltime
            )

        if explicit_fps is not None and explicit_fps > 0:
            self.add_scalar("System/observation_fps", explicit_fps, step, walltime)
        elif frame_delta > 0 and code_s > 1e-3:
            self.add_scalar(
                "System/observation_fps", min(240.0, frame_delta / code_s), step, walltime
            )

        comp_tok = int(usage.get("completion_tokens") or 0)
        tot_tok = int(usage.get("total_tokens") or 0)
        if comp_tok > 0 and model_s > 1e-3:
            self.add_scalar("System/tokens_per_sec", comp_tok / model_s, step, walltime)

        if system_metrics:
            for k, v in system_metrics.items():
                if v is not None:
                    self.add_scalar(f"System/{k}", float(v), step, walltime)

        # ---------------- 2. Model/* ----------------
        reason_str = (reasoning or "").strip()
        content_str = (content or "").strip()
        if code is None and isinstance(action_args, dict) and isinstance(action_args.get("code"), str):
            code = action_args["code"]
        payload_str = (
            code
            if code
            else (
                json.dumps(action_args, ensure_ascii=False)
                if isinstance(action_args, dict) and action_args
                else (str(action_args) if action_args else "")
            )
        )
        resp_len = len(reason_str) + len(payload_str)
        if content_str and content_str != reason_str:
            resp_len += len(content_str)
        code_line_cnt = len(code.splitlines()) if code else 0

        self.add_scalar("Model/response_length_chars", resp_len, step, walltime)
        self.add_scalar("Model/reasoning_length_chars", len(reason_str), step, walltime)
        self.add_scalar("Model/code_lines", code_line_cnt, step, walltime)

        if tot_tok > 0 or comp_tok > 0 or int(usage.get("prompt_tokens") or 0) > 0:
            if usage.get("cumulative_tokens"):
                self._cum_tokens = max(self._cum_tokens, int(usage["cumulative_tokens"]))
            else:
                self._cum_tokens += tot_tok
            if tot_tok > 0:
                self.add_scalar("Model/total_tokens", tot_tok, step, walltime)
            if usage.get("prompt_tokens") is not None:
                self.add_scalar(
                    "Model/prompt_tokens", int(usage["prompt_tokens"]), step, walltime
                )
            if usage.get("completion_tokens") is not None:
                self.add_scalar(
                    "Model/completion_tokens",
                    int(usage["completion_tokens"]),
                    step,
                    walltime,
                )
            if usage.get("reasoning_tokens"):
                self.add_scalar(
                    "Model/reasoning_tokens",
                    int(usage["reasoning_tokens"]),
                    step,
                    walltime,
                )
            if self._cum_tokens > 0:
                self.add_scalar(
                    "Model/cumulative_tokens", self._cum_tokens, step, walltime
                )

        # ---------------- 3. Execution/* ----------------
        ok_steps = max(0, self._logged_steps - self._cum_errors)
        health_rate = ok_steps / max(1, self._logged_steps)
        out_len = len((output or "").strip()) + len((error or "").strip())

        self.add_scalar("Execution/step_ok", 1.0 if ok else 0.0, step, walltime)
        self.add_scalar("Execution/cumulative_errors", self._cum_errors, step, walltime)
        self.add_scalar("Execution/health_rate", health_rate, step, walltime)
        self.add_scalar("Execution/output_length_chars", out_len, step, walltime)
        if reward is not None:
            r_val = float(reward)
            self._cum_reward += r_val
            if r_val != 0.0 or self._cum_reward != 0.0:
                self.add_scalar("Execution/reward", r_val, step, walltime)

    # ------------------------------------------------------------------
    # Granular Structured RUABoard `.add_xxx()` APIs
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
        reasoning_effort: str | None = None,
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
        """Record episode-level metadata for RUABoard Studio."""
        updates: dict[str, Any] = {}
        if display_name is not None:
            updates["display_name"] = display_name
        if task is not None:
            updates["task"] = task
            if instruction is None and not self._meta.get("instruction"):
                updates["instruction"] = task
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
        if reasoning_effort is not None:
            updates["reasoning_effort"] = reasoning_effort
        elif (
            not self._meta.get("reasoning_effort")
            and isinstance(hyperparameters, dict)
            and hyperparameters.get("reasoning_effort")
        ):
            updates["reasoning_effort"] = str(hyperparameters["reasoning_effort"])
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
        self._writer.flush()

        if self._write_tb_text:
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
            if arr.ndim == 3 and (
                dataformats.upper() == "CHW"
                or (arr.shape[0] in (1, 3, 4) and arr.shape[-1] not in (1, 3, 4))
            ):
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
        self._writer.flush()

    def add_llm_turn(
        self,
        step: int,
        *,
        model_response: Any = None,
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
        _emit_scalars: bool = True,
    ) -> None:
        """Log an LLM/VLM decision turn (accepts either raw `model_response` or explicit fields)."""
        if model_response is not None:
            p = parse_model_response(model_response)
            model = model or p.model
            reasoning = reasoning if reasoning is not None else p.reasoning
            content = content if content is not None else p.content
            action_name = action_name or p.action_name
            action_args = action_args if action_args is not None else p.action_args
            code = code if code is not None else p.code
            usage = {**p.usage, **(usage or {})}
            if think_time_s is None:
                think_time_s = p.think_time_s

        if isinstance(action_args, str):
            try:
                args_dict = json.loads(action_args)
            except Exception:
                args_dict = {"raw": action_args}
        else:
            args_dict = dict(action_args or {})

        if code is None and (action_name == "run_code" or isinstance(args_dict.get("code"), str)):
            code = args_dict.get("code")
        if intent_summary is None and action_name:
            intent_summary = cleanrua_parser._summarize_intent(action_name, args_dict)

        if model and self._meta.get("model") in (None, "", "unknown"):
            self.add_episode_meta(model=model, walltime=walltime)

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

        wt = float(walltime) if walltime is not None else time.time()
        self._add_summary(
            rua_summary.make_rua_summary(rua_metadata.TAG_LLM_TURN, payload),
            step=step,
            walltime=wt,
        )

        if _emit_scalars:
            reason_str = (reasoning or "").strip()
            content_str = (content or "").strip()
            payload_str = code if code else (json.dumps(args_dict, ensure_ascii=False) if args_dict else "")
            resp_len = len(reason_str) + len(payload_str) + (
                len(content_str) if content_str and content_str != reason_str else 0
            )
            self.add_scalar("Model/response_length_chars", resp_len, step, wt)
            self.add_scalar("Model/reasoning_length_chars", len(reason_str), step, wt)
            self.add_scalar("Model/code_lines", len(code.splitlines()) if code else 0, step, wt)
            tot_tok = int(usage_clean.get("total_tokens") or 0)
            if tot_tok > 0:
                self._cum_tokens = max(
                    self._cum_tokens + tot_tok,
                    int(usage_clean.get("cumulative_tokens") or 0),
                )
                self.add_scalar("Model/total_tokens", tot_tok, step, wt)
                self.add_scalar("Model/cumulative_tokens", self._cum_tokens, step, wt)
            for src_k, dst_k in (
                ("prompt_tokens", "Model/prompt_tokens"),
                ("completion_tokens", "Model/completion_tokens"),
                ("reasoning_tokens", "Model/reasoning_tokens"),
            ):
                if usage_clean.get(src_k):
                    self.add_scalar(dst_k, int(usage_clean[src_k]), step, wt)

        if self._write_tb_text:
            trace_md = f"**Global Step {step}** · `{payload['model']}` · `{payload['action_name']}`\n\n"
            if reasoning:
                trace_md += f"> {reasoning}\n\n"
            elif intent_summary:
                trace_md += f"*{intent_summary}*\n\n"
            if code:
                trace_md += f"```python\n{code}\n```"
            else:
                trace_md += f"```json\n{json.dumps(args_dict, ensure_ascii=False, indent=2)}\n```"
            self.add_text("rua/llm_trace", trace_md, global_step=step, walltime=wt)

    def add_execution(
        self,
        step: int,
        execution: Any = None,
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
        _emit_scalars: bool = True,
    ) -> None:
        """Log tool/program execution feedback (accepts raw `execution` or explicit fields)."""
        if execution is not None:
            p = parse_execution(execution)
            tool_name = tool_name or p.tool_name
            ok = p.ok
            output = output if output is not None else p.output
            error = error if error is not None else p.error
            errors = errors if errors is not None else p.errors
            stop_reason = stop_reason if stop_reason is not None else p.stop_reason
            targets_reached = (
                targets_reached if targets_reached is not None else p.targets_reached
            )
            steps = steps or p.steps
            native_steps = native_steps if native_steps is not None else p.native_steps
            arms = arms or p.arms
            if p.reward is not None and reward == 0.0:
                reward = p.reward
            terminated = terminated or p.terminated
            truncated = truncated or p.truncated
            if exec_time_s is None:
                exec_time_s = p.exec_time_s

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

        wt = float(walltime) if walltime is not None else time.time()
        self._add_summary(
            rua_summary.make_rua_summary(rua_metadata.TAG_EXECUTION, payload),
            step=step,
            walltime=wt,
        )

        if _emit_scalars:
            self._logged_steps += 1
            if not ok:
                self._cum_errors += 1
            ok_steps = max(0, self._logged_steps - self._cum_errors)
            out_len = len((output or "").strip()) + len((error or "").strip())
            self.add_scalar("Execution/step_ok", 1.0 if ok else 0.0, step, wt)
            self.add_scalar("Execution/cumulative_errors", self._cum_errors, step, wt)
            self.add_scalar(
                "Execution/health_rate", ok_steps / max(1, self._logged_steps), step, wt
            )
            self.add_scalar("Execution/output_length_chars", out_len, step, wt)
            if reward:
                self.add_scalar("Execution/reward", float(reward), step, wt)

    def add_step_timing(
        self,
        step: int,
        *,
        think_time_s: float = 0.0,
        exec_time_s: float = 0.0,
        phase_breakdown: dict[str, float] | None = None,
        walltime: float | None = None,
        _emit_scalars: bool = True,
    ) -> None:
        """Log per-step Model vs Code latency for the Tracks timeline."""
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

        wt = float(walltime) if walltime is not None else time.time()
        self._add_summary(
            rua_summary.make_rua_summary(rua_metadata.TAG_STEP_TIMING, payload),
            step=step,
            walltime=wt,
        )

        if _emit_scalars:
            self.add_scalar("System/step_latency_s", tot, step, wt)
            self.add_scalar("System/model_latency_s", th, step, wt)
            self.add_scalar("System/exec_latency_s", ex, step, wt)
            if tot > 1e-6:
                self.add_scalar("System/model_time_ratio", th / tot, step, wt)
                self.add_scalar("System/throughput_steps_per_min", 60.0 / tot, step, wt)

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
        total_tokens: int | None = None,
        reasoning_tokens: int = 0,
        tool_calls: dict[str, int] | None = None,
        tool_errors: dict[str, int] | None = None,
        depth_queries: int = 0,
        total_reward: float | None = None,
        extra: dict[str, Any] | None = None,
        write_hparams: bool = False,
        walltime: float | None = None,
    ) -> None:
        """Finalize episode status (`Running` -> `Success` / `Failure`)."""
        final_step = int(decisions if decisions is not None else self._max_step)
        m_s = round(float(model_s if model_s is not None else self._cum_think_s), 2)
        e_s = round(float(env_s if env_s is not None else self._cum_exec_s), 2)
        el_s = round(float(elapsed_s if elapsed_s is not None else (m_s + e_s)), 2)
        ns = int(native_steps if native_steps is not None else self._last_native_steps)
        tok_tot = int(total_tokens if total_tokens is not None else self._cum_tokens)
        rew_tot = float(total_reward if total_reward is not None else self._cum_reward)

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
            "total_tokens": tok_tot,
            "reasoning_tokens": int(reasoning_tokens),
            "tool_calls": dict(tool_calls or {}),
            "tool_errors": dict(tool_errors or {}),
            "depth_queries": int(depth_queries),
            "total_reward": rew_tot,
        }
        if extra:
            payload.update(extra)

        self._add_summary(
            rua_summary.make_rua_summary(rua_metadata.TAG_EPISODE_RESULT, payload),
            step=final_step,
            walltime=walltime,
        )

        if write_hparams:
            hp_dict = {
                "task": str(self._meta.get("task", "task")),
                "algorithm": str(self._meta.get("algorithm", "rua")),
                "model": str(self._meta.get("model", "unknown")),
            }
            metric_tags = [
                "Execution/health_rate",
                "System/step_latency_s",
                "Model/response_length_chars",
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
