"""Materialization, copying, and teardown of Sandboxes from Recipes.

`build_sandbox` is the public entry point for materialization; the other
public functions round out the Sandbox lifecycle described in CONTEXT.md.
"""

from terminal_teacher.sandbox.builder import (
    build_sandbox,
    copy_sandbox,
    sandbox_root,
    sweep_orphan_sandboxes,
    teardown_sandbox,
)
from terminal_teacher.sandbox.errors import SandboxError, SandboxEscapeError, SandboxRootError

__all__ = [
    "SandboxEscapeError",
    "SandboxError",
    "SandboxRootError",
    "build_sandbox",
    "copy_sandbox",
    "sandbox_root",
    "sweep_orphan_sandboxes",
    "teardown_sandbox",
]
