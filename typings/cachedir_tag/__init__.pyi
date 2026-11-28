from pathlib import Path
from typing import Final

__all__ = [
    "CACHEDIR_TAG_FILENAME",
    "CACHEDIR_TAG_SIGNATURE",
    "contains_tag",
    "is_tagged",
    "tag",
]

CACHEDIR_TAG_FILENAME: Final[str]
CACHEDIR_TAG_SIGNATURE: Final[str]
CACHEDIR_TAG_TEMPLATE: Final[str]

def tag(directory: Path | str, application: str | None = ..., template: str = ...) -> None: ...
def is_tagged(directory: Path | str) -> bool: ...
def contains_tag(directory: Path | str) -> bool: ...
