"""Tests for what the floor plan says about airing a room."""

import json
from pathlib import Path

import pytest

from custom_components.smarthomeshop import air_geometry as geometry


def _square(size: float = 4000) -> list[dict[str, float]]:
    half = size / 2
    return [
        {"x1": -half, "y1": -half, "x2": half, "y2": -half},
        {"x1": half, "y1": -half, "x2": half, "y2": half},
        {"x1": half, "y1": half, "x2": -half, "y2": half},
        {"x1": -half, "y1": half, "x2": -half, "y2": -half},
    ]


def _room(room_id, x=0, y=0, *, windows=None, doors=None, floor=0, size=4000, **extra):
    return {
        "id": room_id,
        "name": room_id.title(),
        "walls": _square(size),
        "windows": windows or [],
        "doors": doors or [],
        "house": {"x": x, "y": y, "rotationDeg": 0, "floor": floor, "visible": True},
        **extra,
    }


_WINDOW = {"id": "w", "wallIndex": 0, "position": 0.5, "width": 1200, "height": 1000}
# A door in the middle of the right-hand wall (wall 1).
_DOOR_RIGHT = {"id": "d", "wallIndex": 1, "position": 0.5, "width": 900}


def test_area_and_volume_come_from_the_outline():
    room = _room("bedroom")
    assert geometry.floor_area(room) == pytest.approx(16)
    assert geometry.ceiling_height(room) == pytest.approx(2.45)
    assert geometry.room_volume(room) == pytest.approx(39.2)
    assert geometry.room_volume({**room, "ceilingHeightMm": 2600}) == pytest.approx(41.6)
    assert geometry.room_volume({"id": "x", "walls": []}) is None


def test_implausible_ceiling_heights_fall_back_to_the_default():
    assert geometry.ceiling_height({"ceilingHeightMm": 90}) == 2.45
    assert geometry.ceiling_height({"ceilingHeightMm": "high"}) == 2.45
    assert geometry.ceiling_height({"ceilingHeightMm": True}) == 2.45


def test_only_windows_that_open_carry_air():
    room = _room(
        "living",
        windows=[
            {**_WINDOW, "windowType": "open"},
            {**_WINDOW, "id": "tilt", "windowType": "tilt"},
            {**_WINDOW, "id": "fixed", "windowType": "fixed", "height": 2000},
            {"id": "broken", "width": "wide"},
        ],
    )
    opening = geometry.room_opening(room)
    assert opening.count == 2
    assert opening.area_m2 == pytest.approx(1.2 + 0.24)
    assert opening.height_m == pytest.approx(1.0)


def test_a_window_without_a_type_counts_as_one_that_opens():
    assert geometry.room_opening(_room("a", windows=[_WINDOW])).count == 1


def test_a_door_links_the_rooms_on_both_sides():
    rooms = [
        _room("bathroom", 0, 0, doors=[_DOOR_RIGHT]),
        _room("bedroom", 4100, 0),
        _room("attic", 4100, 0, floor=1),
        _room("shed", 20000, 0),
    ]
    assert geometry.room_neighbours(rooms) == {
        "bathroom": ["bedroom"],
        "bedroom": ["bathroom"],
        "attic": [],
        "shed": [],
    }


def test_a_door_in_a_turned_room_is_found_where_it_really_is():
    # Turned a quarter, wall 1 of the bathroom faces the room below it.
    bathroom = _room("bathroom", 0, 0, doors=[_DOOR_RIGHT])
    bathroom["house"]["rotationDeg"] = 90
    rooms = [bathroom, _room("below", 0, 4100), _room("right", 4100, 0)]
    assert geometry.room_neighbours(rooms)["bathroom"] == ["below"]


def test_rooms_without_a_place_in_the_house_have_no_neighbours():
    loose = {"id": "loose", "walls": _square(), "doors": [_DOOR_RIGHT]}
    assert geometry.room_neighbours([loose, _room("bedroom", 4100, 0)]) == {
        "loose": [],
        "bedroom": [],
    }


def test_a_room_without_a_window_is_aired_through_its_neighbour():
    rooms = [
        _room("bathroom", 0, 0, doors=[_DOOR_RIGHT]),
        _room("bedroom", 4100, 0, windows=[_WINDOW]),
    ]
    routes = geometry.airing_routes(rooms)
    assert routes["bedroom"] == geometry.AiringRoute(True, (), 0, "plan")
    assert routes["bathroom"] == geometry.AiringRoute(False, ("bedroom",), 1, "plan")


def test_a_hallway_in_between_is_passed_through():
    rooms = [
        _room("toilet", 0, 0, doors=[_DOOR_RIGHT]),
        _room("hall", 4100, 0, doors=[_DOOR_RIGHT]),
        _room("living", 8200, 0, windows=[_WINDOW]),
    ]
    routes = geometry.airing_routes(rooms)
    assert routes["hall"].via == ("living",)
    assert routes["toilet"] == geometry.AiringRoute(False, ("living",), 2, "plan")


def test_the_neighbour_with_the_largest_window_comes_first():
    left_door = {"id": "l", "wallIndex": 3, "position": 0.5, "width": 900}
    rooms = [
        _room("small", -4100, 0, windows=[{**_WINDOW, "width": 600}]),
        _room("hall", 0, 0, doors=[_DOOR_RIGHT, left_door]),
        _room("large", 4100, 0, windows=[{**_WINDOW, "width": 2400}]),
    ]
    assert geometry.airing_routes(rooms)["hall"].via == ("large", "small")


def test_a_plan_without_any_window_says_nothing_about_windows():
    rooms = [_room("bathroom", 0, 0, doors=[_DOOR_RIGHT]), _room("bedroom", 4100, 0)]
    routes = geometry.airing_routes(rooms)
    assert routes["bathroom"] == geometry.AiringRoute(True, (), 0, "assumed")
    assert routes["bedroom"] == geometry.AiringRoute(True, (), 0, "assumed")


def test_fixed_glazing_is_no_window_that_opens():
    fixed = {**_WINDOW, "windowType": "fixed"}
    # A plan whose only windows are fixed: the room with them has no way to
    # air it, and is not given an assumed window.
    rooms = [_room("studio", 0, 0, windows=[fixed])]
    assert geometry.room_opening(rooms[0]).drawn == 1
    assert geometry.airing_routes(rooms)["studio"] == geometry.AiringRoute(False, (), 0, "plan")
    assert geometry.windows_open_by_plan(rooms) == {"studio": False}
    # Next to a room with a window that opens, it is aired through that room.
    rooms = [_room("studio", 0, 0, windows=[fixed], doors=[_DOOR_RIGHT]), _room("bedroom", 4100, 0, windows=[_WINDOW])]
    assert geometry.airing_routes(rooms)["studio"] == geometry.AiringRoute(False, ("bedroom",), 1, "plan")
    # A room with no window drawn at all in such a plan is still taken for
    # an unfinished drawing.
    rooms = [_room("studio", 0, 0, windows=[fixed]), _room("cellar", 9000, 0)]
    assert geometry.airing_routes(rooms)["cellar"] == geometry.AiringRoute(True, (), 0, "assumed")
    # A save that ticks the room with only fixed glazing to air another room
    # through is refused the same way.
    rooms = [_room("studio", 0, 0, windows=[fixed], doors=[_DOOR_RIGHT]), _room("hall", 4100, 0)]
    assert geometry.closed_routes(rooms, {"hall": {"via_room_ids": ["studio"]}}) == {("hall", "studio")}


def _route_cases():
    path = Path(__file__).parent / "fixtures" / "air_routes.json"
    return json.loads(path.read_text(encoding="utf-8"))["cases"]


@pytest.mark.parametrize("case", _route_cases(), ids=lambda case: case["name"])
def test_the_route_cases_the_settings_share(case, monkeypatch):
    # The settings repeat the route search for choices that are not saved
    # yet. Their tests run these same cases, so both give the same route.
    rooms = [{"id": room["id"], "windows": room["windows"]} for room in case["rooms"]]
    doors = {room["id"]: room["doors"] for room in case["rooms"]}
    monkeypatch.setattr(geometry, "room_neighbours", lambda _rooms: doors)
    settings = {room["id"]: room["settings"] for room in case["rooms"] if "settings" in room}
    routes = geometry.airing_routes(rooms, settings)
    assert set(case["routes"]) == set(doors)
    for room, stored in zip(case["rooms"], rooms):
        # What the overview tells the settings about the windows of the room.
        opening = geometry.room_opening(stored)
        assert {
            "windows": opening.count,
            "windows_drawn": opening.drawn,
            "opening_area_m2": round(opening.area_m2, 2),
        } == room["plan"], room["id"]
        route = routes[room["id"]]
        assert {
            "has_window": route.has_window,
            "via": list(route.via),
            "doors_away": route.doors_away,
            "source": route.source,
        } == case["routes"][room["id"]], room["id"]


def test_a_windowless_room_without_a_way_out_is_assumed_to_have_a_window():
    rooms = [_room("cellar", 0, 0), _room("living", 9000, 0, windows=[_WINDOW])]
    assert geometry.airing_routes(rooms)["cellar"].source == "assumed"


def test_the_users_choice_beats_the_plan():
    rooms = [
        _room("bathroom", 0, 0, doors=[_DOOR_RIGHT]),
        _room("bedroom", 4100, 0, windows=[_WINDOW]),
        _room("office", 9000, 0, windows=[_WINDOW]),
    ]
    routes = geometry.airing_routes(
        rooms,
        {
            "bathroom": {"window_mode": "window"},
            "bedroom": {"window_mode": "none"},
            "office": {"via_room_ids": ["bathroom", "office", "gone"]},
        },
    )
    assert routes["bathroom"] == geometry.AiringRoute(True, (), 0, "setting")
    # The bedroom has no window by choice; the bathroom next to it now has one.
    assert routes["bedroom"] == geometry.AiringRoute(False, ("bathroom",), 1, "setting")
    assert routes["office"] == geometry.AiringRoute(False, ("bathroom",), 1, "setting")


def test_a_room_without_a_window_cannot_air_another():
    rooms = [
        _room("bathroom", 0, 0, doors=[_DOOR_RIGHT]),
        _room("bedroom", 4100, 0, windows=[_WINDOW]),
    ]
    # Choosing the windowless bathroom does nothing: the bedroom keeps its own window.
    routes = geometry.airing_routes(rooms, {"bedroom": {"via_room_ids": ["bathroom"]}})
    assert routes["bedroom"] == geometry.AiringRoute(True, (), 0, "plan")
    assert not routes["bedroom"].missing


def test_only_a_room_with_a_window_that_opens_can_air_another():
    rooms = [
        _room("bathroom", 0, 0, doors=[_DOOR_RIGHT]),
        _room("bedroom", 4100, 0, windows=[_WINDOW]),
        # No window drawn and no door: assumed to have a window of its own,
        # but no room to air another one through.
        _room("cellar", 0, 9000),
    ]
    assert geometry.airing_routes(rooms)["cellar"].source == "assumed"
    assert geometry.windows_open_by_plan(rooms) == {"bathroom": False, "bedroom": True, "cellar": False}
    ticked = {"bathroom": {"window_mode": "none", "via_room_ids": ["bedroom", "cellar"]}}
    assert geometry.closed_routes(rooms, ticked) == {("bathroom", "cellar")}
    assert geometry.airing_routes(rooms, ticked)["bathroom"].via == ("bedroom",)
    # In a plan without any window every room counts as having one.
    bare = [_room("bathroom", 0, 0, doors=[_DOOR_RIGHT]), _room("bedroom", 4100, 0)]
    assert geometry.windows_open_by_plan(bare) == {"bathroom": True, "bedroom": True}


def test_a_room_without_any_route_says_so():
    rooms = [_room("cellar", 0, 0), _room("living", 9000, 0, windows=[_WINDOW])]
    routes = geometry.airing_routes(rooms, {"cellar": {"window_mode": "none"}})
    assert routes["cellar"] == geometry.AiringRoute(False, (), 0, "setting")
    assert routes["cellar"].missing
    assert not routes["living"].missing


def test_capacity_of_a_room_with_its_own_window():
    room = _room("bedroom", windows=[_WINDOW], ceilingHeightMm=2600)
    route = geometry.AiringRoute(True, (), 0, "plan")
    volume, opening, slowdown = geometry.airing_capacity("bedroom", {"bedroom": room}, route)
    assert volume == pytest.approx(41.6)
    assert opening.area_m2 == pytest.approx(1.2)
    assert slowdown == 1.0


def test_capacity_without_plan_data_uses_an_ordinary_room():
    route = geometry.AiringRoute(True, (), 0, "assumed")
    volume, opening, slowdown = geometry.airing_capacity("x", {"x": {"id": "x"}}, route)
    assert volume == geometry.DEFAULT_ROOM_VOLUME_M3
    assert opening == geometry.DEFAULT_OPENING
    assert slowdown == 1.0


def test_capacity_through_a_neighbour_adds_its_air_and_slows_down():
    rooms = {
        "bathroom": _room("bathroom", size=2000),
        "bedroom": _room("bedroom", windows=[_WINDOW]),
    }
    route = geometry.AiringRoute(False, ("bedroom",), 1, "plan")
    volume, opening, slowdown = geometry.airing_capacity("bathroom", rooms, route)
    assert volume == pytest.approx(4 * 2.45 + 16 * 2.45)
    assert opening.area_m2 == pytest.approx(1.2)
    assert slowdown == pytest.approx(1.5)
    far = geometry.AiringRoute(False, ("bedroom",), 2, "plan")
    assert geometry.airing_capacity("bathroom", rooms, far)[2] == pytest.approx(2.25)
