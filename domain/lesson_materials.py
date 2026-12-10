"""Compatibility entry point for the lesson-material gate.

The canonical implementation lives in :mod:`domain.lesson_shards` (the table
and module follow the repository's one-aggregate-per-module convention).
This module re-exports the same API for callers that know the feature as
"lesson materials".
"""
from domain.lesson_shards import *  # noqa: F401,F403
from domain.lesson_shards import (  # noqa: F401
    ShardIndex,
    LessonShardIndex,
    LessonMaterialIndex,
    MaterialIndex,
    GlossShardIndex,
    ShardBucketIndex,
    WordShardIndex,
    build_index,
    build_board,
    gloss_key,
    canonicalize,
    register_lesson,
    revise_lesson,
    withdraw_lesson,
    browse_lessons,
    get_lesson,
    revisions_lesson,
    register_shard,
    revise_shard,
    withdraw_shard,
    browse_shards,
    get_shard,
    revisions_shard,
    assign_side,
    register_field_log,
    start_lesson,
    reconcile_lesson,
    query_shards,
    evaluate,
)
