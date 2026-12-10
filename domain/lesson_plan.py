"""Compatibility entry point: the teaching/blind-test lesson plan gate."""
from domain.lesson_shards import *  # noqa: F401,F403
from domain.lesson_shards import (  # noqa: F401
    ShardIndex,
    LessonMaterialIndex,
    MaterialIndex,
    build_index,
    build_board,
    assign_side,
    register_field_log,
    start_lesson,
    reconcile_lesson,
    query_shards,
    evaluate,
    register_lesson,
    register_shard,
)
