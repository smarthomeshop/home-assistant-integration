"""What the floor plan says about airing a room.

The floor plan knows how large a room is, which windows it has and which
doors lead to other rooms. That is enough to estimate how fast a room
exchanges its air, and to find the way to air a room that has no window of
its own. Room records are in millimetres, relative to the room, placed in the
house by their `house` entry.
"""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass
import math
from typing import Any

DEFAULT_CEILING_HEIGHT_M = 2.45
DEFAULT_ROOM_VOLUME_M3 = 40.0
# The window a room is assumed to have when the plan does not show one.
DEFAULT_WINDOW_WIDTH_M = 1.0
DEFAULT_WINDOW_HEIGHT_M = 1.2

# The part of a window's size that carries air. A tilted window only opens a
# narrow gap along the top and the sides.
_OPENING_SHARE = {"open": 1.0, "tilt": 0.2, "fixed": 0.0}

# Two rooms drawn next to each other may leave the thickness of a wall
# between their outlines. A door this close to another room's wall leads to it.
_DOOR_REACH_MM = 450.0
# A room without a window is aired through rooms at most this many doors away.
_MAX_DOORS_AWAY = 2
# Air has to pass a door on its way, which slows the exchange down.
_PER_DOOR_SLOWDOWN = 1.5


@dataclass(frozen=True)
class Opening:
    """The windows one room can open, added together."""

    area_m2: float
    height_m: float
    count: int
    # Every window drawn, also those that do not open: a plan with only fixed
    # glazing still says where the windows are.
    drawn: int = 0


@dataclass(frozen=True)
class AiringRoute:
    """How a room gets fresh air.

    `via` lists the rooms whose windows to open when the room has none of its
    own. `source` tells where this comes from: "plan" (the floor plan shows
    it), "setting" (chosen by hand) or "assumed" (the plan does not say, so
    the room is treated as having an ordinary window).

    A room without a window of its own and without a room to air through has
    no route at all: `has_window` is False and `via` is empty.
    """

    has_window: bool
    via: tuple[str, ...]
    doors_away: int
    source: str

    @property
    def missing(self) -> bool:
        """Tell whether nothing is known that brings outdoor air into the room."""
        return not self.has_window and not self.via


def _number(value: Any) -> float | None:
    if isinstance(value, bool):
        return None
    try:
        number = float(value)
    except (TypeError, ValueError):
        return None
    return number if math.isfinite(number) else None


def room_outline(room: dict[str, Any]) -> list[tuple[float, float]]:
    """Return the corners of a room in millimetres, relative to the room."""
    corners: list[tuple[float, float]] = []
    for wall in room.get("walls") or []:
        if not isinstance(wall, dict):
            continue
        x, y = _number(wall.get("x1")), _number(wall.get("y1"))
        if x is not None and y is not None:
            corners.append((x, y))
    return corners


def floor_area(room: dict[str, Any]) -> float | None:
    """Return the floor area of a room in square metres."""
    corners = room_outline(room)
    if len(corners) < 3:
        return None
    doubled = 0.0
    for index, (x1, y1) in enumerate(corners):
        x2, y2 = corners[(index + 1) % len(corners)]
        doubled += x1 * y2 - x2 * y1
    area = abs(doubled) / 2 / 1_000_000
    return area if area > 0.5 else None


def ceiling_height(room: dict[str, Any]) -> float:
    """Return the ceiling height of a room in metres."""
    height = _number(room.get("ceilingHeightMm"))
    if height is None or not 1500 <= height <= 8000:
        return DEFAULT_CEILING_HEIGHT_M
    return height / 1000


def room_volume(room: dict[str, Any]) -> float | None:
    """Return the air volume of a room in cubic metres."""
    area = floor_area(room)
    return None if area is None else area * ceiling_height(room)


def room_opening(room: dict[str, Any]) -> Opening:
    """Return what the windows of a room can open, according to the plan."""
    area = 0.0
    tallest = 0.0
    count = 0
    drawn = 0
    for window in room.get("windows") or []:
        if not isinstance(window, dict):
            continue
        width, height = _number(window.get("width")), _number(window.get("height"))
        if width is None or height is None or width <= 0 or height <= 0:
            continue
        drawn += 1
        share = _OPENING_SHARE.get(str(window.get("windowType") or "open"), 1.0)
        if share <= 0:
            continue
        area += width / 1000 * height / 1000 * share
        tallest = max(tallest, height / 1000)
        count += 1
    return Opening(area_m2=area, height_m=tallest, count=count, drawn=drawn)


DEFAULT_OPENING = Opening(
    area_m2=DEFAULT_WINDOW_WIDTH_M * DEFAULT_WINDOW_HEIGHT_M,
    height_m=DEFAULT_WINDOW_HEIGHT_M,
    count=1,
)


def _placement(room: dict[str, Any]) -> tuple[float, float, float, int] | None:
    house = room.get("house")
    if not isinstance(house, dict):
        return None
    x, y = _number(house.get("x")), _number(house.get("y"))
    if x is None or y is None:
        return None
    rotation = _number(house.get("rotationDeg")) or 0.0
    floor = _number(house.get("floor")) or 0.0
    return x, y, math.radians(rotation), round(floor)


def _in_house(
    point: tuple[float, float], placement: tuple[float, float, float, int]
) -> tuple[float, float]:
    x, y, radians, _floor = placement
    cos, sin = math.cos(radians), math.sin(radians)
    return x + point[0] * cos - point[1] * sin, y + point[0] * sin + point[1] * cos


def _door_points(room: dict[str, Any]) -> list[tuple[float, float]]:
    """Return the middle of every door of a room, relative to the room."""
    walls = [wall for wall in room.get("walls") or [] if isinstance(wall, dict)]
    points: list[tuple[float, float]] = []
    for door in room.get("doors") or []:
        if not isinstance(door, dict):
            continue
        index = _number(door.get("wallIndex"))
        position = _number(door.get("position"))
        if index is None or position is None or not 0 <= int(index) < len(walls):
            continue
        wall = walls[int(index)]
        ends = [_number(wall.get(key)) for key in ("x1", "y1", "x2", "y2")]
        if any(value is None for value in ends):
            continue
        x1, y1, x2, y2 = ends  # type: ignore[misc]
        along = min(1.0, max(0.0, position))
        points.append((x1 + (x2 - x1) * along, y1 + (y2 - y1) * along))
    return points


def _distance_to_outline(
    point: tuple[float, float], outline: list[tuple[float, float]]
) -> float:
    best = math.inf
    for index, start in enumerate(outline):
        end = outline[(index + 1) % len(outline)]
        dx, dy = end[0] - start[0], end[1] - start[1]
        length_squared = dx * dx + dy * dy
        if length_squared <= 0:
            continue
        along = ((point[0] - start[0]) * dx + (point[1] - start[1]) * dy) / length_squared
        if not 0 <= along <= 1:
            # A door sits in a wall, not past its end.
            continue
        nearest = (start[0] + dx * along, start[1] + dy * along)
        best = min(best, math.hypot(point[0] - nearest[0], point[1] - nearest[1]))
    return best


def room_neighbours(rooms: list[dict[str, Any]]) -> dict[str, list[str]]:
    """Return for every room the rooms a door leads to."""
    placed: dict[str, tuple[tuple[float, float, float, int], list[tuple[float, float]]]] = {}
    for room in rooms:
        room_id = room.get("id")
        placement = _placement(room)
        outline = room_outline(room)
        if not room_id or placement is None or len(outline) < 3:
            continue
        placed[str(room_id)] = (
            placement,
            [_in_house(corner, placement) for corner in outline],
        )

    links: dict[str, set[str]] = {str(room["id"]): set() for room in rooms if room.get("id")}
    for room in rooms:
        room_id = str(room.get("id") or "")
        if room_id not in placed:
            continue
        placement, _outline = placed[room_id]
        for door in _door_points(room):
            point = _in_house(door, placement)
            for other_id, (other_placement, other_outline) in placed.items():
                if other_id == room_id or other_placement[3] != placement[3]:
                    continue
                if _distance_to_outline(point, other_outline) <= _DOOR_REACH_MM:
                    links[room_id].add(other_id)
                    links[other_id].add(room_id)
    return {room_id: sorted(found) for room_id, found in links.items()}


def airing_routes(
    rooms: list[dict[str, Any]],
    overrides: dict[str, dict[str, Any]] | None = None,
) -> dict[str, AiringRoute]:
    """Return for every room whether it has a window or how it is aired instead.

    `overrides` holds what the user chose per room: `window_mode` ("auto",
    "window" or "none") and `via_room_ids`.
    """
    overrides = overrides or {}
    known = {str(room["id"]): room for room in rooms if room.get("id")}
    openings = {room_id: room_opening(room) for room_id, room in known.items()}
    neighbours = room_neighbours(rooms)
    # Without a single window on the plan, the plan says nothing about windows.
    # Fixed glazing counts as a window drawn: the plan says it does not open.
    plan_shows_windows = any(opening.drawn for opening in openings.values())
    can_open = _can_open(openings, overrides, plan_shows_windows)

    def nearest_windows(room_id: str) -> tuple[tuple[str, ...], int]:
        return _nearest_windows(room_id, neighbours, openings, can_open)

    routes: dict[str, AiringRoute] = {}
    for room_id in known:
        choice = overrides.get(room_id, {})
        mode = str(choice.get("window_mode") or "auto")
        # A room chosen to air through only helps when a window opens there.
        chosen = tuple(
            str(other)
            for other in choice.get("via_room_ids") or []
            if str(other) in known and str(other) != room_id and can_open(str(other))
        )
        if mode == "window":
            routes[room_id] = AiringRoute(True, (), 0, "setting")
        elif chosen:
            routes[room_id] = AiringRoute(False, chosen, 1, "setting")
        elif mode == "none":
            via, doors_away = nearest_windows(room_id)
            routes[room_id] = AiringRoute(False, via, doors_away, "setting")
        elif openings[room_id].count:
            routes[room_id] = AiringRoute(True, (), 0, "plan")
        elif plan_shows_windows:
            via, doors_away = nearest_windows(room_id)
            if via:
                routes[room_id] = AiringRoute(False, via, doors_away, "plan")
            elif openings[room_id].drawn:
                # Only windows that do not open, and no room to air it
                # through: the plan says so, nothing is assumed.
                routes[room_id] = AiringRoute(False, (), 0, "plan")
            else:
                # No window drawn and no door to a room with one: more likely
                # an unfinished plan than a room that cannot be aired.
                routes[room_id] = AiringRoute(True, (), 0, "assumed")
        else:
            routes[room_id] = AiringRoute(True, (), 0, "assumed")
    return routes


def _nearest_windows(
    room_id: str,
    neighbours: dict[str, list[str]],
    openings: dict[str, Opening],
    can_open: Callable[[str], bool],
) -> tuple[tuple[str, ...], int]:
    """Return the nearest rooms behind the doors with a window that opens."""
    seen = {room_id}
    frontier = [room_id]
    for doors_away in range(1, _MAX_DOORS_AWAY + 1):
        reached = sorted(
            {
                other
                for current in frontier
                for other in neighbours.get(current, [])
                if other not in seen
            }
        )
        if not reached:
            break
        with_window = [other for other in reached if can_open(other)]
        if with_window:
            with_window.sort(key=lambda other: -openings[other].area_m2)
            return tuple(with_window), doors_away
        seen.update(reached)
        frontier = reached
    return (), 0


def door_routes(
    rooms: list[dict[str, Any]],
    overrides: dict[str, dict[str, Any]] | None = None,
) -> dict[str, tuple[str, ...]]:
    """Return per room the rooms its doors would air it through.

    That is the route a room gets when it has no window that opens and no
    room is chosen for it, also for a room that has one now: the settings
    use it to show what setting "No window that opens" would do.
    """
    overrides = overrides or {}
    known = {str(room["id"]): room for room in rooms if room.get("id")}
    openings = {room_id: room_opening(room) for room_id, room in known.items()}
    neighbours = room_neighbours(rooms)
    can_open = _can_open(
        openings, overrides, any(opening.drawn for opening in openings.values())
    )
    return {
        room_id: _nearest_windows(room_id, neighbours, openings, can_open)[0]
        for room_id in known
    }


def _can_open(
    openings: dict[str, Opening],
    overrides: dict[str, dict[str, Any]],
    plan_shows_windows: bool,
) -> Callable[[str], bool]:
    """Return whether a room has a window that opens, as set or drawn."""

    def can_open(room_id: str) -> bool:
        mode = str(overrides.get(room_id, {}).get("window_mode") or "auto")
        if mode == "window":
            return True
        if mode == "none":
            return False
        return openings[room_id].count > 0 or not plan_shows_windows

    return can_open


def windows_open_by_plan(rooms: list[dict[str, Any]]) -> dict[str, bool]:
    """Return per room whether a window opens there when it follows the plan.

    A window drawn there counts, and in a plan without any window every room
    counts. This decides which rooms another room can be aired through.
    """
    known = {str(room["id"]): room for room in rooms if room.get("id")}
    openings = {room_id: room_opening(room) for room_id, room in known.items()}
    can_open = _can_open(openings, {}, any(opening.drawn for opening in openings.values()))
    return {room_id: can_open(room_id) for room_id in known}


def closed_routes(
    rooms: list[dict[str, Any]],
    overrides: dict[str, dict[str, Any]] | None = None,
) -> set[tuple[str, str]]:
    """Return the rooms ticked to air a room through that have no window that opens.

    Pairs of (room, ticked room), for rooms without a window of their own;
    `airing_routes` passes such a choice over.
    """
    overrides = overrides or {}
    known = {str(room["id"]): room for room in rooms if room.get("id")}
    openings = {room_id: room_opening(room) for room_id, room in known.items()}
    can_open = _can_open(
        openings, overrides, any(opening.drawn for opening in openings.values())
    )
    return {
        (room_id, str(other))
        for room_id, choice in overrides.items()
        if room_id in known and not can_open(room_id)
        for other in choice.get("via_room_ids") or []
        if str(other) in known and str(other) != room_id and not can_open(str(other))
    }


def airing_capacity(
    room_id: str,
    rooms: dict[str, dict[str, Any]],
    route: AiringRoute,
) -> tuple[float, Opening, float]:
    """Return the volume to refresh, the opening doing it and a slowdown.

    For a room with a window that is its own volume and window. A room aired
    through others shares their windows, has their air to refresh as well and
    loses speed at every door on the way.
    """
    room = rooms.get(room_id, {})
    volume = room_volume(room) or DEFAULT_ROOM_VOLUME_M3
    if route.has_window or not route.via:
        # Without a route this is only a model for the numbers on the room:
        # the advice itself asks for a way to air the room instead.
        opening = room_opening(room)
        return volume, opening if opening.count else DEFAULT_OPENING, 1.0
    area = 0.0
    height = 0.0
    count = 0
    for other_id in route.via:
        other = rooms.get(other_id, {})
        opening = room_opening(other)
        if not opening.count:
            opening = DEFAULT_OPENING
        area += opening.area_m2
        height = max(height, opening.height_m)
        count += opening.count
        volume += room_volume(other) or DEFAULT_ROOM_VOLUME_M3
    slowdown = _PER_DOOR_SLOWDOWN ** max(1, route.doors_away)
    return volume, Opening(area_m2=area, height_m=height, count=count), slowdown
