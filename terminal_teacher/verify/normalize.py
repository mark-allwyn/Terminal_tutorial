"""Per-exercise output comparison rules.

Normalization defaults to exact match: with no rules, the replayed stdout is
compared byte for byte. The two opt-in rules are declared per exercise:

- ``sort_lines`` compares the set of output lines regardless of order, for
  tasks where several correct commands list the same files in a different
  order.
- ``ignore_trailing_whitespace`` strips trailing whitespace from each line.

The rules are applied to the user's output and the reference solution's output
identically, so a `should_fail` command can only slip through if it genuinely
produces the same normalized result as the reference.
"""

from __future__ import annotations

from collections.abc import Iterable

SORT_LINES = "sort_lines"
IGNORE_TRAILING_WHITESPACE = "ignore_trailing_whitespace"


def normalize_output(text: str, rules: Iterable[str]) -> str:
    """Return `text` transformed by `rules`; exact (unchanged) when empty.

    With no rules the text is returned unchanged, so the default is a true
    exact match including line endings. Once any rule applies, the text is
    split into lines (dropping a single trailing newline) before the rules
    transform it, so line-oriented rules have a stable set of lines to work
    on.
    """
    rule_set = frozenset(rules)
    if not rule_set:
        return text

    lines = text.splitlines()
    if IGNORE_TRAILING_WHITESPACE in rule_set:
        lines = [line.rstrip() for line in lines]
    if SORT_LINES in rule_set:
        lines = sorted(lines)
    return "\n".join(lines)
