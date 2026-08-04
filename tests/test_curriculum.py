"""Tests for the curriculum data layer.

Every assertion goes through `load_curriculum`, never against the dataclasses
directly, so the schema can be restructured without rewriting these tests.
"""

from __future__ import annotations

from pathlib import Path

import pytest

from terminal_teacher.curriculum import CurriculumError, RecipeDirectory, load_curriculum

MINIMAL_RECIPE = """
name = "empty-tree"

[[directory]]
path = "work"
"""

MINIMAL_LESSON = """
id = "find-basics"
module = "finding-things"
title = "Finding files by name"
requires = ["find"]
concept = \"\"\"
find walks a directory tree and filters entries by predicate.
\"\"\"

[[exercise]]
id = "find-basics.1"
type = "output_match"
task = "List every file under work/."
recipe = "empty-tree"
solution = "find work -type f"
normalize = ["sort_lines"]
hints = ["find takes a starting path.", "-type f matches only plain files."]
should_fail = ["find work -type d"]
"""


def _write_curriculum(
    root: Path, lesson_toml: str = MINIMAL_LESSON, recipe_toml: str = MINIMAL_RECIPE
) -> Path:
    lessons_dir = root / "lessons"
    recipes_dir = root / "recipes"
    lessons_dir.mkdir(parents=True, exist_ok=True)
    recipes_dir.mkdir(parents=True, exist_ok=True)
    (lessons_dir / "finding-things.toml").write_text(lesson_toml)
    (recipes_dir / "empty-tree.toml").write_text(recipe_toml)
    return root


def test_load_curriculum_returns_lesson_with_expected_fields(tmp_path: Path) -> None:
    root = _write_curriculum(tmp_path)

    curriculum = load_curriculum(root)

    assert len(curriculum.lessons) == 1
    lesson = curriculum.lessons[0]
    assert lesson.id == "find-basics"
    assert lesson.module == "finding-things"
    assert lesson.title == "Finding files by name"
    assert lesson.requires == ("find",)
    assert "find walks a directory tree" in lesson.concept


def test_load_curriculum_returns_exercise_with_expected_fields(tmp_path: Path) -> None:
    root = _write_curriculum(tmp_path)

    curriculum = load_curriculum(root)

    exercise = curriculum.lessons[0].exercises[0]
    assert exercise.id == "find-basics.1"
    assert exercise.type == "output_match"
    assert exercise.task == "List every file under work/."
    assert exercise.recipe.name == "empty-tree"
    assert exercise.solution == "find work -type f"
    assert exercise.normalize == ("sort_lines",)
    assert exercise.hints == (
        "find takes a starting path.",
        "-type f matches only plain files.",
    )
    assert exercise.should_fail == ("find work -type d",)


def test_load_curriculum_returns_recipe_with_seeded_files_and_mtime_offsets(
    tmp_path: Path,
) -> None:
    recipe_toml = """
name = "seeded-tree"

[[directory]]
path = "logs"

[[file]]
path = "logs/app.log"
seed = "app-log"
size = 256
mtime_offset = -86400
"""
    lesson_toml = MINIMAL_LESSON.replace('recipe = "empty-tree"', 'recipe = "seeded-tree"')
    root = _write_curriculum(tmp_path, lesson_toml=lesson_toml, recipe_toml=recipe_toml)

    curriculum = load_curriculum(root)

    recipe = curriculum.recipes["seeded-tree"]
    assert recipe.directories == (RecipeDirectory(path="logs"),)
    (file,) = recipe.files
    assert file.path == "logs/app.log"
    assert file.seed == "app-log"
    assert file.size == 256
    assert file.mtime_offset == -86400


def test_load_curriculum_rejects_unknown_exercise_type(tmp_path: Path) -> None:
    lesson_toml = MINIMAL_LESSON.replace('type = "output_match"', 'type = "keystroke"')
    root = _write_curriculum(tmp_path, lesson_toml=lesson_toml)

    with pytest.raises(CurriculumError) as excinfo:
        load_curriculum(root)

    error = excinfo.value
    assert error.path == root / "lessons" / "finding-things.toml"
    assert "type" in error.field


def test_load_curriculum_rejects_missing_reference_solution(tmp_path: Path) -> None:
    lesson_toml = MINIMAL_LESSON.replace('solution = "find work -type f"\n', "")
    root = _write_curriculum(tmp_path, lesson_toml=lesson_toml)

    with pytest.raises(CurriculumError) as excinfo:
        load_curriculum(root)

    error = excinfo.value
    assert error.path == root / "lessons" / "finding-things.toml"
    assert "solution" in error.field


def test_load_curriculum_rejects_empty_hints(tmp_path: Path) -> None:
    lesson_toml = MINIMAL_LESSON.replace(
        'hints = ["find takes a starting path.", "-type f matches only plain files."]',
        "hints = []",
    )
    root = _write_curriculum(tmp_path, lesson_toml=lesson_toml)

    with pytest.raises(CurriculumError) as excinfo:
        load_curriculum(root)

    error = excinfo.value
    assert error.path == root / "lessons" / "finding-things.toml"
    assert "hints" in error.field


def test_load_curriculum_rejects_exercise_missing_id(tmp_path: Path) -> None:
    lesson_toml = MINIMAL_LESSON.replace('id = "find-basics.1"\n', "")
    root = _write_curriculum(tmp_path, lesson_toml=lesson_toml)

    with pytest.raises(CurriculumError) as excinfo:
        load_curriculum(root)

    error = excinfo.value
    assert error.path == root / "lessons" / "finding-things.toml"
    assert "id" in error.field


def test_load_curriculum_rejects_exercise_missing_task(tmp_path: Path) -> None:
    lesson_toml = MINIMAL_LESSON.replace('task = "List every file under work/."\n', "")
    root = _write_curriculum(tmp_path, lesson_toml=lesson_toml)

    with pytest.raises(CurriculumError) as excinfo:
        load_curriculum(root)

    error = excinfo.value
    assert error.path == root / "lessons" / "finding-things.toml"
    assert "task" in error.field


def test_load_curriculum_rejects_unknown_normalize_rule(tmp_path: Path) -> None:
    lesson_toml = MINIMAL_LESSON.replace('normalize = ["sort_lines"]', 'normalize = ["sort_line"]')
    root = _write_curriculum(tmp_path, lesson_toml=lesson_toml)

    with pytest.raises(CurriculumError) as excinfo:
        load_curriculum(root)

    error = excinfo.value
    assert error.path == root / "lessons" / "finding-things.toml"
    assert "normalize" in error.field


def test_load_curriculum_rejects_recipe_reference_that_does_not_resolve(
    tmp_path: Path,
) -> None:
    lesson_toml = MINIMAL_LESSON.replace('recipe = "empty-tree"', 'recipe = "no-such-recipe"')
    root = _write_curriculum(tmp_path, lesson_toml=lesson_toml)

    with pytest.raises(CurriculumError) as excinfo:
        load_curriculum(root)

    error = excinfo.value
    assert error.path == root / "lessons" / "finding-things.toml"
    assert "recipe" in error.field


def test_load_curriculum_rejects_recipe_missing_name(tmp_path: Path) -> None:
    recipe_toml = """
[[directory]]
path = "work"
"""
    root = _write_curriculum(tmp_path, recipe_toml=recipe_toml)

    with pytest.raises(CurriculumError) as excinfo:
        load_curriculum(root)

    error = excinfo.value
    assert error.path == root / "recipes" / "empty-tree.toml"
    assert error.field == "name"


def test_load_curriculum_rejects_recipe_directory_missing_path(tmp_path: Path) -> None:
    recipe_toml = """
name = "empty-tree"

[[directory]]
"""
    root = _write_curriculum(tmp_path, recipe_toml=recipe_toml)

    with pytest.raises(CurriculumError) as excinfo:
        load_curriculum(root)

    error = excinfo.value
    assert error.path == root / "recipes" / "empty-tree.toml"
    assert "path" in error.field
    assert "directory" in error.field


def test_load_curriculum_rejects_recipe_file_missing_path(tmp_path: Path) -> None:
    recipe_toml = """
name = "empty-tree"

[[file]]
content = "no path here"
"""
    root = _write_curriculum(tmp_path, recipe_toml=recipe_toml)

    with pytest.raises(CurriculumError) as excinfo:
        load_curriculum(root)

    error = excinfo.value
    assert error.path == root / "recipes" / "empty-tree.toml"
    assert "path" in error.field
    assert "file" in error.field


def test_load_curriculum_rejects_recipe_path_containing_dotdot(tmp_path: Path) -> None:
    recipe_toml = """
name = "escaping-tree"

[[file]]
path = "../escape.txt"
content = "gotcha"
"""
    lesson_toml = MINIMAL_LESSON.replace('recipe = "empty-tree"', 'recipe = "escaping-tree"')
    root = _write_curriculum(tmp_path, lesson_toml=lesson_toml, recipe_toml=recipe_toml)

    with pytest.raises(CurriculumError) as excinfo:
        load_curriculum(root)

    error = excinfo.value
    assert error.path == root / "recipes" / "empty-tree.toml"
    assert "path" in error.field


def test_load_curriculum_rejects_lesson_missing_title(tmp_path: Path) -> None:
    lesson_toml = MINIMAL_LESSON.replace('title = "Finding files by name"\n', "")
    root = _write_curriculum(tmp_path, lesson_toml=lesson_toml)

    with pytest.raises(CurriculumError) as excinfo:
        load_curriculum(root)

    error = excinfo.value
    assert error.path == root / "lessons" / "finding-things.toml"
    assert error.field == "title"


def test_load_curriculum_rejects_lesson_missing_id(tmp_path: Path) -> None:
    lesson_toml = MINIMAL_LESSON.replace('id = "find-basics"\n', "")
    root = _write_curriculum(tmp_path, lesson_toml=lesson_toml)

    with pytest.raises(CurriculumError) as excinfo:
        load_curriculum(root)

    error = excinfo.value
    assert error.path == root / "lessons" / "finding-things.toml"
    assert error.field == "id"


def test_load_curriculum_rejects_lesson_missing_module(tmp_path: Path) -> None:
    lesson_toml = MINIMAL_LESSON.replace('module = "finding-things"\n', "")
    root = _write_curriculum(tmp_path, lesson_toml=lesson_toml)

    with pytest.raises(CurriculumError) as excinfo:
        load_curriculum(root)

    error = excinfo.value
    assert error.path == root / "lessons" / "finding-things.toml"
    assert error.field == "module"


def test_load_curriculum_rejects_lesson_missing_concept(tmp_path: Path) -> None:
    lesson_toml = MINIMAL_LESSON.replace(
        'concept = """\nfind walks a directory tree and filters entries by predicate.\n"""\n',
        "",
    )
    root = _write_curriculum(tmp_path, lesson_toml=lesson_toml)

    with pytest.raises(CurriculumError) as excinfo:
        load_curriculum(root)

    error = excinfo.value
    assert error.path == root / "lessons" / "finding-things.toml"
    assert error.field == "concept"


CURRICULUM_ROOT = Path(__file__).parent.parent / "terminal_teacher" / "curriculum"


def test_load_curriculum_loads_the_shipped_finding_things_lesson() -> None:
    curriculum = load_curriculum(CURRICULUM_ROOT)

    (lesson,) = curriculum.lessons
    assert lesson.module == "finding-things"
    assert len(lesson.exercises) >= 8

    for exercise in lesson.exercises:
        assert len(exercise.hints) >= 2, f"{exercise.id} needs at least two hints"
        assert len(exercise.should_fail) >= 1, f"{exercise.id} needs a should_fail command"


def test_shipped_finding_things_lesson_covers_every_required_tool() -> None:
    curriculum = load_curriculum(CURRICULUM_ROOT)

    (lesson,) = curriculum.lessons
    solutions = " ".join(exercise.solution for exercise in lesson.exercises)

    assert "find " in solutions
    assert "fd " in solutions
    assert "rg " in solutions
    assert "mdfind " in solutions
    assert "-size" in solutions
    assert "-mtime" in solutions
    assert "-C " in solutions
