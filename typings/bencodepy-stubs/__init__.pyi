from collections.abc import Mapping, Sequence
from typing import TypeAlias

BencodeValue: TypeAlias = (
    bytes
    | str
    | int
    | bool
    | Sequence[BencodeValue]
    | Mapping[str, BencodeValue]
    | Mapping[bytes, BencodeValue]
    | Mapping[str | bytes, BencodeValue]
)

def bencode(value: BencodeValue) -> bytes: ...
def bdecode(value: bytes) -> BencodeValue: ...
