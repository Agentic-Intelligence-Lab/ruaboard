"""Universal zero-boilerplate parsers for `RUAWriter.add_rua_step()`.

Turns arbitrary real-world & simulation objects into RUABoard's normalized step
schema without forcing users to manually unpack SDK responses or Gym dicts:

- `parse_observation`: single image, list of images, flat `{cam: img}` dicts,
  LeRobot `observation.images.*` dicts, or nested CleanRUA/Gym `{"cameras": ...}`.
- `parse_model_response`: OpenAI ChatCompletion / Responses API objects & dicts,
  Anthropic Message objects & dicts, Google Gemini GenerateContentResponse,
  LiteLLM / vLLM / DeepSeek / Qwen (`reasoning_content` & `<think>...</think>`),
  LangChain AIMessage, raw assistant message dicts, or plain Markdown strings
  with fenced ```python ... ``` / ```json ... ``` blocks.
- `parse_execution`: JSON feedback strings, dicts, stdout strings, Exceptions,
  `subprocess.CompletedProcess`, booleans, or full Gym `env.step()` 4/5-tuples.
"""

from __future__ import annotations

from dataclasses import dataclass, field
import io
import json
from pathlib import Path
import re
import subprocess
from typing import Any

import numpy as np
from PIL import Image


_THINK_TAG_RE = re.compile(r"<think>(.*?)</think>", re.DOTALL | re.IGNORECASE)
_FENCED_BLOCK_RE = re.compile(
    r"```([A-Za-z0-9_+-]*)\s*\n(.*?)```", re.DOTALL
)


def _to_plain(obj: Any, _depth: int = 0) -> Any:
    """Convert SDK Pydantic / dataclass / custom objects into plain dicts."""
    if _depth > 6 or obj is None or isinstance(obj, (str, int, float, bool, bytes)):
        return obj
    if isinstance(obj, dict):
        return {str(k): _to_plain(v, _depth + 1) for k, v in obj.items()}
    if isinstance(obj, (list, tuple)):
        return [_to_plain(v, _depth + 1) for v in obj]
    for method_name in ("model_dump", "to_dict", "dict"):
        fn = getattr(obj, method_name, None)
        if callable(fn):
            try:
                return _to_plain(fn(), _depth + 1)
            except TypeError:
                try:
                    return _to_plain(fn(mode="python"), _depth + 1)
                except Exception:
                    pass
            except Exception:
                pass
    if hasattr(obj, "__dict__"):
        try:
            return {
                str(k): _to_plain(v, _depth + 1)
                for k, v in vars(obj).items()
                if not str(k).startswith("_")
            }
        except Exception:
            pass
    return obj


def is_image_like(val: Any) -> bool:
    """Return True if `val` looks like an image array/tensor, PIL Image, bytes, or image path."""
    if val is None or isinstance(val, (bool, int, float)):
        return False
    if isinstance(val, Image.Image):
        return True
    if isinstance(val, (bytes, bytearray)):
        # PNG or JPEG magic header
        return val[:4] == b"\x89PNG" or val[:2] == b"\xff\xd8"
    if isinstance(val, Path):
        return val.suffix.lower() in {".png", ".jpg", ".jpeg", ".webp", ".bmp"}
    if isinstance(val, str):
        s = val.strip()
        if not s or len(s) > 1024 or "\n" in s:
            return False
        low = s.lower()
        return low.endswith((".png", ".jpg", ".jpeg", ".webp", ".bmp"))
    if hasattr(val, "detach"):
        shape = tuple(getattr(val, "shape", ()))
        return len(shape) in (2, 3) and min(shape) >= 1
    if isinstance(val, np.ndarray):
        return val.ndim in (2, 3) and val.size > 16
    return False


def decode_image_bytes_if_needed(val: Any) -> Any:
    if isinstance(val, (bytes, bytearray)) and is_image_like(val):
        return Image.open(io.BytesIO(val)).convert("RGB")
    return val


# ======================================================================
# 1. OBSERVATION PARSER
# ======================================================================


@dataclass
class ParsedObservation:
    rgb: dict[str, Any] = field(default_factory=dict)
    depth: dict[str, Any] = field(default_factory=dict)
    arms: dict[str, Any] | None = None
    fps: float | None = None
    frame_index: int | None = None
    point_queries: list[dict[str, Any]] | None = None


def parse_observation(observation: Any) -> ParsedObservation:
    """Extract multi-camera RGB, optional depth, arm state, and FPS from any observation."""
    out = ParsedObservation()
    if observation is None:
        return out

    if is_image_like(observation):
        out.rgb["egocentric"] = decode_image_bytes_if_needed(observation)
        return out

    if isinstance(observation, (list, tuple)):
        imgs = [decode_image_bytes_if_needed(x) for x in observation if is_image_like(x)]
        if len(imgs) == 1:
            out.rgb["egocentric"] = imgs[0]
        elif len(imgs) == 2:
            out.rgb["left_wrist"], out.rgb["right_wrist"] = imgs[0], imgs[1]
        elif len(imgs) >= 3:
            out.rgb["left_wrist"], out.rgb["egocentric"], out.rgb["right_wrist"] = (
                imgs[0],
                imgs[1],
                imgs[2],
            )
            aux_slots = ("left_wrist", "egocentric", "right_wrist")
            for idx, extra_img in enumerate(imgs[3:6]):
                out.depth[aux_slots[idx]] = extra_img
        return out

    if not isinstance(observation, dict):
        return out

    if isinstance(observation.get("arms"), dict):
        out.arms = observation["arms"]
    for fps_key in ("fps", "camera_fps", "control_fps"):
        if isinstance(observation.get(fps_key), (int, float)):
            out.fps = float(observation[fps_key])
            break
    for frame_key in ("frame_index", "frame_id", "frames", "native_steps"):
        if isinstance(observation.get(frame_key), (int, np.integer)):
            out.frame_index = int(observation[frame_key])
            break
    if isinstance(observation.get("point_queries"), list):
        out.point_queries = observation["point_queries"]

    # Case A: nested `cameras` dict (CleanRUA / RoboDojo / Franka)
    cams = observation.get("cameras")
    if isinstance(cams, dict):
        for cam_name, cam_val in cams.items():
            if isinstance(cam_val, dict):
                for rgb_k in ("rgb", "image", "color"):
                    if is_image_like(cam_val.get(rgb_k)):
                        out.rgb[str(cam_name)] = decode_image_bytes_if_needed(cam_val[rgb_k])
                        break
                if is_image_like(cam_val.get("depth")):
                    out.depth[str(cam_name)] = decode_image_bytes_if_needed(cam_val["depth"])
            elif is_image_like(cam_val):
                out.rgb[str(cam_name)] = decode_image_bytes_if_needed(cam_val)

    # Case B: explicit `rgb` / `depth` / `images` / `pixels` sub-dicts or single images
    for container_key in ("rgb", "images", "pixels"):
        sub = observation.get(container_key)
        if isinstance(sub, dict):
            for k, v in sub.items():
                if is_image_like(v):
                    out.rgb.setdefault(str(k), decode_image_bytes_if_needed(v))
        elif is_image_like(sub):
            out.rgb.setdefault("egocentric", decode_image_bytes_if_needed(sub))

    for aux_key in ("aux", "auxiliary", "depth"):
        sub_aux = observation.get(aux_key)
        if isinstance(sub_aux, dict):
            aux_slots = ("left_wrist", "egocentric", "right_wrist")
            idx = 0
            for k, v in sub_aux.items():
                if is_image_like(v):
                    k_str = str(k)
                    low_k = k_str.lower()
                    if any(tok in low_k for tok in ("left", "right", "ego", "head", "front", "top", "aux")):
                        out.depth.setdefault(k_str, decode_image_bytes_if_needed(v))
                    elif idx < 3:
                        out.depth.setdefault(aux_slots[idx], decode_image_bytes_if_needed(v))
                    idx += 1
        elif isinstance(sub_aux, (list, tuple)):
            aux_slots = ("left_wrist", "egocentric", "right_wrist")
            for idx, v in enumerate(sub_aux[:3]):
                if is_image_like(v):
                    out.depth.setdefault(aux_slots[idx], decode_image_bytes_if_needed(v))
        elif is_image_like(sub_aux):
            out.depth.setdefault("egocentric", decode_image_bytes_if_needed(sub_aux))

    # Case C: flat `{cam_name: img}` or LeRobot `observation.images.cam_high`
    if not out.rgb:
        for k, v in observation.items():
            if k in ("depth", "aux", "auxiliary", "arms", "feedback", "info"):
                continue
            if is_image_like(v):
                key_str = str(k)
                if "depth" in key_str.lower():
                    cam_k = re.sub(r"[._-]?depth$", "", key_str, flags=re.IGNORECASE) or "egocentric"
                    out.depth[cam_k] = decode_image_bytes_if_needed(v)
                else:
                    out.rgb[key_str] = decode_image_bytes_if_needed(v)

    return out


# ======================================================================
# 2. MODEL RESPONSE PARSER
# ======================================================================


@dataclass
class ParsedModelResponse:
    model: str | None = None
    reasoning_effort: str | None = None
    reasoning: str | None = None
    content: str | None = None
    action_name: str = "action"
    action_args: dict[str, Any] = field(default_factory=dict)
    code: str | None = None
    usage: dict[str, int] = field(default_factory=dict)
    think_time_s: float | None = None
    response_length_chars: int = 0
    reasoning_length_chars: int = 0
    action_length_chars: int = 0
    code_lines: int = 0


def _parse_json_args(raw_args: Any) -> dict[str, Any]:
    if raw_args is None:
        return {}
    if isinstance(raw_args, dict):
        return dict(raw_args)
    if isinstance(raw_args, str):
        s = raw_args.strip()
        if not s:
            return {}
        try:
            val = json.loads(s)
            return val if isinstance(val, dict) else {"value": val}
        except Exception:
            return {"raw": raw_args}
    return {"value": raw_args}


def _normalize_usage(raw_usage: Any) -> dict[str, int]:
    if not isinstance(raw_usage, dict):
        return {}
    prompt_tok = int(
        raw_usage.get("prompt_tokens")
        or raw_usage.get("input_tokens")
        or raw_usage.get("prompt_token_count")
        or raw_usage.get("promptTokenCount")
        or 0
    )
    comp_tok = int(
        raw_usage.get("completion_tokens")
        or raw_usage.get("output_tokens")
        or raw_usage.get("candidates_token_count")
        or raw_usage.get("candidatesTokenCount")
        or 0
    )
    prompt_details = raw_usage.get("prompt_tokens_details") or raw_usage.get("input_tokens_details") or {}
    comp_details = raw_usage.get("completion_tokens_details") or raw_usage.get("output_tokens_details") or {}
    cached_tok = int(
        raw_usage.get("cached_tokens")
        or raw_usage.get("cache_read_input_tokens")
        or (prompt_details.get("cached_tokens") if isinstance(prompt_details, dict) else 0)
        or 0
    )
    reason_tok = int(
        raw_usage.get("reasoning_tokens")
        or raw_usage.get("thoughts_token_count")
        or raw_usage.get("thoughtsTokenCount")
        or (comp_details.get("reasoning_tokens") if isinstance(comp_details, dict) else 0)
        or 0
    )
    tot_tok = int(
        raw_usage.get("total_tokens")
        or raw_usage.get("total_token_count")
        or raw_usage.get("totalTokenCount")
        or (prompt_tok + comp_tok)
    )
    out: dict[str, int] = {}
    if tot_tok > 0:
        out["total_tokens"] = tot_tok
    if prompt_tok > 0:
        out["prompt_tokens"] = prompt_tok
    if comp_tok > 0:
        out["completion_tokens"] = comp_tok
    if cached_tok > 0:
        out["cached_tokens"] = cached_tok
    if reason_tok > 0:
        out["reasoning_tokens"] = reason_tok
    if raw_usage.get("cumulative_tokens"):
        out["cumulative_tokens"] = int(raw_usage["cumulative_tokens"])
    return out


def _split_think_and_fenced_code(
    text: str,
) -> tuple[list[str], str | None, str | None, dict[str, Any] | None]:
    """Extract `<think>` blocks and fenced ```python``` / ```json``` from prose."""
    think_parts: list[str] = []

    def _collect_think(match: re.Match[str]) -> str:
        inner = match.group(1).strip()
        if inner:
            think_parts.append(inner)
        return ""

    cleaned = _THINK_TAG_RE.sub(_collect_think, text).strip()

    extracted_action: str | None = None
    extracted_args: dict[str, Any] | None = None
    prose_without_code = cleaned

    blocks = list(_FENCED_BLOCK_RE.finditer(cleaned))
    for b in blocks:
        lang = (b.group(1) or "").strip().lower()
        body = b.group(2).strip()
        if not body:
            continue
        if lang in ("python", "py"):
            extracted_action = "run_code"
            extracted_args = {"code": body}
            prose_without_code = (cleaned[: b.start()] + "\n" + cleaned[b.end() :]).strip()
            break
        if lang == "json":
            try:
                parsed = json.loads(body)
                if isinstance(parsed, dict):
                    if "name" in parsed and ("arguments" in parsed or "args" in parsed):
                        extracted_action = str(parsed["name"])
                        extracted_args = _parse_json_args(
                            parsed.get("arguments") if "arguments" in parsed else parsed.get("args")
                        )
                    elif "code" in parsed and isinstance(parsed["code"], str):
                        extracted_action = "run_code"
                        extracted_args = parsed
                    else:
                        extracted_action = str(parsed.get("action") or parsed.get("tool") or "tool_call")
                        extracted_args = parsed
                    prose_without_code = (cleaned[: b.start()] + "\n" + cleaned[b.end() :]).strip()
                    break
            except Exception:
                pass

    return think_parts, prose_without_code or None, extracted_action, extracted_args


def _finalize_parsed_response(res: ParsedModelResponse) -> ParsedModelResponse:
    # Auto-detect `code` inside action_args
    if res.code is None:
        if isinstance(res.action_args.get("code"), str):
            res.code = res.action_args["code"]
            if res.action_name in ("action", "python", "execute_python", "exec"):
                res.action_name = "run_code"
    else:
        res.action_args.setdefault("code", res.code)

    # Extract embedded note/thought in tool arguments if explicit reasoning is empty
    if not res.reasoning:
        for k in ("thought", "reasoning", "note", "explanation", "plan"):
            val = res.action_args.get(k)
            if isinstance(val, str) and val.strip():
                res.reasoning = val.strip()
                break

    # Compute deterministic character & line length metrics for SCALARS -> Model/*
    payload_str = (
        res.code
        if res.code
        else (json.dumps(res.action_args, ensure_ascii=False) if res.action_args else "")
    )
    reason_str = (res.reasoning or "").strip()
    content_str = (res.content or "").strip()

    res.reasoning_length_chars = len(reason_str)
    res.action_length_chars = len(payload_str)
    res.code_lines = len(res.code.splitlines()) if res.code else 0

    total_chars = len(reason_str) + len(payload_str)
    if content_str and content_str != reason_str:
        total_chars += len(content_str)
    res.response_length_chars = total_chars
    return res


def parse_model_response(model_response: Any) -> ParsedModelResponse:
    """Parse any LLM SDK response object, dict, or raw text into `ParsedModelResponse`."""
    res = ParsedModelResponse()
    if model_response is None:
        return res

    # Allow passing `(message, usage)` tuple directly
    if isinstance(model_response, tuple) and len(model_response) == 2:
        res = parse_model_response(model_response[0])
        u = _normalize_usage(_to_plain(model_response[1]))
        if u:
            res.usage.update(u)
        return _finalize_parsed_response(res)

    # Plain string (e.g. raw completion / CaP fenced markdown / <think> output)
    if isinstance(model_response, str):
        thinks, prose, act_name, act_args = _split_think_and_fenced_code(model_response)
        if act_name:
            res.action_name = act_name
            res.action_args = act_args or {}
            res.reasoning = "\n\n".join([*thinks, *([prose] if prose else [])]).strip() or None
            res.content = prose
        else:
            res.action_name = "respond"
            res.reasoning = "\n\n".join(thinks).strip() or prose
            res.content = prose
        return _finalize_parsed_response(res)

    d = _to_plain(model_response)
    if not isinstance(d, dict):
        res.content = str(d)
        res.reasoning = res.content
        return _finalize_parsed_response(res)

    # Extract top-level model, reasoning_effort, usage, and latency hints
    if isinstance(d.get("model"), str) and d["model"].strip():
        res.model = d["model"].strip()
    elif isinstance(d.get("response_metadata"), dict):
        rm = d["response_metadata"]
        if isinstance(rm.get("model_name") or rm.get("model"), str):
            res.model = str(rm.get("model_name") or rm.get("model")).strip()

    raw_eff = d.get("reasoning_effort") or (
        d.get("reasoning", {}).get("effort") if isinstance(d.get("reasoning"), dict) else None
    )
    if isinstance(raw_eff, str) and raw_eff.strip():
        res.reasoning_effort = raw_eff.strip()

    raw_usage = (
        d.get("usage")
        or d.get("usage_metadata")
        or d.get("usageMetadata")
        or (d.get("response_metadata") or {}).get("token_usage")
    )
    if isinstance(raw_usage, dict):
        res.usage = _normalize_usage(raw_usage)
        if isinstance(raw_usage.get("model_s"), (int, float)):
            res.think_time_s = float(raw_usage["model_s"])

    for lat_k, scale in (
        ("think_time_s", 1.0),
        ("model_s", 1.0),
        ("latency_s", 1.0),
        ("duration_s", 1.0),
        ("response_ms", 0.001),
        ("duration_ms", 0.001),
        ("durationMs", 0.001),
    ):
        if isinstance(d.get(lat_k), (int, float)) and res.think_time_s is None:
            res.think_time_s = float(d[lat_k]) * scale

    # Wrapper dict `{"message": ..., "usage": ..., "model": ...}`
    if "message" in d and isinstance(d["message"], (dict, str)) and "choices" not in d:
        inner = parse_model_response(d["message"])
        inner.model = res.model or inner.model
        inner.usage = {**inner.usage, **res.usage}
        inner.think_time_s = res.think_time_s if res.think_time_s is not None else inner.think_time_s
        return _finalize_parsed_response(inner)

    reasoning_parts: list[str] = []
    text_parts: list[str] = []

    # Format 1: OpenAI Chat Completions (`choices[0].message`)
    if isinstance(d.get("choices"), list) and d["choices"]:
        c0 = d["choices"][0] if isinstance(d["choices"][0], dict) else {}
        msg = c0.get("message") or c0.get("delta") or c0
        if isinstance(msg, dict):
            inner = parse_model_response(msg)
            inner.model = res.model or inner.model
            inner.usage = {**inner.usage, **res.usage}
            inner.think_time_s = (
                res.think_time_s if res.think_time_s is not None else inner.think_time_s
            )
            return _finalize_parsed_response(inner)

    # Format 2: OpenAI Responses API (`output: [...]`)
    if isinstance(d.get("output"), list):
        for item in d["output"]:
            if not isinstance(item, dict):
                continue
            itype = item.get("type")
            if itype == "reasoning":
                for s in item.get("summary") or item.get("content") or []:
                    txt = s.get("text") if isinstance(s, dict) else str(s)
                    if txt and txt.strip():
                        reasoning_parts.append(txt.strip())
            elif itype == "message":
                for c in item.get("content") or []:
                    txt = c.get("text") if isinstance(c, dict) else str(c)
                    if txt and txt.strip():
                        text_parts.append(txt.strip())
            elif itype in ("function_call", "custom_tool_call", "tool_call"):
                res.action_name = str(item.get("name") or "tool_call")
                res.action_args = _parse_json_args(
                    item.get("arguments") if "arguments" in item else item.get("input")
                )
            elif itype == "code_interpreter_call":
                res.action_name = "run_code"
                res.code = str(item.get("code") or "")
        if text_parts:
            res.content = "\n".join(text_parts)
        if reasoning_parts:
            res.reasoning = "\n\n".join(reasoning_parts)
        elif res.content:
            thinks, prose, act_n, act_a = _split_think_and_fenced_code(res.content)
            if act_n and res.action_name == "action":
                res.action_name, res.action_args = act_n, act_a or {}
            res.reasoning = "\n\n".join([*thinks, *([prose] if prose else [])]).strip() or None
        return _finalize_parsed_response(res)

    # Format 3: Google Gemini (`candidates[0].content.parts`)
    if isinstance(d.get("candidates"), list) and d["candidates"]:
        cand0 = d["candidates"][0] if isinstance(d["candidates"][0], dict) else {}
        content_obj = cand0.get("content") or {}
        parts = content_obj.get("parts") if isinstance(content_obj, dict) else []
        for p in parts or []:
            if not isinstance(p, dict):
                continue
            if p.get("thought") is True and isinstance(p.get("text"), str):
                reasoning_parts.append(p["text"].strip())
            elif isinstance(p.get("function_call") or p.get("functionCall"), dict):
                fc = p.get("function_call") or p.get("functionCall")
                res.action_name = str(fc.get("name") or "tool_call")
                res.action_args = _parse_json_args(fc.get("args") or fc.get("arguments"))
            elif isinstance(p.get("executable_code") or p.get("executableCode"), dict):
                ec = p.get("executable_code") or p.get("executableCode")
                res.action_name = "run_code"
                res.code = str(ec.get("code") or "")
            elif isinstance(p.get("text"), str) and p["text"].strip():
                text_parts.append(p["text"].strip())
        res.content = "\n".join(text_parts) or None
        res.reasoning = "\n\n".join(reasoning_parts) or res.content
        return _finalize_parsed_response(res)

    # Format 4: Direct Assistant Message / Anthropic `Message` / LangChain `AIMessage`
    for r_field in ("reasoning_content", "reasoning", "thought", "thinking"):
        val = d.get(r_field)
        if isinstance(val, str) and val.strip():
            reasoning_parts.append(val.strip())

    raw_content = d.get("content")
    if isinstance(raw_content, str) and raw_content.strip():
        thinks, prose, act_n, act_a = _split_think_and_fenced_code(raw_content)
        reasoning_parts.extend(thinks)
        if prose:
            text_parts.append(prose)
        if act_n:
            res.action_name = act_n
            res.action_args = act_a or {}
    elif isinstance(raw_content, list):
        # Anthropic / multimodal content blocks
        for blk in raw_content:
            if not isinstance(blk, dict):
                continue
            btype = blk.get("type")
            if btype in ("thinking", "reasoning"):
                txt = blk.get("thinking") or blk.get("text") or ""
                if isinstance(txt, str) and txt.strip():
                    reasoning_parts.append(txt.strip())
            elif btype == "tool_use":
                res.action_name = str(blk.get("name") or "tool_use")
                res.action_args = _parse_json_args(blk.get("input"))
            elif btype == "text" and isinstance(blk.get("text"), str) and blk["text"].strip():
                thinks, prose, act_n, act_a = _split_think_and_fenced_code(blk["text"])
                reasoning_parts.extend(thinks)
                if prose:
                    text_parts.append(prose)
                if act_n and res.action_name == "action":
                    res.action_name, res.action_args = act_n, act_a or {}

    # Tool calls (OpenAI `tool_calls`, LangChain `tool_calls`, legacy `function_call`, or flat action dict)
    tcs = d.get("tool_calls")
    if isinstance(tcs, list) and tcs:
        tc0 = tcs[0] if isinstance(tcs[0], dict) else {}
        fn = tc0.get("function")
        if isinstance(fn, dict):
            res.action_name = str(fn.get("name") or tc0.get("name") or "tool_call")
            res.action_args = _parse_json_args(fn.get("arguments"))
        else:
            # LangChain tool_call: `{"name": ..., "args": {...}}`
            res.action_name = str(tc0.get("name") or "tool_call")
            res.action_args = _parse_json_args(
                tc0.get("args") if "args" in tc0 else tc0.get("arguments")
            )
    elif isinstance(d.get("function_call"), dict):
        fc = d["function_call"]
        res.action_name = str(fc.get("name") or "tool_call")
        res.action_args = _parse_json_args(fc.get("arguments"))
    elif res.action_name == "action":
        # Flat action/code dict: `{"name": "move", "arguments": ...}` or `{"code": "..."}`
        if isinstance(d.get("code"), str):
            res.action_name = str(d.get("action_name") or d.get("name") or "run_code")
            res.code = d["code"]
            res.action_args = _parse_json_args(d.get("action_args") or d.get("arguments") or {"code": d["code"]})
        elif isinstance(d.get("action_name") or d.get("name") or d.get("tool"), str):
            res.action_name = str(d.get("action_name") or d.get("name") or d.get("tool"))
            res.action_args = _parse_json_args(
                d.get("action_args")
                if "action_args" in d
                else (d.get("arguments") if "arguments" in d else d.get("args"))
            )

    res.content = "\n".join(text_parts).strip() or None
    if reasoning_parts:
        if res.content and res.content not in reasoning_parts:
            reasoning_parts.append(res.content)
        res.reasoning = "\n\n".join(reasoning_parts).strip() or None
    else:
        res.reasoning = res.content

    return _finalize_parsed_response(res)


# ======================================================================
# 3. EXECUTION / FEEDBACK PARSER
# ======================================================================


@dataclass
class ParsedExecution:
    tool_name: str | None = None
    ok: bool = True
    output: str | None = None
    error: str | None = None
    errors: dict[str, Any] | None = None
    stop_reason: str | None = None
    targets_reached: bool | None = None
    steps: int = 0
    native_steps: int | None = None
    arms: dict[str, Any] | None = None
    reward: float | None = None
    terminated: bool = False
    truncated: bool = False
    exec_time_s: float | None = None
    fps: float | None = None
    output_length_chars: int = 0


_ERROR_PREFIX_RE = re.compile(
    r"^(?:Traceback \(most recent call last\):|\[?(?:error|fatal|exception)\]?\s*:|[A-Z][A-Za-z0-9_]*(?:Error|Exception|Fault|Timeout)\s*:)",
    re.IGNORECASE,
)

_KNOWN_EXEC_META_KEYS = {
    "ok",
    "success",
    "is_error",
    "isError",
    "returncode",
    "exit_code",
    "output",
    "stdout",
    "result",
    "text",
    "message",
    "error",
    "stderr",
    "traceback",
    "exception",
    "errors",
    "stop_reason",
    "targets_reached",
    "steps",
    "native_steps",
    "arms",
    "reward",
    "terminated",
    "truncated",
    "tool_name",
    "tool",
    "exec_time_s",
    "fps",
}


def _extract_tool_content_text(content: Any) -> str | None:
    """Extract readable text from OpenAI / Anthropic / MCP `content` payloads."""
    if content is None:
        return None
    if isinstance(content, str):
        return content
    if isinstance(content, list):
        parts: list[str] = []
        for item in content:
            if isinstance(item, str):
                parts.append(item)
            elif isinstance(item, dict):
                if isinstance(item.get("text"), str):
                    parts.append(item["text"])
                elif isinstance(item.get("content"), str):
                    parts.append(item["content"])
                else:
                    parts.append(json.dumps(item, ensure_ascii=False))
        return "\n".join(p for p in parts if p).strip() or None
    if isinstance(content, dict):
        return json.dumps(content, ensure_ascii=False)
    return str(content)


def _finalize_execution(ex: ParsedExecution) -> ParsedExecution:
    out_len = len((ex.output or "").strip()) + len((ex.error or "").strip())
    ex.output_length_chars = out_len
    return ex


def parse_execution(execution: Any) -> ParsedExecution:
    """Normalize any execution feedback into `ParsedExecution`.

    Supported inputs:
    - Recommended explicit dict: `{"ok": True, "output": "...", "error": None, "reward": 0.0}`
    - Arbitrary custom robot/tool dict (e.g. `{"grasped": True, "pos_err": 0.002}`)
    - OpenAI Tool Message (`{"role": "tool", "content": ...}`), Anthropic `tool_result`,
      or MCP `CallToolResult` (`{"content": [...], "isError": ...}`)
    - Gymnasium `env.step()` 4/5-tuple `(obs, reward, terminated, [truncated,] info)`
    - Status tuple `(ok: bool, output_or_error)`
    - Plain stdout/error `str` or JSON string, `bool`, `Exception`, or `CompletedProcess`
    """
    out = ParsedExecution()
    if execution is None:
        return out

    if isinstance(execution, (bool, np.bool_)):
        out.ok = bool(execution)
        if not out.ok:
            out.error = "Execution returned False"
        return _finalize_execution(out)

    if isinstance(execution, BaseException):
        out.ok = False
        out.error = f"{type(execution).__name__}: {execution}"
        return _finalize_execution(out)

    if isinstance(execution, subprocess.CompletedProcess):
        out.ok = execution.returncode == 0
        out.output = (
            execution.stdout.decode("utf-8", errors="replace")
            if isinstance(execution.stdout, (bytes, bytearray))
            else (str(execution.stdout) if execution.stdout else None)
        )
        stderr_str = (
            execution.stderr.decode("utf-8", errors="replace")
            if isinstance(execution.stderr, (bytes, bytearray))
            else (str(execution.stderr) if execution.stderr else None)
        )
        if not out.ok:
            out.error = stderr_str or f"Process exited with code {execution.returncode}"
        return _finalize_execution(out)

    # `(ok: bool, message_or_payload)` 2-tuple common in robot controllers
    if (
        isinstance(execution, tuple)
        and len(execution) == 2
        and isinstance(execution[0], (bool, np.bool_))
    ):
        ok_flag = bool(execution[0])
        out = parse_execution(execution[1])
        out.ok = ok_flag
        if not ok_flag and not out.error:
            if out.output:
                out.error, out.output = out.output, None
            else:
                out.error = "Execution failed"
        return _finalize_execution(out)

    # Gymnasium `env.step()` 5-tuple `(obs, reward, terminated, truncated, info)` or 4-tuple
    if (
        isinstance(execution, tuple)
        and len(execution) in (4, 5)
        and isinstance(execution[1], (int, float, np.number))
        and not isinstance(execution[1], (bool, np.bool_))
        and isinstance(execution[2], (bool, np.bool_))
    ):
        if len(execution) == 5:
            next_obs, reward, terminated, truncated, info = execution
        else:
            next_obs, reward, terminated, info = execution
            truncated = False
        inner_src = (
            next_obs.get("feedback")
            if isinstance(next_obs, dict) and "feedback" in next_obs
            else info
        )
        out = parse_execution(inner_src)
        out.reward = float(reward)
        out.terminated = bool(terminated)
        out.truncated = bool(truncated)
        if isinstance(next_obs, dict):
            if isinstance(next_obs.get("arms"), dict):
                out.arms = next_obs["arms"]
            if isinstance(next_obs.get("native_steps"), (int, np.integer)):
                out.native_steps = int(next_obs["native_steps"])
        return _finalize_execution(out)

    if isinstance(execution, str):
        s = execution.strip()
        if not s:
            return out
        if s.startswith("{") and s.endswith("}"):
            try:
                parsed = json.loads(s)
                if isinstance(parsed, dict):
                    return parse_execution(parsed)
            except Exception:
                pass
        if _ERROR_PREFIX_RE.match(s):
            out.ok = False
            out.error = execution.strip()
        else:
            out.ok = True
            out.output = execution
        return _finalize_execution(out)

    d = _to_plain(execution)
    if not isinstance(d, dict):
        out.output = str(d)
        return _finalize_execution(out)

    # OpenAI Tool Message: `{"role": "tool", "tool_call_id": ..., "content": ..., "name": ...}`
    if d.get("role") == "tool" and "content" in d:
        out = parse_execution(_extract_tool_content_text(d.get("content")))
        if d.get("name") and not out.tool_name:
            out.tool_name = str(d["name"])
        if d.get("is_error") or str(d.get("status") or "").lower() in ("error", "failed"):
            out.ok = False
            if not out.error and out.output:
                out.error, out.output = out.output, None
        return _finalize_execution(out)

    # Anthropic `tool_result` block: `{"type": "tool_result", "content": ..., "is_error": ...}`
    if d.get("type") == "tool_result" and ("content" in d or "is_error" in d):
        out = parse_execution(_extract_tool_content_text(d.get("content")))
        if d.get("is_error"):
            out.ok = False
            if not out.error and out.output:
                out.error, out.output = out.output, None
        return _finalize_execution(out)

    # MCP `CallToolResult`: `{"content": [{"type": "text", "text": ...}], "isError": ...}`
    if "content" in d and (
        "isError" in d
        or "structuredContent" in d
        or (
            isinstance(d.get("content"), list)
            and any(isinstance(x, dict) and x.get("type") == "text" for x in d["content"])
        )
    ):
        mcp_payload = (
            d["structuredContent"]
            if isinstance(d.get("structuredContent"), dict) and d["structuredContent"]
            else _extract_tool_content_text(d.get("content"))
        )
        out = parse_execution(mcp_payload)
        if d.get("isError") or d.get("is_error"):
            out.ok = False
            if not out.error and out.output:
                out.error, out.output = out.output, None
        return _finalize_execution(out)

    # Full `obs_next` dict containing `"feedback"`
    if "feedback" in d and ("cameras" in d or "arms" in d):
        out = parse_execution(d["feedback"])
        if isinstance(d.get("arms"), dict):
            out.arms = d["arms"]
        if isinstance(d.get("native_steps"), (int, np.integer)):
            out.native_steps = int(d["native_steps"])
        return _finalize_execution(out)

    out.tool_name = str(d.get("tool_name") or d.get("tool") or "") or None
    if "ok" in d and d["ok"] is not None:
        out.ok = bool(d["ok"])
    elif "success" in d and d["success"] is not None:
        out.ok = bool(d["success"])
    elif "is_error" in d and d["is_error"] is not None:
        out.ok = not bool(d["is_error"])
    elif "isError" in d and d["isError"] is not None:
        out.ok = not bool(d["isError"])
    elif "returncode" in d and d["returncode"] is not None:
        out.ok = int(d["returncode"]) == 0
    elif "exit_code" in d and d["exit_code"] is not None:
        out.ok = int(d["exit_code"]) == 0
    elif isinstance(d.get("status"), str) and d["status"].strip().lower() in {
        "error",
        "err",
        "failed",
        "failure",
        "exception",
        "timeout",
        "aborted",
    }:
        out.ok = False
    elif d.get("error") or d.get("stderr") or d.get("traceback") or d.get("exception"):
        out.ok = False

    for out_k in ("output", "stdout", "result", "text", "message"):
        val = d.get(out_k)
        if val is not None and val != "":
            out.output = val if isinstance(val, str) else json.dumps(val, ensure_ascii=False)
            break

    for err_k in ("error", "stderr", "traceback", "exception"):
        val = d.get(err_k)
        if val is not None and val != "":
            out.error = str(val)
            break

    if not out.ok and not out.error and isinstance(d.get("message"), str) and d["message"].strip():
        out.error = d["message"].strip()
        if out.output == d["message"]:
            out.output = None

    if isinstance(d.get("errors"), dict):
        out.errors = d["errors"]
    elif isinstance(d.get("motion"), dict) and isinstance(d["motion"].get("errors"), dict):
        out.errors = d["motion"]["errors"]

    if d.get("stop_reason") is not None:
        out.stop_reason = str(d["stop_reason"])
    elif isinstance(d.get("motion"), dict) and d["motion"].get("stop_reason"):
        out.stop_reason = str(d["motion"]["stop_reason"])

    if d.get("targets_reached") is not None:
        out.targets_reached = bool(d["targets_reached"])
    elif isinstance(d.get("motion"), dict) and d["motion"].get("targets_reached") is not None:
        out.targets_reached = bool(d["motion"]["targets_reached"])

    if isinstance(d.get("steps"), (int, float)):
        out.steps = int(d["steps"])
    if isinstance(d.get("native_steps"), (int, float)):
        out.native_steps = int(d["native_steps"])
    if isinstance(d.get("arms"), dict):
        out.arms = d["arms"]
    if isinstance(d.get("reward"), (int, float)):
        out.reward = float(d["reward"])
    if d.get("terminated") is not None:
        out.terminated = bool(d["terminated"])
    if d.get("truncated") is not None:
        out.truncated = bool(d["truncated"])
    if isinstance(d.get("exec_time_s"), (int, float)):
        out.exec_time_s = float(d["exec_time_s"])
    if isinstance(d.get("fps"), (int, float)):
        out.fps = float(d["fps"])

    # Fallback: preserve arbitrary user controller dicts (e.g. `{"grasped": True, "pos_err": 0.002}`)
    if (
        out.output is None
        and out.error is None
        and out.stop_reason is None
        and out.targets_reached is None
        and not out.errors
    ):
        custom_keys = [k for k, v in d.items() if k not in _KNOWN_EXEC_META_KEYS and v is not None]
        if custom_keys:
            compact_d = {k: v for k, v in d.items() if k != "arms" and v is not None}
            out.output = json.dumps(compact_d, ensure_ascii=False)

    return _finalize_execution(out)

    for lat_k, scale in (
        ("exec_time_s", 1.0),
        ("code_time_s", 1.0),
        ("env_s", 1.0),
        ("duration_s", 1.0),
        ("elapsed_s", 1.0),
        ("duration_ms", 0.001),
    ):
        if isinstance(d.get(lat_k), (int, float)):
            out.exec_time_s = float(d[lat_k]) * scale
            break

    if isinstance(d.get("fps"), (int, float)):
        out.fps = float(d["fps"])

    return _finalize_execution(out)
