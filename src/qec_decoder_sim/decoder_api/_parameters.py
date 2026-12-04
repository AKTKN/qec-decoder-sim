"""Shared validation and pickleable immutable JSON data."""

from __future__ import annotations

import hashlib
import json
import math
from collections.abc import Iterator, Mapping
from dataclasses import dataclass
from pathlib import Path
from typing import Any


@dataclass(frozen=True, slots=True, eq=False)
class _FrozenMapping(Mapping[str, Any]):
    """Small immutable and pickleable mapping for resolved scientific parameters."""

    _items: tuple[tuple[str, Any], ...]

    def __getitem__(self, key: str) -> Any:
        for name, value in self._items:
            if key == name:
                return value
        raise KeyError(key)

    def __iter__(self) -> Iterator[str]:
        return (key for key, _ in self._items)

    def __len__(self) -> int:
        return len(self._items)


def _freeze(value: Any, field: str, ancestors: frozenset[int] = frozenset()) -> Any:
    if isinstance(value, (Mapping, list, tuple)):
        if id(value) in ancestors:
            raise ValueError(f"{field} contains a recursive value")
        ancestors = ancestors | {id(value)}
    if isinstance(value, Mapping):
        if any(type(key) is not str for key in value):
            raise ValueError(f"{field} keys must be strings")
        return _FrozenMapping(
            tuple((key, _freeze(item, f"{field}.{key}", ancestors)) for key, item in value.items())
        )
    if isinstance(value, (list, tuple)):
        return tuple(_freeze(item, f"{field}[{i}]", ancestors) for i, item in enumerate(value))
    if value is None or type(value) in (str, bool, int):
        return value
    if type(value) is float and math.isfinite(value):
        return value
    raise ValueError(f"{field} must contain finite JSON-compatible values")


def _plain(value: Any) -> Any:
    if isinstance(value, Mapping):
        return {key: _plain(item) for key, item in value.items()}
    if isinstance(value, tuple):
        return [_plain(item) for item in value]
    if isinstance(value, Path):
        return str(value)
    return value


def _digest(value: Mapping[str, Any]) -> str:
    text = json.dumps(_plain(value), sort_keys=True, separators=(",", ":"), allow_nan=False)
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


def _mapping(
    value: Any, field: str, *, required: tuple[str, ...] = (), optional: tuple[str, ...] | None = ()
) -> Mapping[str, Any]:
    if not isinstance(value, Mapping) or any(type(key) is not str for key in value):
        raise ValueError(f"{field} must be a mapping with string keys")
    missing = set(required) - value.keys()
    if missing:
        raise ValueError(f"{field} is missing required keys: {', '.join(sorted(missing))}")
    if optional is not None:
        unknown = value.keys() - set(required) - set(optional)
        if unknown:
            raise ValueError(f"{field} has unknown keys: {', '.join(sorted(unknown))}")
    return value


def _sequence(value: Any, field: str, *, empty: bool = False) -> list[Any] | tuple[Any, ...]:
    if not isinstance(value, (list, tuple)) or (not empty and not value):
        raise ValueError(f"{field} must be {'a' if empty else 'a nonempty'} sequence")
    return value


def _int(value: Any, field: str, *, low: int = 1, high: int | None = None) -> int:
    if type(value) is not int or value < low or (high is not None and value > high):
        limits = f"in [{low}, {high}]" if high is not None else f">= {low}"
        raise ValueError(f"{field} must be an integer {limits}")
    return value


def _number(value: Any, field: str) -> float:
    if type(value) is int and abs(value) <= 2**53:
        return float(value)
    if type(value) is float and math.isfinite(value):
        return 0.0 if value == 0 else value
    raise ValueError(f"{field} must be a finite number")


def _bool(value: Any, field: str) -> bool:
    if type(value) is not bool:
        raise ValueError(f"{field} must be a boolean")
    return value
