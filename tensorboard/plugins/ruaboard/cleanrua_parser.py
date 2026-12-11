"""Parser and analyzer for CleanRUA trajectory directories.

Used both by:
1. `RUAWriter` / `ruaboard.importer` to convert CleanRUA runs into structured
   TensorBoard `tfevents` via `.add_xxx()` calls; and
2. `RUABoardPlugin` as a zero-config fallback when `--logdir` points directly
   at raw CleanRUA experiment folders containing `trajectory.jsonl`.
"""

from __future__ import annotations

import ast
import json
import re
from pathlib import Path
from typing import Any

CAMERA_SLOT_MAP = {
    "left_wrist": "left_wrist",
    "wrist_left": "left_wrist",
    "cam_left_wrist": "left_wrist",
    "left_hand": "left_wrist",
    "left": "left_wrist",
    "l_wrist": "left_wrist",
    "egocentric": "egocentric",
    "head": "egocentric",
    "ego": "egocentric",
    "front": "egocentric",
    "top": "egocentric",
    "overhead": "egocentric",
    "base": "egocentric",
    "main": "egocentric",
    "image": "egocentric",
    "rgb": "egocentric",
    "cam_high": "egocentric",
    "wrist": "left_wrist",
    "wrist_image": "left_wrist",
    "right_wrist": "right_wrist",
    "wrist_right": "right_wrist",
    "cam_right_wrist": "right_wrist",
    "right_hand": "right_wrist",
    "right": "right_wrist",
    "r_wrist": "right_wrist",
    "aux_1": "left_wrist",
    "aux1": "left_wrist",
    "auxiliary_1": "left_wrist",
    "auxiliary1": "left_wrist",
    "aux_2": "egocentric",
    "aux2": "egocentric",
    "auxiliary_2": "egocentric",
    "auxiliary2": "egocentric",
    "aux_3": "right_wrist",
    "aux3": "right_wrist",
    "auxiliary_3": "right_wrist",
    "auxiliary3": "right_wrist",
}


def canonical_camera_slot(name: str) -> str:
    key = name.strip().lower()
    if "." in key:
        key = key.rsplit(".", 1)[-1]
    if key in CAMERA_SLOT_MAP:
        return CAMERA_SLOT_MAP[key]
    if "left" in key:
        return "left_wrist"
    if "right" in key:
        return "right_wrist"
    if any(k in key for k in ("head", "ego", "front", "top", "high", "main", "cam0")):
        return "egocentric"
    return key


def infer_paradigm(algorithm: str) -> str:
    alg = (algorithm or "").lower()
    if alg.startswith("cap_delegate"):
        return "cap+delegate"
    if alg.startswith("cap"):
        return "cap"
    if alg.startswith("delegate"):
        return "delegate"
    if alg.startswith("monitor"):
        return "monitor"
    if alg.startswith("direct"):
        return "direct"
    return "rua"


_DEPTH_CALL_RE = re.compile(
    r"depth_points\(\s*['\"]([^'\"]+)['\"]\s*,\s*(\[\s*\[.*?\]\s*\])\s*\)",
    re.DOTALL,
)


def _extract_code_point_queries(
    code: str, stdout: str | None
) -> list[dict[str, Any]]:
    """Extract 2D->3D depth_points queries from CaP Python programs and stdout."""
    queries: list[dict[str, Any]] = []
    parsed_dicts: list[dict[str, Any]] = []
    if stdout:
        for line in stdout.splitlines():
            brace_idx = line.find("{")
            if brace_idx >= 0:
                snippet = line[brace_idx:].strip()
                label_prefix = line[:brace_idx].strip()
                try:
                    val = ast.literal_eval(snippet)
                    if isinstance(val, dict) and "pixels" in val:
                        if label_prefix:
                            val["_label_prefix"] = label_prefix
                        parsed_dicts.append(val)
                except Exception:
                    pass

    if parsed_dicts:
        for d in parsed_dicts:
            cam = str(d.get("camera", "head"))
            slot = canonical_camera_slot(cam)
            pixels = d.get("pixels") or []
            depths = d.get("depth_m") or []
            xyzs = d.get("points_xyz") or []
            valids = d.get("valid") or []
            prefix = d.get("_label_prefix", "")
            img_size = d.get("image_size") or [640, 480]
            for idx, px in enumerate(pixels):
                if not isinstance(px, (list, tuple)) or len(px) < 2:
                    continue
                queries.append(
                    {
                        "camera": cam,
                        "slot": slot,
                        "u": float(px[0]),
                        "v": float(px[1]),
                        "image_size": list(img_size),
                        "label": f"{prefix}#{idx + 1}" if prefix else f"p{idx + 1}",
                        "depth_m": depths[idx] if idx < len(depths) else None,
                        "xyz": xyzs[idx] if idx < len(xyzs) else None,
                        "valid": bool(valids[idx]) if idx < len(valids) else True,
                        "source": str(d.get("source", "depth")),
                    }
                )
        return queries

    for match in _DEPTH_CALL_RE.finditer(code or ""):
        cam = match.group(1)
        slot = canonical_camera_slot(cam)
        try:
            pts = ast.literal_eval(match.group(2))
            if isinstance(pts, list):
                for idx, px in enumerate(pts):
                    if isinstance(px, (list, tuple)) and len(px) >= 2:
                        queries.append(
                            {
                                "camera": cam,
                                "slot": slot,
                                "u": float(px[0]),
                                "v": float(px[1]),
                                "image_size": [640, 480],
                                "label": f"p{idx + 1}",
                                "source": "depth_query",
                            }
                        )
        except Exception:
            pass
    return queries


def _summarize_intent(
    action_name: str, args_obj: dict[str, Any]
) -> str:
    """Build a concise human-readable intent summary when raw CoT is absent."""
    if action_name == "run_code":
        code = str(args_obj.get("code") or "").strip()
        parts: list[str] = []
        if "depth_points" in code:
            parts.append("Sample RGB-aligned metric depth points")
        move_calls = len(re.findall(r"\b(robot\.move|go\()", code))
        if move_calls:
            arms_used = [
                a for a in ("left", "right") if f"'{a}'" in code or f'"{a}"' in code
            ]
            arm_str = "+".join(arms_used) if arms_used else "robot"
            parts.append(
                f"Execute {move_calls} scripted motion stage(s) on {arm_str} arm"
            )
        if "np.linalg" in code:
            parts.append("Compute multi-view geometric projection in Python")
        if "robot.state()" in code and not parts:
            parts.append("Inspect current joint & gripper state")
        return " · ".join(parts) if parts else "Execute Python control program"

    if action_name == "move":
        targets = args_obj.get("targets") or []
        profile = args_obj.get("profile", "standard")
        descs = []
        for t in targets:
            arm = t.get("arm", "?")
            pose = t.get("pose") or []
            xyz = (
                f"[{pose[0]:.3f}, {pose[1]:.3f}, {pose[2]:.3f}]"
                if len(pose) >= 3
                else "pose"
            )
            grip = t.get("gripper")
            g_str = (
                ""
                if grip is None
                else ("open" if float(grip) >= 0.5 else "close")
            )
            descs.append(
                f"{arm} → {xyz}" + (f" (gripper {g_str})" if g_str else "")
            )
        return f"Direct IK move ({profile}): " + "; ".join(descs)

    if action_name == "move_eef":
        kps = args_obj.get("keyposes") or []
        return f"Execute {len(kps)}-stage end-effector keypose trajectory"

    if action_name == "query_points":
        pts = args_obj.get("points") or []
        return f"Triangulate {len(pts)} 2D pixel landmarks into 3D workspace coordinates"

    if action_name == "finish":
        return "Declare task requirements satisfied and finish episode"

    return f"Invoke `{action_name}` tool"


def _read_bridge_trace(run_dir: Path, decision: int) -> dict[str, Any]:
    """Read optional session-bridge actor trace if present alongside `runs/`."""
    # Common layouts: <episode_dir>/runs/<run_name> and <episode_dir>/bridge/<001>/actor_trace.json
    candidates = [
        run_dir.parent.parent / "bridge" / f"{decision:03d}" / "actor_trace.json",
        run_dir.parent / "bridges" / f"{decision:03d}" / "actor_trace.json",
    ]
    for path in candidates:
        if not path.is_file():
            continue
        try:
            data = json.loads(path.read_text(encoding="utf-8"))
            turns = data.get("turns") or []
            if not turns:
                continue
            items = turns[0].get("items") or []
            viewed_images = sum(1 for it in items if it.get("type") == "imageView")
            reasoning_summaries: list[str] = []
            commentary: list[str] = []
            for it in items:
                if it.get("type") == "reasoning":
                    for s in it.get("summary") or []:
                        txt = s.get("text") if isinstance(s, dict) else str(s)
                        if txt:
                            reasoning_summaries.append(txt)
                elif (
                    it.get("type") == "agentMessage"
                    and it.get("phase") == "commentary"
                    and it.get("text")
                ):
                    commentary.append(str(it["text"]))
            return {
                "duration_ms": turns[0].get("durationMs"),
                "viewed_images": viewed_images,
                "reasoning_text": "\n".join(reasoning_summaries).strip() or None,
                "commentary": "\n".join(commentary).strip() or None,
            }
        except Exception:
            continue
    return {}


def parse_cleanrua_run(run_dir: str | Path) -> dict[str, Any] | None:
    """Parse a CleanRUA run directory into RUABoard's normalized episode dict."""
    run_path = Path(run_dir).resolve()
    traj_path = run_path / "trajectory.jsonl"
    if not traj_path.is_file():
        return None

    events: list[dict[str, Any]] = []
    with traj_path.open("r", encoding="utf-8") as f:
        for line in f:
            line = line.strip()
            if not line:
                continue
            try:
                events.append(json.loads(line))
            except json.JSONDecodeError:
                continue

    if not events:
        return None

    result_json: dict[str, Any] = {}
    result_file = run_path / "result.json"
    if result_file.is_file():
        try:
            result_json = json.loads(result_file.read_text(encoding="utf-8"))
        except Exception:
            pass

    reset_ev: dict[str, Any] = {}
    actions_by_dec: dict[int, dict[str, Any]] = {}
    steps_by_dec: dict[int, dict[str, Any]] = {}
    depth_errs_by_dec: dict[int, Any] = {}
    result_ev: dict[str, Any] = dict(result_json)
    has_result: bool = bool(result_json)

    for ev in events:
        etype = ev.get("event")
        if etype == "reset":
            reset_ev = ev
        elif etype == "action":
            dec = int(ev.get("decision", 0))
            if dec > 0:
                actions_by_dec[dec] = ev
        elif etype == "step":
            dec = int(ev.get("decision", 0))
            if dec > 0:
                steps_by_dec[dec] = ev
        elif etype == "depth_errors":
            dec = int(ev.get("decision", 0))
            if dec > 0:
                depth_errs_by_dec[dec] = ev.get("errors")
        elif etype == "result":
            result_ev = {**result_ev, **ev}
            has_result = True

    args = reset_ev.get("args") or {}
    info = reset_ev.get("info") or {}
    algorithm = (
        result_ev.get("algorithm")
        or args.get("exp_name")
        or (run_path.name.split("__")[1] if "__" in run_path.name else "cleanrua")
    )
    task = (
        result_ev.get("task")
        or args.get("task")
        or (run_path.name.split("__")[0] if "__" in run_path.name else "task")
    )
    model = (
        result_ev.get("model")
        or reset_ev.get("model")
        or "unknown-model"
    )
    raw_cameras = list(args.get("cameras") or ["head", "left_wrist", "right_wrist"])
    step_limit = int(result_ev.get("step_limit") or info.get("step_limit") or 0)

    # Parse initial poses if embedded in task text
    initial_poses: dict[str, Any] = {}
    task_text = str(reset_ev.get("task") or "")
    pose_marker = "Initial grasp-site poses:"
    if pose_marker in task_text:
        try:
            initial_poses = json.loads(
                task_text.split(pose_marker, 1)[1].strip().splitlines()[0]
            )
        except Exception:
            pass

    images_dir = run_path / "images"
    videos_dir = run_path / "videos"
    has_any_depth_img = False
    if images_dir.is_dir():
        has_any_depth_img = any(images_dir.glob("*_depth.png"))

    videos: list[dict[str, Any]] = []
    if videos_dir.is_dir():
        for mp4 in sorted(videos_dir.glob("*.mp4")):
            tiled_slots = [canonical_camera_slot(c) for c in raw_cameras]
            videos.append(
                {
                    "camera": "tiled",
                    "slot": "tiled",
                    "path": str(mp4),
                    "rel_path": str(mp4.relative_to(run_path)),
                    "fps": 25.0,
                    "tiled_cameras": raw_cameras,
                    "tiled_slots": tiled_slots,
                }
            )

    all_decisions = sorted(set(actions_by_dec) | set(steps_by_dec))
    prev_time = float(reset_ev.get("time") or 0.0)
    prev_native_steps = 0

    parsed_steps: list[dict[str, Any]] = []
    cum_think = 0.0
    cum_exec = 0.0

    for dec in all_decisions:
        act_ev = actions_by_dec.get(dec, {})
        stp_ev = steps_by_dec.get(dec, {})

        t_act = float(act_ev.get("time") or prev_time)
        t_stp = float(stp_ev.get("time") or t_act)
        think_s = max(0.0, t_act - prev_time) if prev_time > 0 else 0.0
        exec_s = max(0.0, t_stp - t_act) if t_act > 0 and stp_ev else 0.0
        prev_time = t_stp if t_stp > 0 else t_act
        cum_think += think_s
        cum_exec += exec_s

        # Camera frames & optional depth frames for this decision
        rgb_map: dict[str, dict[str, Any]] = {}
        depth_map: dict[str, dict[str, Any]] = {}
        if images_dir.is_dir():
            for cam in raw_cameras:
                slot = canonical_camera_slot(cam)
                rgb_file = images_dir / f"{dec:03d}_{cam}.png"
                if rgb_file.is_file():
                    rgb_map[slot] = {
                        "camera": cam,
                        "slot": slot,
                        "path": str(rgb_file),
                        "rel_path": str(rgb_file.relative_to(run_path)),
                    }
                depth_file = images_dir / f"{dec:03d}_{cam}_depth.png"
                if depth_file.is_file():
                    depth_map[slot] = {
                        "camera": cam,
                        "slot": slot,
                        "path": str(depth_file),
                        "rel_path": str(depth_file.relative_to(run_path)),
                    }

        # Message, tool call, and reasoning
        msg = act_ev.get("message") or {}
        tool_calls = msg.get("tool_calls") or []
        action_obj = stp_ev.get("action") or {}
        if tool_calls:
            fn = tool_calls[0].get("function") or {}
            action_name = fn.get("name") or action_obj.get("name") or "action"
            raw_args = fn.get("arguments") or action_obj.get("arguments") or "{}"
        else:
            action_name = action_obj.get("name") or "action"
            raw_args = action_obj.get("arguments") or "{}"

        if isinstance(raw_args, str):
            try:
                args_dict = json.loads(raw_args)
            except Exception:
                args_dict = {"raw": raw_args}
        elif isinstance(raw_args, dict):
            args_dict = raw_args
        else:
            args_dict = {"value": raw_args}

        feedback = stp_ev.get("feedback") or {}
        if isinstance(feedback, str):
            try:
                feedback = json.loads(feedback)
            except Exception:
                feedback = {"output": feedback}

        bridge_info = _read_bridge_trace(run_path, dec)

        # Extract reasoning from all available structured fields
        explicit_reasoning_parts: list[str] = []
        for field in ("reasoning_content", "reasoning", "thought"):
            val = msg.get(field)
            if isinstance(val, str) and val.strip():
                explicit_reasoning_parts.append(val.strip())
        content_text = msg.get("content")
        if isinstance(content_text, str) and content_text.strip():
            explicit_reasoning_parts.append(content_text.strip())
        arg_note = args_dict.get("note") or args_dict.get("thought") or args_dict.get("reasoning")
        if isinstance(arg_note, str) and arg_note.strip():
            explicit_reasoning_parts.append(arg_note.strip())
        if bridge_info.get("reasoning_text"):
            explicit_reasoning_parts.append(bridge_info["reasoning_text"])

        reasoning_text = "\n\n".join(explicit_reasoning_parts).strip() or None
        intent_summary = _summarize_intent(action_name, args_dict)

        # Extract 2D->3D pixel queries if present
        point_queries: list[dict[str, Any]] = []
        if action_name == "query_points":
            req_pts = args_dict.get("points") or []
            fb_pts = feedback.get("points") or []
            fb_by_label = {
                p.get("label"): p for p in fb_pts if isinstance(p, dict) and p.get("label")
            }
            for idx, pt in enumerate(req_pts):
                if not isinstance(pt, dict):
                    continue
                cam = str(pt.get("camera", "head"))
                slot = canonical_camera_slot(cam)
                lbl = pt.get("label") or f"p{idx + 1}"
                matched = fb_by_label.get(lbl) or (fb_pts[idx] if idx < len(fb_pts) else {})
                point_queries.append(
                    {
                        "camera": cam,
                        "slot": slot,
                        "u": float(pt.get("u", 0)),
                        "v": float(pt.get("v", 0)),
                        "image_size": [640, 480],
                        "label": lbl,
                        "xyz": matched.get("xyz"),
                        "confidence": matched.get("confidence"),
                        "source": matched.get("source", "triangulation"),
                    }
                )
        elif action_name == "run_code":
            point_queries = _extract_code_point_queries(
                str(args_dict.get("code") or ""),
                feedback.get("output"),
            )

        native_steps = int(
            stp_ev.get("native_steps")
            if stp_ev.get("native_steps") is not None
            else prev_native_steps + int(feedback.get("steps") or 0)
        )
        step_delta = max(0, native_steps - prev_native_steps)
        start_native_step = prev_native_steps
        prev_native_steps = native_steps

        usage = act_ev.get("usage") or {}
        total_tokens = int(act_ev.get("total_tokens") or usage.get("total_tokens") or 0)

        # Compact arm telemetry
        arms_raw = stp_ev.get("arms") or {}
        arms_clean: dict[str, Any] = {}
        errors_map = feedback.get("errors") or {}
        for arm_name, arm_state in arms_raw.items():
            if not isinstance(arm_state, dict):
                continue
            pose = arm_state.get("pose") or arm_state.get("ee_pose") or []
            err = errors_map.get(arm_name) or []
            arms_clean[arm_name] = {
                "pose": [round(float(x), 4) for x in pose[:6]],
                "gripper": round(float(arm_state.get("gripper", 1.0)), 4),
                "gripper_command": round(float(arm_state.get("gripper_command", 1.0)), 4),
                "pos_error_m": round(float(err[0]), 5) if len(err) >= 1 else None,
                "rot_error_rad": round(float(err[1]), 5) if len(err) >= 2 else None,
            }

        parsed_steps.append(
            {
                "step": dec,
                "wall_time": t_stp or t_act,
                "timing": {
                    "think_time_s": round(think_s, 3),
                    "exec_time_s": round(exec_s, 3),
                    "total_time_s": round(think_s + exec_s, 3),
                    "cum_think_s": round(cum_think, 3),
                    "cum_exec_s": round(cum_exec, 3),
                },
                "frames": {
                    "start_native_step": start_native_step,
                    "end_native_step": native_steps,
                    "step_delta": step_delta,
                },
                "cameras": {
                    "rgb": rgb_map,
                    "depth": depth_map,
                    "depth_errors": depth_errs_by_dec.get(dec),
                },
                "point_queries": point_queries,
                "llm": {
                    "model": model,
                    "reasoning": reasoning_text,
                    "intent_summary": intent_summary,
                    "content": content_text if isinstance(content_text, str) else None,
                    "action_name": action_name,
                    "action_args": args_dict,
                    "code": args_dict.get("code") if action_name == "run_code" else None,
                    "usage": {
                        "total_tokens": int(usage.get("total_tokens") or 0),
                        "prompt_tokens": int(usage.get("prompt_tokens") or 0),
                        "completion_tokens": int(usage.get("completion_tokens") or 0),
                        "cached_tokens": int(usage.get("cached_tokens") or 0),
                        "reasoning_tokens": int(usage.get("reasoning_tokens") or 0),
                        "cumulative_tokens": total_tokens,
                    },
                    "bridge": bridge_info or None,
                },
                "execution": {
                    "tool_name": feedback.get("tool") or action_name,
                    "ok": bool(feedback.get("ok", True)) if stp_ev else None,
                    "steps": int(feedback.get("steps") or step_delta),
                    "native_steps": native_steps,
                    "stop_reason": feedback.get("stop_reason"),
                    "targets_reached": feedback.get("targets_reached"),
                    "output": feedback.get("output"),
                    "error": feedback.get("error"),
                    "errors": feedback.get("errors"),
                    "keypose_log": feedback.get("keypose_log"),
                    "grippers": feedback.get("grippers"),
                    "reward": float(stp_ev.get("reward") or 0.0),
                    "terminated": bool(stp_ev.get("terminated", False)),
                    "truncated": bool(stp_ev.get("truncated", False)),
                },
                "arms": arms_clean,
            }
        )

    total_think = round(
        float(result_ev.get("model_s") or cum_think), 2
    )
    total_exec = round(
        float(result_ev.get("env_s") or cum_exec), 2
    )
    elapsed_s = round(
        float(result_ev.get("elapsed_s") or (cum_think + cum_exec)), 2
    )

    raw_effort = (
        result_ev.get("reasoning_effort")
        or args.get("reasoning_effort")
        or reset_ev.get("reasoning_effort")
    )
    if not raw_effort:
        if args.get("enable_thinking") is False:
            raw_effort = "none"
        elif str(model).strip().lower() == "codex-session":
            raw_effort = "high"

    meta = {
        "run_dir": str(run_path),
        "run_name": run_path.name,
        "task": task,
        "instruction": info.get("instruction") or task_text.splitlines()[0] if task_text else task,
        "task_prompt": task_text,
        "requirements": info.get("requirements") or [],
        "initial_poses": initial_poses,
        "algorithm": algorithm,
        "paradigm": infer_paradigm(str(algorithm)),
        "model": model,
        "reasoning_effort": str(raw_effort).strip() if raw_effort else None,
        "commit": result_ev.get("commit") or reset_ev.get("commit"),
        "cameras": raw_cameras,
        "camera_slots": [canonical_camera_slot(c) for c in raw_cameras],
        "has_depth": bool(
            has_any_depth_img
            or args.get("depth_images")
            or result_ev.get("depth_source") == "sim"
        ),
        "has_depth_images": has_any_depth_img,
        "depth_source": result_ev.get("depth_source") or args.get("depth_source"),
        "step_limit": step_limit,
        "hyperparameters": args,
    }

    is_success = bool(result_ev.get("success", False))
    raw_status = str(result_ev.get("status") or "").strip().lower()
    if raw_status in ("running", "success", "failure"):
        ep_status = raw_status
    elif not has_result:
        last_exec = parsed_steps[-1]["execution"] if parsed_steps else {}
        if last_exec.get("terminated") or last_exec.get("truncated"):
            ep_status = "success" if float(last_exec.get("reward") or 0.0) > 0 else "failure"
        else:
            ep_status = "running"
    else:
        ep_status = "success" if is_success else "failure"

    result_summary = {
        "status": ep_status,
        "success": is_success,
        "score": float(result_ev.get("score") or 0.0),
        "stop_reason": result_ev.get("stop_reason")
        or ("in_progress" if ep_status == "running" else "completed"),
        "model_error_detail": result_ev.get("model_error_detail"),
        "decisions": int(result_ev.get("decisions") or len(parsed_steps)),
        "native_steps": int(result_ev.get("native_steps") or prev_native_steps),
        "step_limit": step_limit,
        "model_s": total_think,
        "env_s": total_exec,
        "elapsed_s": elapsed_s,
        "total_tokens": int(result_ev.get("total_tokens") or 0),
        "prompt_tokens": int(result_ev.get("prompt_tokens") or 0),
        "completion_tokens": int(result_ev.get("completion_tokens") or 0),
        "cached_tokens": int(result_ev.get("cached_tokens") or 0),
        "reasoning_tokens": int(result_ev.get("reasoning_tokens") or 0),
        "tool_calls": result_ev.get("tool_calls") or {},
        "tool_errors": result_ev.get("tool_errors") or {},
        "depth_queries": int(
            result_ev.get("depth_queries")
            or result_ev.get("point_queries")
            or 0
        ),
        "total_reward": float(result_ev.get("total_reward") or 0.0),
    }

    return {
        "meta": meta,
        "videos": videos,
        "steps": parsed_steps,
        "result": result_summary,
    }
