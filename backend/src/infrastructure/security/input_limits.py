"""Bounds for free-form JSON in request models: depth, node count and string length.

Pydantic `dict`/`list` fields accept any size the body-size limit lets through; a deeply nested or
very wide structure still costs CPU and memory in the routes and workers that walk it. Use
`BoundedDict` (or `check_json`) on every free-form JSON field of an endpoint with a cost.
"""

from typing import Annotated, Any

from pydantic import AfterValidator, StringConstraints

MAX_JSON_DEPTH = 12
MAX_JSON_NODES = 20_000
MAX_JSON_STRING = 20_000
MAX_JSON_KEY = 200


def check_json(value: Any, *, max_depth: int = MAX_JSON_DEPTH, max_nodes: int = MAX_JSON_NODES,
               max_string: int = MAX_JSON_STRING) -> Any:
    """Raise ValueError when `value` is nested too deep, has too many nodes or too long strings.

    Iterative, so a hostile structure cannot exhaust the Python stack while being checked."""
    nodes = 0
    stack = [(value, 1)]
    while stack:
        item, depth = stack.pop()
        nodes += 1
        if nodes > max_nodes:
            raise ValueError(f"JSON has more than {max_nodes} values")
        if depth > max_depth:
            raise ValueError(f"JSON is nested deeper than {max_depth} levels")
        if isinstance(item, str):
            if len(item) > max_string:
                raise ValueError(f"JSON string longer than {max_string} characters")
        elif isinstance(item, dict):
            for key, child in item.items():
                if isinstance(key, str) and len(key) > MAX_JSON_KEY:
                    raise ValueError(f"JSON key longer than {MAX_JSON_KEY} characters")
                stack.append((child, depth + 1))
        elif isinstance(item, (list, tuple)):
            stack.extend((child, depth + 1) for child in item)
    return value


def _checked(value):
    return check_json(value)


BoundedDict = Annotated[dict[str, Any], AfterValidator(_checked)]
BoundedList = Annotated[list[Any], AfterValidator(_checked)]

ShortStr = Annotated[str, StringConstraints(max_length=240)]
