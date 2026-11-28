from collections.abc import Mapping, Sequence
from typing import TypeAlias

BencodeValue: TypeAlias = bytes | str | int | bool | Sequence[BencodeValue] | Mapping[str | bytes, BencodeValue]

def encode(value: BencodeValue) -> bytes: ...
def decode(value: bytes) -> BencodeValue: ...
