"""Safe, explicit execution of a battery planner recommendation."""

from __future__ import annotations

import asyncio
from collections.abc import Awaitable, Callable
from datetime import UTC, datetime, timedelta
from typing import Any

import voluptuous as vol
from homeassistant.core import HomeAssistant, ServiceCall

from .battery_follow import (
    LEASE_SECONDS,
    UNVERIFIED_W,
    async_battery_call,
    battery_follower,
    power_factor,
    without_unusable_following,
)
from .battery_planner import (
    BATTERY_ACTIONS,
    CHARGE,
    DISCHARGE,
    FOLLOWING_ACTIONS,
    HOLD,
    SELF_USE,
    STORE_SOLAR,
    available_battery_actions,
    full_power_w,
    runs_at_full_power,
)
from .battery_watch import fixed_power_watch
from .const import DOMAIN, LOGGER
from .energy_guard import (
    BATTERY_OPPOSITE,
    DISPATCH_RESERVATION_SECONDS,
    SENSOR_OPPOSITE,
    SENSOR_UNSURE,
    battery_sensor_finding,
    battery_sensor_shows,
    compare_battery_sensor,
    energy_dispatch_lock,
    evaluate_battery_guard,
    fixed_command,
    grid_measurement,
    meter_and_battery_w,
    meter_blames,
    meter_has_to_decide,
    waiting_power_w,
    with_real_charge_power,
)
from .energy_intelligence import number

SERVICE_APPLY_RECOMMENDATION = "apply_battery_recommendation"
# How often a battery rests for a moment when it and its sensor disagree.
_MOST_SENSOR_TESTS = 5
# How often a check waits ten seconds more for a battery or sensor that is slow.
_MOST_WAITS = 6
# What the meter says this soon after a command may still be from before it.
_METER_DELAY = timedelta(seconds=15)


def _clamp(value: float, low: Any, high: Any) -> float:
    try:
        minimum = float(low)
    except (TypeError, ValueError):
        minimum = value
    try:
        maximum = float(high)
    except (TypeError, ValueError):
        maximum = value
    return max(minimum, min(maximum, value))


async def async_register_battery_services(hass: HomeAssistant) -> None:
    """Register the manual/automation-facing battery execution service."""
    if hass.services.has_service(DOMAIN, SERVICE_APPLY_RECOMMENDATION):
        return

    async def _journal(entry: dict[str, Any]) -> None:
        store = hass.data.get(DOMAIN, {}).get("store")
        if store is None:
            return
        try:
            await store.async_append_energy_journal(entry)
        except Exception:  # A journal failure must never make control unsafe.
            LOGGER.warning(
                "Could not persist Smart Energy decision journal", exc_info=True
            )

    async def _journal_practice(entry: dict[str, Any]) -> None:
        """Write down what would be sent, but only when it is something new."""
        store = hass.data.get(DOMAIN, {}).get("store")
        power = entry["target_power_w"] or 0
        for before in store.get_energy_journal(100) if store else []:
            if before.get("kind") != "execution":
                continue
            known = before.get("target_power_w") or 0
            if (
                before.get("status") == entry["status"]
                and before.get("action") == entry["action"]
                and abs(known - power) <= max(100, 0.1 * abs(power))
            ):
                return
            break
        await _journal(entry)

    def _turned_off() -> bool:
        """Whether Smart Energy was turned off while a command was prepared."""
        return not hass.services.has_service(DOMAIN, SERVICE_APPLY_RECOMMENDATION)

    def _verify_following(
        actual: float, config: dict[str, Any]
    ) -> tuple[str, str]:
        """Judge a battery that should keep the grid power near zero."""
        grid = grid_measurement(hass, config)
        if not grid.get("fresh"):
            return "unavailable", "The P1 meter gives no fresh reading"
        grid_w = float(grid.get("power_w") or 0.0)
        if abs(grid_w) <= 300:
            return "following", "Battery is following the house"
        limit = number(
            config.get("max_discharge_power" if grid_w > 0 else "charge_power"), 0.0
        )
        if limit and abs(actual) >= 0.8 * limit and (actual < 0) == (grid_w > 0):
            return "following", "Battery is following the house at its full power"
        soc_state = hass.states.get(str(config.get("soc_sensor") or ""))
        soc = number(soc_state.state) if soc_state is not None else None
        reserve = number(config.get("reserve_soc"), 15.0) or 0.0
        if soc is not None and (soc <= reserve + 2 if grid_w > 0 else soc >= 98):
            return (
                "following",
                "Battery is following the house and is now "
                + ("at its reserve" if grid_w > 0 else "full"),
            )
        return "not_following", "Battery does not follow the house yet"

    # Counts what was sent, so a check never judges a newer command, and how
    # often the battery stood still to find out whether its sensor is right.
    sent: dict[str, Any] = {"commands": 0, "tests": 0, "at": None, "again": False}

    def _other_way_w(asked_w: float | None, config: dict[str, Any]) -> float:
        """What this battery does when it takes a command the wrong way around."""
        other = DISCHARGE if (asked_w or 0.0) > 0 else CHARGE
        return abs(full_power_w(config, other))

    async def _readings_after(
        asked_w: float | None,
        config: dict[str, Any],
        before: tuple[float | None, float | None],
    ) -> tuple[float | None, float | None]:
        """Read the meter and the battery sensor some time after a command.

        A slow battery and a slow sensor get up to a minute more. A sensor that
        says the opposite always gets it, because it may only be late. The meter
        has to report after the sensor: what it said before that would blame the
        wrong one, time after time.
        """
        other_w = _other_way_w(asked_w, config)
        shown_at = None
        after = meter_and_battery_w(hass, config)
        # The same command once more changes nothing, so there is nothing to await.
        for _ in range(0 if sent["again"] else _MOST_WAITS):
            if after[1] is None:
                break
            if not battery_sensor_shows(asked_w, after[1], other_w):
                shown_at = None
            elif not meter_has_to_decide(hass, asked_w, after[1], other_w):
                break
            elif shown_at is None:
                shown_at = datetime.now(UTC)
            elif not asked_w and meter_blames(before, after):
                break
            await asyncio.sleep(10)
            after = meter_and_battery_w(hass, config, shown_at)
        return after

    async def _verify_follow_up(
        *,
        target_power_w: float,
        action: str,
        entity_id: str,
        config: dict[str, Any],
        explicit_action: str | None = None,
        before: tuple[float | None, float | None] = (None, None),
        go_on: Callable[[], Awaitable[None]] | None = None,
    ) -> None:
        """Verify that the mapped battery flow follows a sent command.

        ``before`` is what the meter and the battery sensor said until then, and
        ``go_on`` what to do after a rest that was only a test.
        """
        # A following battery gets a minute to settle on the house.
        command = sent["commands"]
        await asyncio.sleep(60 if action in FOLLOWING_ACTIONS else 30)
        if command != sent["commands"]:
            return
        is_number = config.get("control_kind") == "number"
        # A mode in which the battery chooses its own power has no target.
        own_choice = action in FOLLOWING_ACTIONS or (action == HOLD and not is_number)
        asked_w = None if own_choice else target_power_w
        after = await _readings_after(asked_w, config, before)
        if command != sent["commands"]:
            return
        actual = after[1]
        tolerance = max(250.0, abs(target_power_w) * 0.25)
        finding = compare_battery_sensor(
            hass,
            asked_w,
            before,
            after,
            other_w=_other_way_w(asked_w, config),
            repeated=sent["again"],
        )
        if finding != SENSOR_UNSURE:
            sent["tests"] = 0
        if finding == BATTERY_OPPOSITE and is_number:
            battery_follower(hass).found_reversed(entity_id, config)
        if go_on is not None:
            await go_on()
            return
        if actual is None:
            status = "unavailable"
            reason = "The power sensor of the battery gives no reading"
        elif action in FOLLOWING_ACTIONS:
            follower = battery_follower(hass)
            if follower.paused or follower.unchecked or action != SELF_USE:
                # Its power depends on the sun, the car, the reserve and the
                # check of plus and minus, so there is no single right value to
                # compare with.
                return
            status, reason = _verify_following(actual, config)
        elif action == "hold":
            status = "following" if abs(actual) <= tolerance else "not_following"
            reason = (
                "The battery rests"
                if status == "following"
                else "The battery does not rest yet"
            )
        elif finding:
            status = "not_following"
            reason = {
                SENSOR_UNSURE: (
                    "Your battery and its power sensor contradict each other. "
                    "Your P1 meter finds out which one is right"
                ),
                SENSOR_OPPOSITE: (
                    "The power sensor of your battery says the opposite. Read "
                    "the sensor the other way around on the Sources tab"
                ),
                BATTERY_OPPOSITE: "The battery does the opposite of what is asked",
            }[finding]
        elif action == "charge":
            status = (
                "following"
                if actual > 0 and abs(actual - target_power_w) <= tolerance
                else "not_following"
            )
            reason = (
                "The battery charges as asked"
                if status == "following"
                else "The battery does not charge as asked yet"
            )
        else:
            status = (
                "following"
                if actual < 0 and abs(actual - target_power_w) <= tolerance
                else "not_following"
            )
            reason = (
                "The battery supplies as asked"
                if status == "following"
                else "The battery does not supply as asked yet"
            )
        await _journal(
            {
                "kind": "verification",
                "mode": "automatic",
                "status": status,
                "action": action,
                "target_power_w": (
                    None if action in FOLLOWING_ACTIONS else round(target_power_w)
                ),
                "actual_power_w": round(actual) if actual is not None else None,
                "control_entity": entity_id,
                "reason": reason,
            }
        )
        if action not in (CHARGE, DISCHARGE):
            return
        testing = finding == SENSOR_UNSURE and None not in after
        if is_number and testing and sent["tests"] < _MOST_SENSOR_TESTS:
            # Standing still is the shortest way to see which one is right.
            sent["tests"] += 1
            await _decide_again(explicit_action, resting=True)

    async def _decide_again(
        explicit_action: str | None, *, resting: bool = False
    ) -> None:
        """Send a new command from a check, where nobody sees an error."""
        try:
            await _carry_out(explicit_action, resting=resting)
        except Exception:  # noqa: BLE001 - the next round tries again.
            LOGGER.warning("Could not check the battery", exc_info=True)

    async def _apply(call: ServiceCall) -> None:
        await _carry_out(call.data.get("action"))

    async def _carry_out(
        explicit_action: str | None, *, resting: bool = False
    ) -> None:
        store = hass.data.get(DOMAIN, {}).get("store")
        planner = hass.data.get(DOMAIN, {}).get("battery_plan")
        config = without_unusable_following(hass, store.get_battery() if store else {})
        if planner and not explicit_action and not resting:
            await planner.async_request_refresh()
        plan = (planner.data if planner else None) or {}
        action = HOLD if resting else explicit_action or plan.get("recommendation")
        mode = config.get("execution_mode") or (
            "automatic" if config.get("automatic_control") else "advice"
        )
        config = with_real_charge_power(hass, {**config, "execution_mode": mode})
        can_follow = SELF_USE in available_battery_actions(config)
        if action not in BATTERY_ACTIONS:
            if explicit_action:
                raise vol.Invalid("No actionable battery recommendation is available")
            # A missing or non-actionable plan must not leave the battery in
            # its last commanded state (it could sit charging from the grid
            # indefinitely). Following the house needs no prices, so that goes
            # on; a battery that cannot do that is held idle.
            action = SELF_USE if mode == "automatic" and can_follow else HOLD
            LOGGER.warning(
                "No actionable battery recommendation; falling back to %s", action
            )
        if not config.get("enabled"):
            raise vol.Invalid("Battery planning is disabled")
        if (
            action in FOLLOWING_ACTIONS
            and mode == "automatic"
            and action not in available_battery_actions(config)
        ):
            if explicit_action == STORE_SOLAR and can_follow:
                raise vol.Invalid(
                    "This battery can follow the house, but it has no way to "
                    "only store solar; use self_use or hold instead"
                )
            if explicit_action:
                raise vol.Invalid(
                    "The battery control has no way to follow the house; "
                    "turn it on in the battery settings first"
                )
            # The plan is older than the current settings.
            action = HOLD

        if action == HOLD or action in FOLLOWING_ACTIONS:
            # A following battery has no fixed power to check in advance.
            requested_power = 0.0
        elif explicit_action == CHARGE:
            requested_power = max(
                abs(number(config.get("charge_power"), 0.0) or 0.0),
                number(config.get("seen_charge_power"), 0.0) or 0.0,
            )
        elif explicit_action == DISCHARGE:
            requested_power = -abs(
                number(config.get("max_discharge_power"), 0.0) or 0.0
            )
        elif runs_at_full_power(config):
            # The plan may need less, but the battery takes everything it can.
            requested_power = full_power_w(config, action)
        else:
            requested_power = (
                number(plan.get("requested_power_w", plan.get("target_power_w")), 0.0)
                or 0.0
            )
        capacity_limit = number((plan.get("capacity_tariff") or {}).get("limit_w"))
        guard_config = dict(config)
        if (plan.get("capacity_tariff") or {}).get("enabled"):
            guard_config["grid_guard_enabled"] = True

        def evaluate_target(
            reserved_w: float = 0.0, reserved_phase_w: float = 0.0
        ) -> tuple[dict[str, Any], float, str]:
            if requested_power <= 0:
                # Use that has not started yet makes no room for selling.
                reserved_w = reserved_phase_w = 0.0
            live_guard = evaluate_battery_guard(
                hass,
                guard_config,
                requested_power,
                capacity_limit_w=capacity_limit,
                without_w=-reserved_w,
                without_phase_w=-reserved_phase_w,
            )
            allowed = number(live_guard.get("allowed_power_w"), requested_power) or 0.0
            guarded = (
                action
                if action in FOLLOWING_ACTIONS
                else "charge"
                if allowed > 0
                else "discharge"
                if allowed < 0
                else "hold"
            )
            live_guard["other_dispatch_reservation_w"] = round(reserved_w)
            live_guard["allowed_power_w"] = round(allowed)
            return live_guard, allowed, guarded

        guard, allowed_power, guarded_action = evaluate_target()

        if mode != "automatic":
            if resting:
                return
            await _journal_practice(
                {
                    "kind": "execution",
                    "mode": mode,
                    "status": "would_apply" if mode == "shadow" else "advice_only",
                    "action": guarded_action,
                    "requested_power_w": round(requested_power),
                    "target_power_w": (
                        None
                        if guarded_action in FOLLOWING_ACTIONS
                        else round(allowed_power)
                    ),
                    "guard_status": guard.get("status"),
                    "reason": (
                        "Practice run: no command was sent"
                        if mode == "shadow"
                        else "Advice only: no command was sent"
                    ),
                }
            )
            return

        entity_id = config.get("control_entity")
        kind = config.get("control_kind")
        if not entity_id or kind not in ("switch", "number", "select"):
            raise vol.Invalid("Configure a supported battery control entity first")
        state = hass.states.get(entity_id)
        if state is None:
            raise vol.Invalid(f"Battery control entity {entity_id} was not found")
        control_domain = str(entity_id).split(".", 1)[0]
        allowed_domains = {
            "switch": {"switch", "input_boolean"},
            "number": {"number"},
            "select": {"select"},
        }
        if control_domain not in allowed_domains[kind]:
            raise vol.Invalid(f"Configured {kind} control does not match {entity_id}")

        if kind == "number":
            minimum = number(state.attributes.get("min"))
            maximum = number(state.attributes.get("max"))
            if (minimum is not None and minimum > 0) or (
                maximum is not None and maximum < 0
            ):
                raise vol.Invalid(
                    "The selected power number cannot represent the safe idle value 0"
                )

        if _turned_off():
            return
        follower = battery_follower(hass)
        watch = fixed_power_watch(hass)
        if action in FOLLOWING_ACTIONS and kind == "number":
            watch.stop()
            domain_data = hass.data.setdefault(DOMAIN, {})
            domain_data.pop("battery_dispatch_reservation", None)
            domain_data.pop("battery_fixed_command", None)
            if await follower.async_follow_power(action, entity_id, config):
                await _journal(
                    {
                        "kind": "execution",
                        "mode": mode,
                        "status": "sent",
                        "action": action,
                        "target_power_w": None,
                        "control_entity": entity_id,
                        "guard_status": guard.get("status"),
                        "reason": "The battery now follows the live P1 reading",
                    }
                )
                sent["commands"] += 1
                hass.async_create_background_task(
                    _verify_follow_up(
                        target_power_w=0.0,
                        action=action,
                        entity_id=entity_id,
                        config=config,
                    ),
                    f"{DOMAIN}_battery_command_verification",
                )
            return
        if action == SELF_USE and kind == "select":
            await follower.async_follow_option(
                entity_id,
                config,
                self_use_option=config["self_use_option"],
                idle_option=config.get("idle_option"),
            )

        # What the battery does when it may not charge or discharge now.
        rest = (
            HOLD
            if HOLD in available_battery_actions(config) or kind == "number"
            else SELF_USE
        )
        limited = False
        followed = None
        full_power_only = kind in ("switch", "select") or bool(
            config.get("full_power_only")
        )
        async with energy_dispatch_lock(hass):
            if _turned_off():
                return
            if not (action == SELF_USE and kind == "select"):
                steered_w = follower.power_w
                followed = follower.hand_over()
                now_set = hass.states.get(entity_id)
                if steered_w is not None and now_set is not None:
                    # It still runs at this power until the new command.
                    hass.data.setdefault(DOMAIN, {})["battery_fixed_command"] = {
                        "sent_w": steered_w,
                        "entity_id": entity_id,
                        "shows": number(now_set.state),
                        "at": datetime.now(UTC).isoformat(),
                    }
            # Re-evaluate under the household dispatch lock and include all
            # unresolved Smart Load and EV demand before writing hardware.
            guard, allowed_power, guarded_action = evaluate_target(
                *waiting_power_w(hass)
            )
            # A switch or select cannot express a reduced power, and neither can
            # a number in percent. Holding is safer than enabling full power
            # after the guard limited a request.
            if full_power_only and abs(requested_power) - abs(allowed_power) >= 1:
                limited = True
                action = rest
                allowed_power = 0.0
            else:
                action = guarded_action
                if full_power_only:
                    allowed_power = requested_power
            if kind == "switch" and action not in (CHARGE, SELF_USE):
                action = rest
                allowed_power = 0.0
            if action in (CHARGE, DISCHARGE) and (
                follower.is_reversed(entity_id)
                if kind == "number"
                else battery_sensor_finding(hass) == BATTERY_OPPOSITE
            ):
                limited = kind != "number"
                action = rest if limited else HOLD
                allowed_power = 0.0
                guard = {
                    **guard,
                    "reason": (
                        "The battery seems to do the opposite of what is asked, so it rests"
                    ),
                }

            if (
                kind == "number"
                and allowed_power < -UNVERIFIED_W
                and config.get("follow_house")
                and not follower.is_verified(entity_id)
            ):
                # With plus and minus swapped it would charge instead, on top
                # of what the house already takes from the main fuse.
                allowed_power = -UNVERIFIED_W
                guard = {
                    **guard,
                    "reason": (
                        "The battery is not checked yet, so it sells at 1000 W at most"
                    ),
                }

            domain_data = hass.data.setdefault(DOMAIN, {})
            if allowed_power > 0:
                # Publish the reservation before the hardware call. If the
                # call raises, its outcome is uncertain and the reservation is
                # intentionally retained until expiry.
                dispatched_at = datetime.now(UTC)
                domain_data["battery_dispatch_reservation"] = {
                    "expected_power_w": round(allowed_power),
                    "commanded_at": dispatched_at.isoformat(),
                    "reservation_until": (
                        dispatched_at + timedelta(seconds=DISPATCH_RESERVATION_SECONDS)
                    ).isoformat(),
                }
            else:
                domain_data.pop("battery_dispatch_reservation", None)

            already_there = False
            asked_w = allowed_power
            before = meter_and_battery_w(
                hass, config, sent["at"] and sent["at"] + _METER_DELAY
            )
            running = fixed_command(hass)
            try:
                if kind == "switch":
                    service = "turn_on" if action == "charge" else "turn_off"
                    shows = "on"
                    already_there = state.state == "off"
                    await async_battery_call(
                        hass, control_domain, service, {"entity_id": entity_id}
                    )
                elif kind == "number":
                    cap = (
                        abs(float(config.get("charge_power") or 0))
                        if allowed_power > 0
                        else abs(float(config.get("max_discharge_power") or 0))
                    )
                    value = allowed_power
                    if cap:
                        value = max(-cap, min(cap, value))
                    # Some batteries take their power in kW instead of W, or
                    # supply with a positive number. In percent or ampere the
                    # number stops at its own limit.
                    factor = power_factor(state, config)
                    # Adding zero turns a negative zero into a normal one.
                    value = 0.0 + _clamp(
                        value / factor,
                        state.attributes.get("min"),
                        state.attributes.get("max"),
                    )
                    await async_battery_call(
                        hass,
                        "number",
                        "set_value",
                        {"entity_id": entity_id, "value": value},
                    )
                    shows = value
                    if not (full_power_only and value):
                        allowed_power = value * factor
                    if value * factor > 0:
                        domain_data["battery_dispatch_reservation"][
                            "expected_power_w"
                        ] = round(allowed_power)
                    else:
                        domain_data.pop("battery_dispatch_reservation", None)
                else:
                    option = config.get(f"{action}_option")
                    if action == HOLD or follower.paused:
                        # Without an idle mode the battery is safest in its
                        # own self-use mode: it never buys or sells by itself.
                        option = config.get("idle_option") or config.get(
                            "self_use_option"
                        )
                    if not option:
                        raise vol.Invalid(f"No select option configured for {action}")
                    already_there = state.state == option
                    shows = option
                    await async_battery_call(
                        hass,
                        "select",
                        "select_option",
                        {"entity_id": entity_id, "option": option},
                    )
            except Exception as err:
                await _journal(
                    {
                        "kind": "execution",
                        "mode": mode,
                        "status": "failed",
                        "action": action,
                        "target_power_w": round(allowed_power),
                        "control_entity": entity_id,
                        "guard_status": guard.get("status"),
                        "reason": str(err),
                    }
                )
                follower.take_back(followed)
                raise
            sent["at"] = datetime.now(UTC)
            sent_at = sent["at"].isoformat()
            same = (
                running.get("entity_id") == entity_id
                and running.get("power_w") is not None
                and abs(running["sent_w"] - allowed_power) < 1
            )
            sent["again"] = same
            domain_data["battery_fixed_command"] = (
                {
                    "power_w": asked_w,
                    "sent_w": allowed_power,
                    "entity_id": entity_id,
                    "shows": shows,
                    "at": sent_at,
                    # Repeating it is nothing new for the battery.
                    "since": running.get("since", sent_at) if same else sent_at,
                }
                if action in (CHARGE, DISCHARGE)
                else None
            )
            if action in (CHARGE, DISCHARGE) and not _turned_off():
                fixed_action = action

                def outdated(age: float) -> bool:
                    """Whether the plan went on, and nobody passed that on."""
                    now_planned = (planner.data if planner else None) or {}
                    return (
                        not explicit_action
                        and age > LEASE_SECONDS
                        and now_planned.get("recommendation") != fixed_action
                    )

                async def finish() -> None:
                    await _journal(
                        {
                            "kind": "execution",
                            "mode": mode,
                            "status": "unavailable",
                            "action": fixed_action,
                            "control_entity": entity_id,
                            "reason": (
                                "The planner stopped sending decisions, so the "
                                "battery rests"
                            ),
                        }
                    )
                    await _carry_out(
                        SELF_USE
                        if kind == "select" and config.get("self_use_option")
                        else HOLD
                    )

                watch.start(
                    allowed_power,
                    allowed_w=lambda: evaluate_target()[1],
                    again=lambda: _carry_out(explicit_action),
                    outdated=outdated,
                    finish=finish,
                )
            else:
                watch.stop()
        if action in FOLLOWING_ACTIONS and already_there and not limited:
            # The same decision is repeated all day long. It is sent again for
            # certainty, but there is nothing new to write down or to verify.
            return
        reason = guard.get("reason")
        if action in FOLLOWING_ACTIONS and not limited:
            reason = "The battery follows the house by itself"
        elif action == HOLD and not requested_power:
            # Zero always fits, so the check has nothing to tell. The plan has.
            planned = not explicit_action and (
                plan.get("recommendation") not in FOLLOWING_ACTIONS
            )
            reason = (planned and plan.get("reason")) or "The battery rests"
        if resting:
            reason = (
                "The battery rests for a moment to find out whether its power "
                "sensor is right"
            )
        await _journal(
            {
                "kind": "execution",
                "mode": mode,
                "status": "sent",
                "action": action,
                "requested_power_w": round(requested_power),
                "target_power_w": (
                    None if action in FOLLOWING_ACTIONS else round(allowed_power)
                ),
                "control_entity": entity_id,
                "guard_status": guard.get("status"),
                "reason": reason,
            }
        )
        sent["commands"] += 1
        hass.async_create_background_task(
            _verify_follow_up(
                target_power_w=allowed_power,
                action=action,
                entity_id=entity_id,
                config=config,
                explicit_action=explicit_action,
                before=before,
                go_on=(lambda: _decide_again(explicit_action)) if resting else None,
            ),
            f"{DOMAIN}_battery_command_verification",
        )
        LOGGER.info("Applied battery planner action %s to %s", action, entity_id)

    hass.services.async_register(
        DOMAIN,
        SERVICE_APPLY_RECOMMENDATION,
        _apply,
        schema=vol.Schema(
            {vol.Optional("action"): vol.In(list(BATTERY_ACTIONS))}
        ),
    )
