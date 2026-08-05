"""PTY session and hook-report side channel: the layer that owns the shell.

Hosts the learner's real zsh inside a PTY (`pty_session.py`) and generates
the wrapper/minimal zshrc plus the FIFO record protocol hooks report over
(`hooks.py`). Nothing in this package parses the PTY output stream to learn
what command ran; see `CONTEXT.md` for why.
"""

from __future__ import annotations
