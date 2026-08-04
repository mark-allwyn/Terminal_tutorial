"""Loads and validates curriculum content from TOML files.

`load_curriculum` is the single public entry point. Every assertion about
lesson and recipe validity in the test suite goes through it, never through
the dataclasses directly.
"""

from __future__ import annotations

import tomllib
from pathlib import Path
from typing import Any

from terminal_teacher.curriculum.errors import CurriculumError
from terminal_teacher.curriculum.models import (
    ALLOWED_EXERCISE_TYPES,
    Curriculum,
    Exercise,
    Lesson,
    Recipe,
    RecipeDirectory,
    RecipeFile,
)


def load_curriculum(path: str | Path) -> Curriculum:
    """Load, validate, and cross-reference every lesson and recipe.

    `path` is the curriculum root: a directory containing a `lessons/` and
    a `recipes/` subdirectory of TOML files.
    """
    root = Path(path)
    recipes = _load_recipes(root / "recipes")
    lessons = tuple(
        _load_lesson(lesson_file, recipes)
        for lesson_file in sorted((root / "lessons").glob("*.toml"))
    )
    return Curriculum(lessons=lessons, recipes=recipes)


def _load_recipes(recipes_dir: Path) -> dict[str, Recipe]:
    recipes: dict[str, Recipe] = {}
    for recipe_file in sorted(recipes_dir.glob("*.toml")):
        recipe = _load_recipe(recipe_file)
        recipes[recipe.name] = recipe
    return recipes


def _load_recipe(recipe_file: Path) -> Recipe:
    data = tomllib.loads(recipe_file.read_text())

    directories = tuple(
        RecipeDirectory(path=_safe_path(recipe_file, f"directory[{i}].path", entry["path"]))
        for i, entry in enumerate(data.get("directory", []))
    )
    files = tuple(
        RecipeFile(
            path=_safe_path(recipe_file, f"file[{i}].path", entry["path"]),
            content=entry.get("content"),
            seed=entry.get("seed"),
            size=entry.get("size"),
            mtime_offset=entry.get("mtime_offset", 0.0),
        )
        for i, entry in enumerate(data.get("file", []))
    )
    return Recipe(name=data["name"], directories=directories, files=files)


def _safe_path(source: Path, field: str, value: str) -> str:
    """Reject any recipe path that escapes the sandbox root.

    Rejected at load time, so a bad recipe fails when it is written rather
    than when it is materialized into a real directory.
    """
    parts = Path(value).parts
    if ".." in parts or Path(value).is_absolute():
        raise CurriculumError(source, field, f"path escapes the sandbox root: {value!r}")
    return value


def _load_lesson(lesson_file: Path, recipes: dict[str, Recipe]) -> Lesson:
    data = tomllib.loads(lesson_file.read_text())

    exercises = tuple(
        _load_exercise(lesson_file, entry, recipes) for entry in data.get("exercise", [])
    )
    return Lesson(
        id=data["id"],
        module=data["module"],
        title=data["title"],
        requires=tuple(data.get("requires", ())),
        concept=data["concept"],
        exercises=exercises,
    )


def _load_exercise(
    lesson_file: Path, entry: dict[str, Any], recipes: dict[str, Recipe]
) -> Exercise:
    exercise_id = str(entry.get("id", "<unknown>"))

    exercise_type = entry.get("type")
    if exercise_type not in ALLOWED_EXERCISE_TYPES:
        raise CurriculumError(
            lesson_file,
            f"exercise[{exercise_id}].type",
            f"unknown exercise type: {exercise_type!r}",
        )

    solution = entry.get("solution")
    if not solution:
        raise CurriculumError(
            lesson_file,
            f"exercise[{exercise_id}].solution",
            "missing reference solution",
        )

    hints = tuple(entry.get("hints", ()))
    if not hints:
        raise CurriculumError(
            lesson_file,
            f"exercise[{exercise_id}].hints",
            "hints must not be empty",
        )

    recipe_name = entry.get("recipe")
    recipe = recipes.get(recipe_name) if isinstance(recipe_name, str) else None
    if recipe is None:
        raise CurriculumError(
            lesson_file,
            f"exercise[{exercise_id}].recipe",
            f"recipe {recipe_name!r} does not resolve",
        )

    return Exercise(
        id=exercise_id,
        type=exercise_type,
        task=str(entry["task"]),
        recipe=recipe,
        solution=str(solution),
        normalize=tuple(entry.get("normalize", ())),
        hints=hints,
        should_fail=tuple(entry.get("should_fail", ())),
    )
