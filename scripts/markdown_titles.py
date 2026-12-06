"""Formatting helpers for Markdown-visible textbook titles."""

from __future__ import annotations

import re


_STD_QUALIFIED_IDENTIFIER = re.compile(
    r"std::\s*[A-Za-z_]\w*(?:::[A-Za-z_]\w*)*"
)
_THREAD_COLON = re.compile(r":(?=thread:)", re.IGNORECASE)


def markdown_title_text(value: str) -> str:
    value = _THREAD_COLON.sub(": ", value)
    match = _STD_QUALIFIED_IDENTIFIER.search(value)
    if match is None:
        value = value.replace("_", " ")
    else:
        value = (
            value[: match.start()].replace("_", " ")
            + match.group()
            + value[match.end() :].replace("_", " ")
        )
    return " ".join(value.split())
