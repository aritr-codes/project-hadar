"""Keyed deterministic RNG.

Random outcomes are functions of (master_seed, scope, tick, *semantic_keys).
No persistent stream state. Adding/reordering systems cannot perturb other
systems' rolls. Same key tuple always yields the same Random instance.
"""

import hashlib
import random
from typing import Union

from .entity import EntityHandle
from .errors import HadarError

RngKey = Union[int, str, EntityHandle, tuple]


def _canon(value: RngKey) -> bytes:
    if isinstance(value, bool):
        # bool is subclass of int; canonicalize separately
        return b"b1" if value else b"b0"
    if isinstance(value, int):
        return f"i:{value}".encode("utf-8")
    if isinstance(value, str):
        # Encode length to prevent collisions: ("ab","c") vs ("a","bc").
        return b"s:" + str(len(value)).encode() + b":" + value.encode("utf-8")
    if isinstance(value, EntityHandle):
        return f"e:{value.id}:{value.generation}".encode("utf-8")
    if isinstance(value, tuple):
        return b"(" + b"|".join(_canon(v) for v in value) + b")"
    raise HadarError(f"unsupported RNG key type: {type(value).__name__}")


def keyed_rng(master_seed: int, scope: str, tick: int, *keys: RngKey) -> random.Random:
    """Return a fresh Random keyed by (master_seed, scope, tick, *keys).

    Two calls with identical arguments yield Random instances that produce identical
    sequences. Calls with different arguments are statistically independent (collision
    probability is BLAKE2b-128 level).
    """
    parts = [
        f"m:{master_seed}".encode(),
        _canon(scope),
        _canon(tick),
        *(_canon(k) for k in keys),
    ]
    digest = hashlib.blake2b(b"\x1f".join(parts), digest_size=16).digest()
    seed = int.from_bytes(digest, "big")
    return random.Random(seed)


def keyed_uint64(master_seed: int, scope: str, tick: int, *keys: RngKey) -> int:
    """Cheaper variant: just the 64-bit hash, no Random instance."""
    parts = [
        f"m:{master_seed}".encode(),
        _canon(scope),
        _canon(tick),
        *(_canon(k) for k in keys),
    ]
    digest = hashlib.blake2b(b"\x1f".join(parts), digest_size=8).digest()
    return int.from_bytes(digest, "big")
