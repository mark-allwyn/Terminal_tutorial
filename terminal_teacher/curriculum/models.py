"""Typed schemas for lessons, exercises, recipes, and the loaded curriculum.

These are plain, frozen dataclasses. All validation lives in `loader.py` so
`load_curriculum` stays the single point of truth for what makes a lesson or
recipe well-formed.
"""

from __future__ import annotations

from dataclasses import dataclass, field

#: Exercise types this version of the loader recognises. Other verifier
#: types (command_shape, keystroke) are deferred past this version; a
#: lesson declaring one of them fails to load with a clear message rather
#: than being silently accepted and never gradable.
ALLOWED_EXERCISE_TYPES = frozenset({"output_match"})

#: Normalization rules an exercise may declare. Defaults to exact match;
#: a typo here would otherwise load silently and grade wrong later.
ALLOWED_NORMALIZE_RULES = frozenset({"sort_lines", "ignore_trailing_whitespace"})


@dataclass(frozen=True, slots=True)
class RecipeDirectory:
    """One directory a recipe creates, relative to the sandbox root."""

    path: str


@dataclass(frozen=True, slots=True)
class RecipeFile:
    """One file a recipe creates, relative to the sandbox root.

    Content is either literal (`content`) or generated deterministically
    from `seed` at the declared `size`. `mtime_offset` is seconds relative
    to sandbox build time, never a wall-clock timestamp, so a task like
    "modified in the last day" means the same thing on every run.
    """

    path: str
    content: str | None = None
    seed: str | None = None
    size: int | None = None
    mtime_offset: float = 0.0


@dataclass(frozen=True, slots=True)
class Recipe:
    """A declarative description of a practice file tree."""

    name: str
    directories: tuple[RecipeDirectory, ...] = ()
    files: tuple[RecipeFile, ...] = ()


@dataclass(frozen=True, slots=True)
class Exercise:
    """One task with a reference solution, hints, and should_fail guards."""

    id: str
    type: str
    task: str
    recipe: Recipe
    solution: str
    normalize: tuple[str, ...] = ()
    hints: tuple[str, ...] = ()
    should_fail: tuple[str, ...] = ()


@dataclass(frozen=True, slots=True)
class Lesson:
    """One TOML file: a concept plus its exercises."""

    id: str
    module: str
    title: str
    requires: tuple[str, ...]
    concept: str
    exercises: tuple[Exercise, ...] = field(default_factory=tuple)


@dataclass(frozen=True, slots=True)
class Curriculum:
    """The fully loaded, validated curriculum: every lesson and recipe."""

    lessons: tuple[Lesson, ...]
    recipes: dict[str, Recipe]
