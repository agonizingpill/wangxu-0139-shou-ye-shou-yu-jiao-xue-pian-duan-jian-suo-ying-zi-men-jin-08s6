"""Compatibility entry point: lesson workflow (sessions, logs, retry)."""
from domain.lesson_shards import *  # noqa: F401,F403
from domain.lesson_shards import (  # noqa: F401
    ShardIndex,
    build_board,
    register_lesson,
    register_shard,
    assign_side,
    register_field_log,
    start_lesson,
    reconcile_lesson,
    query_shards,
    evaluate,
)
