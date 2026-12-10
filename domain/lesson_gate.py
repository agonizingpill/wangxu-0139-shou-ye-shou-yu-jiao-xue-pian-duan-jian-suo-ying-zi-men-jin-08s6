"""Compatibility entry point: the lesson opening gate (independent takes)."""
from domain.lesson_shards import *  # noqa: F401,F403
from domain.lesson_shards import (  # noqa: F401
    ShardIndex,
    LessonShardIndex,
    MaterialIndex,
    build_index,
    build_board,
    reconcile_lesson,
    start_lesson,
    assign_side,
    register_field_log,
    query_shards,
    evaluate,
    register_lesson,
    register_shard,
)
