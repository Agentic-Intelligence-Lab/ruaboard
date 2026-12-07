"""Backend TBPlugin and TBLoader for RUABoard on TensorBoard."""

from __future__ import annotations

import hashlib
import json
import mimetypes
import os
import threading
import time
from pathlib import Path
from typing import Any
from urllib.parse import urlencode

import werkzeug.utils
from werkzeug import wrappers

from tensorboard import errors
from tensorboard import plugin_util
from tensorboard.backend import http_util
from tensorboard.data import provider
from tensorboard.plugins import base_plugin
from tensorboard.plugins.ruaboard import cleanrua_parser
from tensorboard.plugins.ruaboard import metadata
from tensorboard.util import tb_logging

logger = tb_logging.get_logger()

_ALLOWED_MEDIA_EXTS = {
    ".png",
    ".jpg",
    ".jpeg",
    ".webp",
    ".gif",
    ".svg",
    ".mp4",
    ".webm",
}


class RUABoardPlugin(base_plugin.TBPlugin):
    """Main studio dashboard plugin for Robot-Use Agents."""

    plugin_name = metadata.PLUGIN_NAME

    def __init__(self, context: base_plugin.TBContext):
        self.data_provider = context.data_provider
        self._flags = context.flags
        logdir_spec = getattr(context.flags, "logdir_spec", "") if context.flags else ""
        self.logdir = context.logdir or logdir_spec or ""
        self._lock = threading.Lock()
        # token -> absolute media file path validated during run/episode assembly
        self._media_registry: dict[str, str] = {}
        self._raw_cache: dict[str, tuple[float, dict[str, Any]]] = {}

    def is_active(self) -> bool:
        # Always active so RUA Studio serves as the fixed default main page.
        return True

    def frontend_metadata(self) -> base_plugin.FrontendMetadata:
        return base_plugin.FrontendMetadata(
            es_module_path="/index.js",
            tab_name="Studio",
            disable_reload=False,
        )

    def get_plugin_apps(self):
        return {
            "/index.js": self._serve_static("index.js", "text/javascript"),
            "/styles.css": self._serve_static("styles.css", "text/css"),
            "/logo.svg": self._serve_static("logo.svg", "image/svg+xml"),
            "/icon": self._serve_icon,
            "/runs": self._serve_runs,
            "/episode": self._serve_episode,
            "/media": self._serve_media,
        }

    @wrappers.Request.application
    def _serve_icon(self, request):
        raw_name = (request.args.get("name") or "").strip().lower()
        safe_name = "".join(ch for ch in raw_name if ch.isalnum() or ch in ("-", "_"))
        if not safe_name:
            raise errors.NotFoundError("icon")
        fpath = Path(__file__).with_name("static") / "icons" / f"{safe_name}.svg"
        if not fpath.is_file():
            raise errors.NotFoundError(safe_name)
        return http_util.Respond(request, fpath.read_bytes(), "image/svg+xml", expires=3600)

    def _serve_static(self, filename: str, content_type: str):
        @wrappers.Request.application
        def handler(request):
            static_dir = Path(__file__).with_name("static")
            fpath = static_dir / filename
            if not fpath.is_file():
                raise errors.NotFoundError(filename)
            data = fpath.read_bytes()
            return http_util.Respond(request, data, content_type, expires=0)

        return handler

    def _resolve_logdir_path(self) -> Path | None:
        if not self.logdir:
            return None
        p = Path(os.path.expanduser(self.logdir))
        if p.exists():
            return p.resolve()
        return None

    def _register_media_path(self, run_id: str, file_ref: str | None) -> str | None:
        """Register a local image/video path and return a plugin-relative `./media?...` URL."""
        if not file_ref:
            return None
        root = self._resolve_logdir_path()
        candidates: list[Path] = []
        raw_p = Path(file_ref)
        if raw_p.is_absolute():
            candidates.append(raw_p)
        if root is not None:
            if run_id and run_id != ".":
                candidates.append(root / run_id / file_ref)
            candidates.append(root / file_ref)

        resolved: Path | None = None
        for cand in candidates:
            try:
                rp = cand.resolve()
            except OSError:
                continue
            if rp.is_file() and rp.suffix.lower() in _ALLOWED_MEDIA_EXTS:
                resolved = rp
                break

        if resolved is None:
            return None

        token = hashlib.sha256(str(resolved).encode("utf-8")).hexdigest()[:24]
        with self._lock:
            self._media_registry[token] = str(resolved)
        return "./media?" + urlencode({"token": token})

    def _discover_raw_cleanrua_runs(self, existing_tb_runs: set[str]) -> dict[str, Path]:
        """Discover raw CleanRUA `trajectory.jsonl` folders under `logdir`."""
        root = self._resolve_logdir_path()
        if root is None:
            return {}

        discovered: dict[str, Path] = {}
        # Check root itself first
        if (root / "trajectory.jsonl").is_file():
            if "." not in existing_tb_runs:
                discovered["."] = root

        # Walk up to depth 5 to handle nested experiment layouts cleanly
        root_parts = len(root.parts)
        for cur_root, dirs, files in os.walk(root):
            cur_path = Path(cur_root)
            depth = len(cur_path.parts) - root_parts
            if depth > 5:
                dirs[:] = []
                continue
            # Prune heavy asset/source subdirectories
            dirs[:] = [
                d
                for d in dirs
                if d
                not in {
                    "images",
                    "videos",
                    "ruaboard_assets",
                    "source",
                    "source_final",
                    "bridge",
                    "bridges",
                    "__pycache__",
                    ".git",
                }
            ]
            if "trajectory.jsonl" in files and cur_path != root:
                rel_run = cur_path.relative_to(root).as_posix()
                if rel_run not in existing_tb_runs:
                    discovered[rel_run] = cur_path
        return discovered

    def _load_raw_episode(self, run_id: str, run_dir: Path) -> dict[str, Any] | None:
        traj_file = run_dir / "trajectory.jsonl"
        res_file = run_dir / "result.json"
        try:
            st = traj_file.stat()
            r_mtime = res_file.stat().st_mtime_ns if res_file.is_file() else 0
            sig = (st.st_mtime_ns, st.st_size, r_mtime)
        except OSError:
            return None
        key = str(run_dir)
        with self._lock:
            cached = self._raw_cache.get(key)
            if cached and cached[0] == sig:
                ep = json.loads(json.dumps(cached[1]))
            else:
                ep = None
        if ep is None:
            parsed = cleanrua_parser.parse_cleanrua_run(run_dir)
            if parsed is None:
                return None
            with self._lock:
                self._raw_cache[key] = (sig, parsed)
            ep = json.loads(json.dumps(parsed))
        return self._attach_media_urls(run_id, ep, source_type="cleanrua_jsonl")

    def _read_tb_tag_records(
        self, ctx, experiment_id: str, run_id: str, tags: list[str]
    ) -> dict[str, list[tuple[int, float, dict[str, Any]]]]:
        if not self.data_provider or not tags:
            return {}
        read_res = self.data_provider.read_tensors(
            ctx,
            experiment_id=experiment_id,
            plugin_name=metadata.PLUGIN_NAME,
            downsample=5000,
            run_tag_filter=provider.RunTagFilter(runs=[run_id], tags=tags),
        )
        tag_map = read_res.get(run_id, {})
        out: dict[str, list[tuple[int, float, dict[str, Any]]]] = {}
        for tag, datum_list in tag_map.items():
            records: list[tuple[int, float, dict[str, Any]]] = []
            for datum in datum_list:
                arr = datum.numpy
                raw_bytes = arr.item() if arr.ndim == 0 else arr.flat[0]
                if isinstance(raw_bytes, bytes):
                    raw_str = raw_bytes.decode("utf-8", errors="replace")
                else:
                    raw_str = str(raw_bytes)
                try:
                    payload = json.loads(raw_str)
                except json.JSONDecodeError:
                    continue
                records.append((int(datum.step), float(datum.wall_time), payload))
            records.sort(key=lambda x: (x[0], x[1]))
            out[tag] = records
        return out

    def _assemble_tb_episode(
        self, ctx, experiment_id: str, run_id: str, available_tags: list[str]
    ) -> dict[str, Any] | None:
        records = self._read_tb_tag_records(
            ctx, experiment_id, run_id, available_tags
        )
        if not records:
            return None

        meta: dict[str, Any] = {
            "run_name": run_id,
            "task": "unknown",
            "instruction": "",
            "algorithm": "rua",
            "paradigm": "direct",
            "model": "unknown",
            "reasoning_effort": None,
            "cameras": ["left_wrist", "egocentric", "right_wrist"],
            "camera_slots": ["left_wrist", "egocentric", "right_wrist"],
            "has_depth": False,
            "has_depth_images": False,
            "step_limit": 0,
            "requirements": [],
            "initial_poses": {},
            "hyperparameters": {},
        }
        for _, _, m in records.get(metadata.TAG_EPISODE_META, []):
            meta.update(m)

        videos: list[dict[str, Any]] = []
        for _, _, v in records.get(metadata.TAG_CAMERA_VIDEO, []):
            videos.append(dict(v))

        steps_by_idx: dict[int, dict[str, Any]] = {}

        def ensure_step(idx: int, wall_time: float) -> dict[str, Any]:
            if idx not in steps_by_idx:
                steps_by_idx[idx] = {
                    "step": idx,
                    "wall_time": wall_time,
                    "timing": {
                        "think_time_s": 0.0,
                        "exec_time_s": 0.0,
                        "total_time_s": 0.0,
                    },
                    "frames": {
                        "start_native_step": 0,
                        "end_native_step": 0,
                        "step_delta": 0,
                    },
                    "cameras": {"rgb": {}, "depth": {}},
                    "point_queries": [],
                    "llm": {},
                    "execution": {},
                    "arms": {},
                }
            else:
                steps_by_idx[idx]["wall_time"] = max(
                    steps_by_idx[idx]["wall_time"], wall_time
                )
            return steps_by_idx[idx]

        for step_idx, wt, payload in records.get(metadata.TAG_CAMERAS, []):
            s = ensure_step(step_idx, wt)
            rgb = payload.get("rgb") or {}
            depth = payload.get("depth") or {}
            s["cameras"]["rgb"].update(rgb)
            s["cameras"]["depth"].update(depth)
            if depth:
                meta["has_depth"] = True
                meta["has_depth_images"] = True
            if payload.get("point_queries"):
                s["point_queries"] = payload["point_queries"]
            if payload.get("depth_errors"):
                s["cameras"]["depth_errors"] = payload["depth_errors"]

        for step_idx, wt, payload in records.get(metadata.TAG_LLM_TURN, []):
            s = ensure_step(step_idx, wt)
            s["llm"].update(payload)
            if payload.get("model") and meta.get("model") in (None, "", "unknown"):
                meta["model"] = payload["model"]
            if payload.get("reasoning_effort") and not meta.get("reasoning_effort"):
                meta["reasoning_effort"] = payload["reasoning_effort"]
            if payload.get("think_time_s") is not None:
                s["timing"]["think_time_s"] = float(payload["think_time_s"])
            if payload.get("point_queries") and not s["point_queries"]:
                s["point_queries"] = payload["point_queries"]

        for step_idx, wt, payload in records.get(metadata.TAG_EXECUTION, []):
            s = ensure_step(step_idx, wt)
            arms = payload.pop("arms", None)
            frames = payload.pop("frames", None)
            pqs = payload.pop("point_queries", None)
            s["execution"].update(payload)
            if arms:
                s["arms"].update(arms)
            if frames:
                s["frames"].update(frames)
            if pqs:
                s["point_queries"] = pqs
            if payload.get("exec_time_s") is not None:
                s["timing"]["exec_time_s"] = float(payload["exec_time_s"])

        for step_idx, wt, payload in records.get(metadata.TAG_STEP_TIMING, []):
            s = ensure_step(step_idx, wt)
            s["timing"].update(payload)

        ordered_steps = [steps_by_idx[k] for k in sorted(steps_by_idx)]
        cum_think = 0.0
        cum_exec = 0.0
        prev_native = 0
        for s in ordered_steps:
            th = float(s["timing"].get("think_time_s") or 0.0)
            ex = float(s["timing"].get("exec_time_s") or 0.0)
            cum_think += th
            cum_exec += ex
            s["timing"]["think_time_s"] = round(th, 3)
            s["timing"]["exec_time_s"] = round(ex, 3)
            s["timing"]["total_time_s"] = round(th + ex, 3)
            s["timing"]["cum_think_s"] = round(cum_think, 3)
            s["timing"]["cum_exec_s"] = round(cum_exec, 3)

            fr = s["frames"]
            if not fr.get("end_native_step") and s["execution"].get("native_steps") is not None:
                ns = int(s["execution"]["native_steps"])
                fr["start_native_step"] = prev_native
                fr["end_native_step"] = ns
                fr["step_delta"] = max(0, ns - prev_native)
                prev_native = ns
            else:
                prev_native = int(fr.get("end_native_step") or prev_native)

        result_summary: dict[str, Any] = {
            "status": "running",
            "success": False,
            "score": 0.0,
            "stop_reason": "in_progress",
            "decisions": len(ordered_steps),
            "native_steps": prev_native,
            "step_limit": int(meta.get("step_limit") or 0),
            "model_s": round(cum_think, 2),
            "env_s": round(cum_exec, 2),
            "elapsed_s": round(cum_think + cum_exec, 2),
            "total_tokens": 0,
            "reasoning_tokens": 0,
            "tool_calls": {},
            "tool_errors": {},
            "depth_queries": sum(1 for s in ordered_steps if s.get("point_queries")),
            "total_reward": sum(
                float(s.get("execution", {}).get("reward") or 0.0)
                for s in ordered_steps
            ),
        }
        result_records = records.get(metadata.TAG_EPISODE_RESULT, [])
        for _, _, r in result_records:
            result_summary.update(r)
        if result_records:
            raw_st = str(result_summary.get("status") or "").strip().lower()
            if raw_st not in ("running", "success", "failure") or (
                raw_st == "running" and "status" not in result_records[-1][2]
            ):
                result_summary["status"] = (
                    "success" if bool(result_summary.get("success")) else "failure"
                )

        ep = {
            "meta": meta,
            "videos": videos,
            "steps": ordered_steps,
            "result": result_summary,
        }
        return self._attach_media_urls(run_id, ep, source_type="tfevents")

    def _attach_media_urls(
        self, run_id: str, ep: dict[str, Any], *, source_type: str
    ) -> dict[str, Any]:
        ep["run_id"] = run_id
        ep["source_type"] = source_type

        resolved_videos = []
        for v in ep.get("videos") or []:
            f_ref = v.get("path") or v.get("rel_path")
            url = self._register_media_path(run_id, f_ref)
            if url:
                resolved_videos.append({**v, "url": url})
        ep["videos"] = resolved_videos

        for s in ep.get("steps") or []:
            cams = s.get("cameras") or {}
            for kind in ("rgb", "depth"):
                cmap = cams.get(kind) or {}
                for slot, entry in list(cmap.items()):
                    if isinstance(entry, str):
                        entry = {"slot": slot, "path": entry}
                    f_ref = entry.get("path") or entry.get("rel_path")
                    url = self._register_media_path(run_id, f_ref)
                    if url:
                        cmap[slot] = {**entry, "url": url}
                    else:
                        cmap.pop(slot, None)
        return ep

    def _summarize_episode_for_listing(self, ep: dict[str, Any]) -> dict[str, Any]:
        meta = ep.get("meta") or {}
        res = ep.get("result") or {}
        steps = ep.get("steps") or []
        err_count = sum(
            1
            for s in steps
            if s.get("execution", {}).get("ok") is False
        )
        return {
            "run_id": ep["run_id"],
            "display_name": meta.get("display_name") or ep["run_id"],
            "source_type": ep.get("source_type", "tfevents"),
            "task": meta.get("task", "unknown"),
            "instruction": meta.get("instruction", ""),
            "algorithm": meta.get("algorithm", "rua"),
            "paradigm": meta.get("paradigm")
            or cleanrua_parser.infer_paradigm(str(meta.get("algorithm", ""))),
            "model": meta.get("model", "unknown"),
            "reasoning_effort": meta.get("reasoning_effort")
            or (meta.get("hyperparameters") or {}).get("reasoning_effort"),
            "status": res.get("status")
            or (
                "running"
                if res.get("stop_reason") == "in_progress"
                else ("success" if res.get("success") else "failure")
            ),
            "success": bool(res.get("success", False)),
            "score": float(res.get("score") or 0.0),
            "stop_reason": res.get("stop_reason", ""),
            "decisions": int(res.get("decisions") or len(steps)),
            "native_steps": int(res.get("native_steps") or 0),
            "step_limit": int(res.get("step_limit") or meta.get("step_limit") or 0),
            "model_s": float(res.get("model_s") or 0.0),
            "env_s": float(res.get("env_s") or 0.0),
            "elapsed_s": float(res.get("elapsed_s") or 0.0),
            "total_tokens": int(res.get("total_tokens") or 0),
            "has_depth": bool(meta.get("has_depth")),
            "has_depth_images": bool(meta.get("has_depth_images")),
            "has_video": bool(ep.get("videos")),
            "tool_error_steps": err_count,
        }

    @wrappers.Request.application
    def _serve_runs(self, request):
        ctx = plugin_util.context(request.environ)
        experiment = plugin_util.experiment_id(request.environ)

        tb_mapping = (
            self.data_provider.list_tensors(
                ctx, experiment_id=experiment, plugin_name=metadata.PLUGIN_NAME
            )
            if self.data_provider
            else {}
        )

        summaries: list[dict[str, Any]] = []
        for run_id, tag_dict in sorted(tb_mapping.items()):
            ep = self._assemble_tb_episode(
                ctx, experiment, run_id, list(tag_dict.keys())
            )
            if ep is not None:
                summaries.append(self._summarize_episode_for_listing(ep))

        raw_runs = self._discover_raw_cleanrua_runs(set(tb_mapping.keys()))
        for run_id, run_dir in sorted(raw_runs.items()):
            ep = self._load_raw_episode(run_id, run_dir)
            if ep is not None:
                summaries.append(self._summarize_episode_for_listing(ep))

        # Prioritize tfevents runs, then successful runs, then run_id
        summaries.sort(
            key=lambda r: (
                0 if r["source_type"] == "tfevents" else 1,
                0 if r["success"] else 1,
                r["run_id"],
            )
        )
        return http_util.Respond(
            request,
            {
                "logdir": self.logdir,
                "runs": summaries,
                "server_time": time.time(),
            },
            "application/json",
        )

    @wrappers.Request.application
    def _serve_episode(self, request):
        run_id = request.args.get("run")
        if not run_id:
            raise errors.InvalidArgumentError("Missing required `run` parameter.")

        ctx = plugin_util.context(request.environ)
        experiment = plugin_util.experiment_id(request.environ)

        tb_mapping = (
            self.data_provider.list_tensors(
                ctx, experiment_id=experiment, plugin_name=metadata.PLUGIN_NAME
            )
            if self.data_provider
            else {}
        )
        if run_id in tb_mapping:
            ep = self._assemble_tb_episode(
                ctx, experiment, run_id, list(tb_mapping[run_id].keys())
            )
            if ep is not None:
                return http_util.Respond(request, ep, "application/json")

        raw_runs = self._discover_raw_cleanrua_runs(set())
        if run_id in raw_runs:
            ep = self._load_raw_episode(run_id, raw_runs[run_id])
            if ep is not None:
                return http_util.Respond(request, ep, "application/json")

        raise errors.NotFoundError(f"RUA episode not found for run: {run_id}")

    @wrappers.Request.application
    def _serve_media(self, request):
        token = request.args.get("token", "")
        with self._lock:
            filepath = self._media_registry.get(token)
        if not filepath or not os.path.isfile(filepath):
            raise errors.NotFoundError("Media asset not found")

        mime, _ = mimetypes.guess_type(filepath)
        mime = mime or "application/octet-stream"
        resp = werkzeug.utils.send_file(
            filepath,
            request.environ,
            mimetype=mime,
            conditional=True,
            max_age=3600,
        )
        resp.headers["X-Content-Type-Options"] = "nosniff"
        resp.headers["Accept-Ranges"] = "bytes"
        return resp


class RUABoardPluginLoader(base_plugin.TBLoader):
    """TBLoader that configures RUABoard defaults and instantiates RUABoardPlugin."""

    def define_flags(self, parser):
        group = parser.add_argument_group("ruaboard")
        group.add_argument(
            "--ruaboard_default_title",
            default="RUABoard",
            help="Default browser window title when --window_title is unset.",
        )

    def fix_flags(self, flags):
        if not getattr(flags, "window_title", None):
            flags.window_title = getattr(
                flags, "ruaboard_default_title", "RUABoard"
            )

    def load(self, context):
        return RUABoardPlugin(context)
