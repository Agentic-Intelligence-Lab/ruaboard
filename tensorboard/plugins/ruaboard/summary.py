"""Protobuf summary builders for RUABoard and native TensorBoard plugins.

All builders construct pure `tensorboard.compat.proto.summary_pb2.Summary`
messages with zero dependency on TensorFlow, while populating both the
`ruaboard` main studio page and TensorBoard's native Scalars, Custom Scalars,
Images, Text, and HParams dashboards.
"""

from __future__ import annotations

import hashlib
import json
import time
from typing import Any

from tensorboard.compat.proto import summary_pb2
from tensorboard.compat.proto import tensor_pb2
from tensorboard.compat.proto import tensor_shape_pb2
from tensorboard.compat.proto import types_pb2
from tensorboard.plugins.custom_scalar import layout_pb2
from tensorboard.plugins.custom_scalar import metadata as cs_metadata
from tensorboard.plugins.hparams import api_pb2
from tensorboard.plugins.hparams import metadata as hp_metadata
from tensorboard.plugins.hparams import plugin_data_pb2
from tensorboard.plugins.image import metadata as img_metadata
from tensorboard.plugins.ruaboard import metadata as rua_metadata
from tensorboard.plugins.scalar import metadata as scalar_metadata
from tensorboard.plugins.text import metadata as text_metadata


def _json_default(obj: Any) -> Any:
    if hasattr(obj, "tolist"):
        return obj.tolist()
    if hasattr(obj, "item"):
        return obj.item()
    return str(obj)


def make_rua_summary(
    tag: str,
    payload: dict[str, Any],
    *,
    display_name: str = "",
    description: str = "",
) -> summary_pb2.Summary:
    """Encode a structured dict as a `ruaboard` plugin tensor summary."""
    raw = json.dumps(
        payload, default=_json_default, ensure_ascii=False, separators=(",", ":")
    ).encode("utf-8")
    tensor = tensor_pb2.TensorProto(
        dtype=types_pb2.DT_STRING,
        string_val=[raw],
        tensor_shape=tensor_shape_pb2.TensorShapeProto(
            dim=[tensor_shape_pb2.TensorShapeProto.Dim(size=1)]
        ),
    )
    md = rua_metadata.create_summary_metadata(
        display_name=display_name or tag,
        description=description,
    )
    return summary_pb2.Summary(
        value=[summary_pb2.Summary.Value(tag=tag, metadata=md, tensor=tensor)]
    )


def make_scalar_summary(
    tag: str, value: float | int | bool, description: str = ""
) -> summary_pb2.Summary:
    """Create a TensorBoard v2 scalar summary compatible with Time Series & Scalars."""
    fval = float(value)
    tensor = tensor_pb2.TensorProto(
        dtype=types_pb2.DT_FLOAT,
        float_val=[fval],
        tensor_shape=tensor_shape_pb2.TensorShapeProto(),
    )
    md = scalar_metadata.create_summary_metadata(
        display_name="", description=description
    )
    md.data_class = summary_pb2.DATA_CLASS_SCALAR
    return summary_pb2.Summary(
        value=[summary_pb2.Summary.Value(tag=tag, metadata=md, tensor=tensor)]
    )


def make_text_summary(
    tag: str, text: str, description: str = ""
) -> summary_pb2.Summary:
    """Create a Markdown-capable TensorBoard text summary."""
    raw = text.encode("utf-8")
    tensor = tensor_pb2.TensorProto(
        dtype=types_pb2.DT_STRING,
        string_val=[raw],
        tensor_shape=tensor_shape_pb2.TensorShapeProto(),
    )
    md = text_metadata.create_summary_metadata(
        display_name="", description=description
    )
    md.data_class = summary_pb2.DATA_CLASS_TENSOR
    return summary_pb2.Summary(
        value=[summary_pb2.Summary.Value(tag=tag, metadata=md, tensor=tensor)]
    )


def make_image_summary(
    tag: str,
    png_bytes: bytes,
    width: int,
    height: int,
    description: str = "",
) -> summary_pb2.Summary:
    """Create a TensorBoard image summary from encoded PNG/JPEG bytes."""
    tensor = tensor_pb2.TensorProto(
        dtype=types_pb2.DT_STRING,
        string_val=[
            str(width).encode("ascii"),
            str(height).encode("ascii"),
            png_bytes,
        ],
        tensor_shape=tensor_shape_pb2.TensorShapeProto(
            dim=[tensor_shape_pb2.TensorShapeProto.Dim(size=3)]
        ),
    )
    md = img_metadata.create_summary_metadata(
        display_name="", description=description
    )
    md.data_class = summary_pb2.DATA_CLASS_BLOB_SEQUENCE
    return summary_pb2.Summary(
        value=[summary_pb2.Summary.Value(tag=tag, metadata=md, tensor=tensor)]
    )


def make_default_custom_scalars_layout() -> summary_pb2.Summary:
    """Build a curated Custom Scalars layout tailored to Robot-Use Agents."""
    layout = layout_pb2.Layout(
        category=[
            layout_pb2.Category(
                title="RUA Step Latency & Throughput",
                chart=[
                    layout_pb2.Chart(
                        title="Model Thinking vs Program Execution (s)",
                        multiline=layout_pb2.MultilineChartContent(
                            tag=[
                                r"rua/timing/think_s",
                                r"rua/timing/exec_s",
                                r"rua/timing/step_total_s",
                            ]
                        ),
                    ),
                    layout_pb2.Chart(
                        title="Cumulative Episode Time (s)",
                        multiline=layout_pb2.MultilineChartContent(
                            tag=[
                                r"rua/timing/cumulative_think_s",
                                r"rua/timing/cumulative_exec_s",
                                r"rua/timing/cumulative_total_s",
                            ]
                        ),
                    ),
                ],
            ),
            layout_pb2.Category(
                title="Robot Control & Task Progress",
                chart=[
                    layout_pb2.Chart(
                        title="Native Physics Steps & Budget Ratio",
                        multiline=layout_pb2.MultilineChartContent(
                            tag=[
                                r"charts/native_steps",
                                r"rua/control/step_delta",
                            ]
                        ),
                    ),
                    layout_pb2.Chart(
                        title="End-Effector Tracking Error & Tool Reliability",
                        multiline=layout_pb2.MultilineChartContent(
                            tag=[
                                r"rua/control/pos_error_m",
                                r"rua/control/rot_error_rad",
                                r"charts/tool_ok",
                            ]
                        ),
                    ),
                    layout_pb2.Chart(
                        title="Gripper Openings (Left & Right)",
                        multiline=layout_pb2.MultilineChartContent(
                            tag=[
                                r"rua/arms/left_gripper",
                                r"rua/arms/right_gripper",
                            ]
                        ),
                    ),
                ],
            ),
            layout_pb2.Category(
                title="MLLM Token Economy",
                chart=[
                    layout_pb2.Chart(
                        title="Per-Decision Tokens",
                        multiline=layout_pb2.MultilineChartContent(
                            tag=[
                                r"rua/tokens/step_prompt",
                                r"rua/tokens/step_completion",
                                r"rua/tokens/step_reasoning",
                            ]
                        ),
                    ),
                    layout_pb2.Chart(
                        title="Cumulative Total Tokens",
                        multiline=layout_pb2.MultilineChartContent(
                            tag=[r"charts/total_tokens"]
                        ),
                    ),
                ],
            ),
        ]
    )
    raw = layout.SerializeToString()
    tensor = tensor_pb2.TensorProto(
        dtype=types_pb2.DT_STRING,
        string_val=[raw],
        tensor_shape=tensor_shape_pb2.TensorShapeProto(),
    )
    md = cs_metadata.create_summary_metadata()
    md.data_class = summary_pb2.DATA_CLASS_TENSOR
    return summary_pb2.Summary(
        value=[
            summary_pb2.Summary.Value(
                tag=cs_metadata.CONFIG_SUMMARY_TAG, metadata=md, tensor=tensor
            )
        ]
    )


def _hparams_summary_pb(
    tag: str, plugin_data: plugin_data_pb2.HParamsPluginData
) -> summary_pb2.Summary:
    plugin_data.version = hp_metadata.PLUGIN_DATA_VERSION
    md = summary_pb2.SummaryMetadata(
        plugin_data=summary_pb2.SummaryMetadata.PluginData(
            plugin_name=hp_metadata.PLUGIN_NAME,
            content=plugin_data.SerializeToString(),
        ),
        data_class=summary_pb2.DATA_CLASS_TENSOR,
    )
    tensor = tensor_pb2.TensorProto(
        dtype=types_pb2.DT_FLOAT,
        float_val=[],
        tensor_shape=tensor_shape_pb2.TensorShapeProto(
            dim=[tensor_shape_pb2.TensorShapeProto.Dim(size=0)]
        ),
    )
    return summary_pb2.Summary(
        value=[summary_pb2.Summary.Value(tag=tag, metadata=md, tensor=tensor)]
    )


def make_hparams_session_summaries(
    hparams: dict[str, Any],
    metric_tags: list[str],
    *,
    trial_id: str | None = None,
    start_time_secs: float | None = None,
    end_time_secs: float | None = None,
    success: bool | None = None,
) -> list[summary_pb2.Summary]:
    """Build HParams experiment + session start/end summaries inside the same run."""
    now = time.time()
    start_ts = start_time_secs if start_time_secs is not None else now
    end_ts = end_time_secs if end_time_secs is not None else now

    clean_hp: dict[str, bool | int | float | str] = {}
    hparam_infos: list[api_pb2.HParamInfo] = []
    for k, v in sorted(hparams.items()):
        if v is None:
            v = "none"
        if hasattr(v, "item"):
            v = v.item()
        if isinstance(v, bool):
            clean_hp[k] = v
            dtype = api_pb2.DATA_TYPE_BOOL
        elif isinstance(v, (int, float)):
            clean_hp[k] = float(v)
            dtype = api_pb2.DATA_TYPE_FLOAT64
        else:
            clean_hp[k] = str(v)
            dtype = api_pb2.DATA_TYPE_STRING
        hparam_infos.append(api_pb2.HParamInfo(name=k, type=dtype))

    metric_infos = [
        api_pb2.MetricInfo(name=api_pb2.MetricName(group="", tag=mtag))
        for mtag in metric_tags
    ]
    exp_pb = _hparams_summary_pb(
        hp_metadata.EXPERIMENT_TAG,
        plugin_data_pb2.HParamsPluginData(
            experiment=api_pb2.Experiment(
                hparam_infos=hparam_infos,
                metric_infos=metric_infos,
                time_created_secs=start_ts,
            )
        ),
    )

    group = trial_id or hashlib.sha256(
        json.dumps(clean_hp, sort_keys=True).encode("utf-8")
    ).hexdigest()[:16]
    start_info = plugin_data_pb2.SessionStartInfo(
        group_name=group, start_time_secs=start_ts
    )
    for k, v in clean_hp.items():
        if isinstance(v, bool):
            start_info.hparams[k].bool_value = v
        elif isinstance(v, (int, float)):
            start_info.hparams[k].number_value = float(v)
        else:
            start_info.hparams[k].string_value = str(v)
    start_pb = _hparams_summary_pb(
        hp_metadata.SESSION_START_INFO_TAG,
        plugin_data_pb2.HParamsPluginData(session_start_info=start_info),
    )

    status = (
        api_pb2.STATUS_SUCCESS
        if success is not False
        else api_pb2.STATUS_FAILURE
    )
    end_pb = _hparams_summary_pb(
        hp_metadata.SESSION_END_INFO_TAG,
        plugin_data_pb2.HParamsPluginData(
            session_end_info=plugin_data_pb2.SessionEndInfo(
                status=status, end_time_secs=end_ts
            )
        ),
    )
    return [exp_pb, start_pb, end_pb]
