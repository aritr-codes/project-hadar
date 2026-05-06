from dataclasses import fields, is_dataclass
from typing import Any, Protocol, runtime_checkable


@runtime_checkable
class Component(Protocol):
    """Marker protocol. Concrete components must be frozen dataclasses with slots.

    Component is pure data. Behavior lives in systems. Identity is the concrete
    class itself (one component-of-type per entity).
    """


def assert_component_shape(cls: type) -> None:
    """Validate that a class is a legal component: frozen dataclass with slots."""
    if not is_dataclass(cls):
        raise TypeError(f"{cls.__qualname__} is not a dataclass")
    params = getattr(cls, "__dataclass_params__", None)
    if params is None or not params.frozen:
        raise TypeError(f"{cls.__qualname__} must be frozen=True")
    if not getattr(cls, "__slots__", None) and "__slots__" not in cls.__dict__:
        # frozen dataclass with slots=True sets __slots__ in __dict__
        raise TypeError(f"{cls.__qualname__} must use slots=True")


def canonical_dict(component: Any) -> dict[str, Any]:
    """Sorted-key dict representation of a component for canonical serialization."""
    if not is_dataclass(component):
        raise TypeError(f"not a dataclass instance: {component!r}")
    return {f.name: getattr(component, f.name) for f in sorted(fields(component), key=lambda x: x.name)}
