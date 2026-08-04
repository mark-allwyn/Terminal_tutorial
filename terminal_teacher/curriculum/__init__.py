"""Lesson and recipe schemas, the loader, and the shipped content.

`load_curriculum` is the public entry point; the dataclasses are exposed for
type annotations elsewhere, but tests assert through the loader, not them.
"""

from terminal_teacher.curriculum.errors import CurriculumError
from terminal_teacher.curriculum.loader import load_curriculum
from terminal_teacher.curriculum.models import (
    Curriculum,
    Exercise,
    Lesson,
    Recipe,
    RecipeDirectory,
    RecipeFile,
)

__all__ = [
    "Curriculum",
    "CurriculumError",
    "Exercise",
    "Lesson",
    "Recipe",
    "RecipeDirectory",
    "RecipeFile",
    "load_curriculum",
]
