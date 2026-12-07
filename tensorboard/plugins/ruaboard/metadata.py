"""Metadata and tag constants for the RUABoard TensorBoard plugin."""

from __future__ import annotations

import json
from tensorboard.compat.proto import summary_pb2

PLUGIN_NAME = "ruaboard"
SCHEMA_VERSION = 1

# Structured RUA summary tags stored as DT_STRING JSON tensors in tfevents.
TAG_EPISODE_META = "rua/episode_meta"
TAG_CAMERAS = "rua/cameras"
TAG_CAMERA_VIDEO = "rua/camera_video"
TAG_LLM_TURN = "rua/llm_turn"
TAG_EXECUTION = "rua/execution"
TAG_STEP_TIMING = "rua/step_timing"
TAG_EPISODE_RESULT = "rua/episode_result"

ALL_RUA_TAGS = (
    TAG_EPISODE_META,
    TAG_CAMERAS,
    TAG_CAMERA_VIDEO,
    TAG_LLM_TURN,
    TAG_EXECUTION,
    TAG_STEP_TIMING,
    TAG_EPISODE_RESULT,
)


def create_summary_metadata(
    display_name: str = "",
    description: str = "",
    kind: str = "json",
) -> summary_pb2.SummaryMetadata:
    """Create TensorBoard SummaryMetadata owned by the `ruaboard` plugin."""
    content = json.dumps(
        {"version": SCHEMA_VERSION, "kind": kind}, separators=(",", ":")
    ).encode("utf-8")
    return summary_pb2.SummaryMetadata(
        display_name=display_name,
        summary_description=description,
        plugin_data=summary_pb2.SummaryMetadata.PluginData(
            plugin_name=PLUGIN_NAME,
            content=content,
        ),
        data_class=summary_pb2.DATA_CLASS_TENSOR,
    )
