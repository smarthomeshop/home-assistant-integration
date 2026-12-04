"""The texts of the air advice notifications, in the five panel languages."""

from __future__ import annotations

from typing import Any

LANGUAGES = ("en", "nl", "de", "fr", "es")

_TEXT: dict[str, dict[str, str]] = {
    "en": {
        "recommend_title": "{room}: time to air",
        "enough_title": "{room}: aired enough",
        "time_title": "{room}: airing time is over",
        "close_title": "{room}: close {the_window}",
        "co2": "CO2 is at {co2} ppm.",
        "stale": "The air is getting stale.",
        "humidity": "Humidity is {humidity}% and the air outside is drier.",
        "humidity_only": "Humidity is {humidity}%.",
        "warm": "It is {temperature}° in the room.",
        "mould": "Over the past day the humidity near the coldest wall was about {surface}%. If it stays that high, mould can grow.",
        "cooling": "It is cooler outside ({outdoor}°).",
        "duration_one": "1 minute",
        "duration_many": "{minutes} minutes",
        "open": "Open {window} for about {duration}.",
        "open_briefly": "Open {window} for only {duration}: {why}",
        "open_cooling": "Open {window} for as long as it stays cooler outside.",
        "open_cooling_check": "Open {window} once it is cooler outside than inside.",
        "open_via": "Open {window} in {via} for about {duration} and {keep_door}.",
        "open_via_briefly": "Open {window} in {via} for only {duration} and {keep_door}: {why}",
        "open_cooling_via": "Open {window} in {via} and {keep_door} for as long as it stays cooler outside.",
        "open_cooling_check_via": "Open {window} in {via} and {keep_door} once it is cooler outside than inside.",
        "why_humid": "the air outside is more humid.",
        "why_hot": "it is warmer outside.",
        "why_dry": "the room is already dry.",
        "why_cold": "longer would cool the room too far.",
        "enough": "The air is fresh again. You can close {the_window}.",
        "enough_co2": "CO2 is down to {co2} ppm. You can close {the_window}.",
        "enough_time": "The planned airing time is over. You can close {the_window}.",
        "close_cooled": "The room has cooled by {cooled}°. Close {the_window} to keep the warmth in.",
        "close_long": "Aired for {elapsed} minutes while the heating is on. Close {the_window} to keep the warmth in.",
        "close_heat": "It is warmer outside than inside now. Close {the_window} to keep the heat out.",
        "close_limit": "Close {the_window} now so the room does not cool down too far. Air again a little later.",
        "later_title": "{room}: air once it is cooler outside",
        "cool_title": "{room}: cool enough",
        "enough_cool": "The room is down to {temperature}°. You can close {the_window}.",
        "close_cooled_from": "{other} has cooled by {cooled}°. Close {the_window} to keep the warmth in.",
        "close_limit_from": "Close {the_window} now so {other} does not cool down too far. Air again a little later.",
        "test_title": "SmartHomeShop: test message",
        "test": "Air advice messages reach this phone.",
        "done": "Aired",
        "snooze": "Pause 1 hour",
        "and": "and",
        "a_window": "a window",
        "the_windows": "the windows",
        "the_window": "the window",
        "in_room": "{what} in {via}",
        "keep_door": "keep the door open",
        "keep_doors": "keep the doors open",
    },
    "nl": {
        "recommend_title": "{room}: tijd om te luchten",
        "enough_title": "{room}: genoeg gelucht",
        "time_title": "{room}: de luchttijd is om",
        "close_title": "{room}: doe {the_window} dicht",
        "co2": "CO2 staat op {co2} ppm.",
        "stale": "De lucht wordt muf.",
        "humidity": "De luchtvochtigheid is {humidity}% en de buitenlucht is droger.",
        "humidity_only": "De luchtvochtigheid is {humidity}%.",
        "warm": "Het is {temperature}° in de kamer.",
        "mould": "Het afgelopen etmaal was de luchtvochtigheid bij de koudste muur ongeveer {surface}%. Blijft dat zo, dan kan er schimmel groeien.",
        "cooling": "Buiten is het koeler ({outdoor}°).",
        "duration_one": "1 minuut",
        "duration_many": "{minutes} minuten",
        "open": "Zet {window} ongeveer {duration} open.",
        "open_briefly": "Zet {window} maar {duration} open: {why}",
        "open_cooling": "Zet {window} open zolang het buiten koeler blijft.",
        "open_cooling_check": "Zet {window} open zodra het buiten koeler is dan binnen.",
        "open_via": "Zet {window} in {via} ongeveer {duration} open en {keep_door}.",
        "open_via_briefly": "Zet {window} in {via} maar {duration} open en {keep_door}: {why}",
        "open_cooling_via": "Zet {window} in {via} open en {keep_door} zolang het buiten koeler blijft.",
        "open_cooling_check_via": "Zet {window} in {via} open en {keep_door} zodra het buiten koeler is dan binnen.",
        "why_humid": "de buitenlucht is vochtiger.",
        "why_hot": "buiten is het warmer.",
        "why_dry": "de kamer is al droog.",
        "why_cold": "langer koelt de kamer te ver af.",
        "enough": "De lucht is weer fris. Je kunt {the_window} dichtdoen.",
        "enough_co2": "CO2 is gezakt naar {co2} ppm. Je kunt {the_window} dichtdoen.",
        "enough_time": "De geplande luchttijd is voorbij. Je kunt {the_window} dichtdoen.",
        "close_cooled": "De kamer is {cooled}° afgekoeld. Doe {the_window} dicht om de warmte binnen te houden.",
        "close_long": "Al {elapsed} minuten gelucht terwijl de verwarming aan is. Doe {the_window} dicht om de warmte binnen te houden.",
        "close_heat": "Buiten is het nu warmer dan binnen. Doe {the_window} dicht om de warmte buiten te houden.",
        "close_limit": "Doe {the_window} nu dicht, zodat de kamer niet te ver afkoelt. Lucht straks nog een keer.",
        "later_title": "{room}: lucht zodra het buiten koeler is",
        "cool_title": "{room}: koel genoeg",
        "enough_cool": "De kamer is gezakt naar {temperature}°. Je kunt {the_window} dichtdoen.",
        "close_cooled_from": "{other} is {cooled}° afgekoeld. Doe {the_window} dicht om de warmte binnen te houden.",
        "close_limit_from": "Doe {the_window} nu dicht, zodat {other} niet te ver afkoelt. Lucht straks nog een keer.",
        "test_title": "SmartHomeShop: testbericht",
        "test": "Meldingen van luchtadvies komen aan op deze telefoon.",
        "done": "Gelucht",
        "snooze": "1 uur pauzeren",
        "and": "en",
        "a_window": "een raam",
        "the_windows": "de ramen",
        "the_window": "het raam",
        "in_room": "{what} in {via}",
        "keep_door": "laat de deur openstaan",
        "keep_doors": "laat de deuren openstaan",
    },
    "de": {
        "recommend_title": "{room}: Zeit zum Lüften",
        "enough_title": "{room}: genug gelüftet",
        "time_title": "{room}: Lüftzeit ist um",
        "close_title": "{room}: {the_window} schließen",
        "co2": "CO2 liegt bei {co2} ppm.",
        "stale": "Die Luft wird stickig.",
        "humidity": "Die Luftfeuchtigkeit beträgt {humidity}% und die Außenluft ist trockener.",
        "humidity_only": "Die Luftfeuchtigkeit beträgt {humidity}%.",
        "warm": "Im Raum sind es {temperature}°.",
        "mould": "Am vergangenen Tag lag die Luftfeuchtigkeit an der kältesten Wand bei etwa {surface}%. Bleibt das so, kann sich Schimmel bilden.",
        "cooling": "Draußen ist es kühler ({outdoor}°).",
        "duration_one": "1 Minute",
        "duration_many": "{minutes} Minuten",
        "open": "Öffnen Sie {window} für etwa {duration}.",
        "open_briefly": "Öffnen Sie {window} nur {duration}: {why}",
        "open_cooling": "Öffnen Sie {window}, solange es draußen kühler bleibt.",
        "open_cooling_check": "Öffnen Sie {window}, sobald es draußen kühler ist als drinnen.",
        "open_via": "Öffnen Sie {window} in {via} für etwa {duration} und {keep_door}.",
        "open_via_briefly": "Öffnen Sie {window} in {via} nur {duration} und {keep_door}: {why}",
        "open_cooling_via": "Öffnen Sie {window} in {via} und {keep_door}, solange es draußen kühler bleibt.",
        "open_cooling_check_via": "Öffnen Sie {window} in {via} und {keep_door}, sobald es draußen kühler ist als drinnen.",
        "why_humid": "die Außenluft ist feuchter.",
        "why_hot": "draußen ist es wärmer.",
        "why_dry": "der Raum ist bereits trocken.",
        "why_cold": "länger würde den Raum zu stark auskühlen.",
        "enough": "Die Luft ist wieder frisch. Sie können {the_window} schließen.",
        "enough_co2": "CO2 ist auf {co2} ppm gesunken. Sie können {the_window} schließen.",
        "enough_time": "Die geplante Lüftzeit ist vorbei. Sie können {the_window} schließen.",
        "close_cooled": "Der Raum ist um {cooled}° abgekühlt. Schließen Sie {the_window}, damit die Wärme drin bleibt.",
        "close_long": "Seit {elapsed} Minuten gelüftet, während die Heizung läuft. Schließen Sie {the_window}, damit die Wärme drin bleibt.",
        "close_heat": "Draußen ist es jetzt wärmer als drinnen. Schließen Sie {the_window}, damit die Hitze draußen bleibt.",
        "close_limit": "Schließen Sie {the_window} jetzt, damit der Raum nicht zu stark auskühlt. Lüften Sie etwas später noch einmal.",
        "later_title": "{room}: lüften, sobald es draußen kühler ist",
        "cool_title": "{room}: kühl genug",
        "enough_cool": "Der Raum ist auf {temperature}° gesunken. Sie können {the_window} schließen.",
        "close_cooled_from": "{other} ist um {cooled}° abgekühlt. Schließen Sie {the_window}, damit die Wärme drin bleibt.",
        "close_limit_from": "Schließen Sie {the_window} jetzt, damit {other} nicht zu stark auskühlt. Lüften Sie etwas später noch einmal.",
        "test_title": "SmartHomeShop: Testnachricht",
        "test": "Benachrichtigungen der Lüftungsempfehlung kommen auf diesem Telefon an.",
        "done": "Gelüftet",
        "snooze": "1 Stunde pausieren",
        "and": "und",
        "a_window": "ein Fenster",
        "the_windows": "die Fenster",
        "the_window": "das Fenster",
        "in_room": "{what} in {via}",
        "keep_door": "lassen Sie die Tür offen",
        "keep_doors": "lassen Sie die Türen offen",
    },
    "fr": {
        "recommend_title": "{room} : il est temps d'aérer",
        "enough_title": "{room} : assez aéré",
        "time_title": "{room} : temps d'aération écoulé",
        "close_title": "{room} : fermez {the_window}",
        "co2": "Le CO2 est à {co2} ppm.",
        "stale": "L'air devient vicié.",
        "humidity": "L'humidité est de {humidity}% et l'air extérieur est plus sec.",
        "humidity_only": "L'humidité est de {humidity}%.",
        "warm": "Il fait {temperature}° dans la pièce.",
        "mould": "Ces dernières 24 heures, l'humidité près du mur le plus froid était d'environ {surface}%. Si cela dure, de la moisissure peut se former.",
        "cooling": "Il fait plus frais dehors ({outdoor}°).",
        "duration_one": "1 minute",
        "duration_many": "{minutes} minutes",
        "open": "Ouvrez {window} pendant environ {duration}.",
        "open_briefly": "Ouvrez {window} seulement {duration} : {why}",
        "open_cooling": "Ouvrez {window} tant qu'il fait plus frais dehors.",
        "open_cooling_check": "Ouvrez {window} dès qu'il fait plus frais dehors que dedans.",
        "open_via": "Ouvrez {window} dans {via} pendant environ {duration} et {keep_door}.",
        "open_via_briefly": "Ouvrez {window} dans {via} seulement {duration} et {keep_door} : {why}",
        "open_cooling_via": "Ouvrez {window} dans {via} et {keep_door} tant qu'il fait plus frais dehors.",
        "open_cooling_check_via": "Ouvrez {window} dans {via} et {keep_door} dès qu'il fait plus frais dehors que dedans.",
        "why_humid": "l'air extérieur est plus humide.",
        "why_hot": "il fait plus chaud dehors.",
        "why_dry": "la pièce est déjà sèche.",
        "why_cold": "plus longtemps refroidirait trop la pièce.",
        "enough": "L'air est de nouveau frais. Vous pouvez fermer {the_window}.",
        "enough_co2": "Le CO2 est descendu à {co2} ppm. Vous pouvez fermer {the_window}.",
        "enough_time": "La durée d'aération prévue est écoulée. Vous pouvez fermer {the_window}.",
        "close_cooled": "La pièce a perdu {cooled}°. Fermez {the_window} pour garder la chaleur.",
        "close_long": "Aération depuis {elapsed} minutes alors que le chauffage fonctionne. Fermez {the_window} pour garder la chaleur.",
        "close_heat": "Il fait maintenant plus chaud dehors que dedans. Fermez {the_window} pour garder la chaleur dehors.",
        "close_limit": "Fermez {the_window} maintenant pour que la pièce ne refroidisse pas trop. Aérez de nouveau un peu plus tard.",
        "later_title": "{room} : aérez quand il fera plus frais dehors",
        "cool_title": "{room} : assez frais",
        "enough_cool": "La pièce est descendue à {temperature}°. Vous pouvez fermer {the_window}.",
        "close_cooled_from": "{other} a perdu {cooled}°. Fermez {the_window} pour garder la chaleur.",
        "close_limit_from": "Fermez {the_window} maintenant pour que {other} ne refroidisse pas trop. Aérez de nouveau un peu plus tard.",
        "test_title": "SmartHomeShop : message de test",
        "test": "Les notifications du conseil d'aération arrivent sur ce téléphone.",
        "done": "Aéré",
        "snooze": "Pause d'une heure",
        "and": "et",
        "a_window": "une fenêtre",
        "the_windows": "les fenêtres",
        "the_window": "la fenêtre",
        "in_room": "{what} dans {via}",
        "keep_door": "laissez la porte ouverte",
        "keep_doors": "laissez les portes ouvertes",
    },
    "es": {
        "recommend_title": "{room}: hora de ventilar",
        "enough_title": "{room}: ya está ventilado",
        "time_title": "{room}: tiempo de ventilación cumplido",
        "close_title": "{room}: cierra {the_window}",
        "co2": "El CO2 está en {co2} ppm.",
        "stale": "El aire se está cargando.",
        "humidity": "La humedad es del {humidity}% y el aire exterior es más seco.",
        "humidity_only": "La humedad es del {humidity}%.",
        "warm": "Hay {temperature}° en la habitación.",
        "mould": "En el último día, la humedad junto a la pared más fría fue de un {surface}%. Si sigue así, puede aparecer moho.",
        "cooling": "Fuera hace más fresco ({outdoor}°).",
        "duration_one": "1 minuto",
        "duration_many": "{minutes} minutos",
        "open": "Abre {window} durante aproximadamente {duration}.",
        "open_briefly": "Abre {window} solo {duration}: {why}",
        "open_cooling": "Abre {window} mientras fuera siga haciendo más fresco.",
        "open_cooling_check": "Abre {window} en cuanto fuera haga más fresco que dentro.",
        "open_via": "Abre {window} en {via} durante aproximadamente {duration} y {keep_door}.",
        "open_via_briefly": "Abre {window} en {via} solo {duration} y {keep_door}: {why}",
        "open_cooling_via": "Abre {window} en {via} y {keep_door} mientras fuera siga haciendo más fresco.",
        "open_cooling_check_via": "Abre {window} en {via} y {keep_door} en cuanto fuera haga más fresco que dentro.",
        "why_humid": "el aire exterior es más húmedo.",
        "why_hot": "fuera hace más calor.",
        "why_dry": "la habitación ya está seca.",
        "why_cold": "más tiempo enfriaría demasiado la habitación.",
        "enough": "El aire vuelve a estar fresco. Puedes cerrar {the_window}.",
        "enough_co2": "El CO2 ha bajado a {co2} ppm. Puedes cerrar {the_window}.",
        "enough_time": "El tiempo de ventilación previsto ha terminado. Puedes cerrar {the_window}.",
        "close_cooled": "La habitación se ha enfriado {cooled}°. Cierra {the_window} para conservar el calor.",
        "close_long": "Llevas {elapsed} minutos ventilando con la calefacción encendida. Cierra {the_window} para conservar el calor.",
        "close_heat": "Ahora hace más calor fuera que dentro. Cierra {the_window} para que no entre el calor.",
        "close_limit": "Cierra {the_window} ahora para que la habitación no se enfríe demasiado. Vuelve a ventilar un poco más tarde.",
        "later_title": "{room}: ventila cuando haga más fresco fuera",
        "cool_title": "{room}: ya hace fresco",
        "enough_cool": "La habitación ha bajado a {temperature}°. Puedes cerrar {the_window}.",
        "close_cooled_from": "{other} se ha enfriado {cooled}°. Cierra {the_window} para conservar el calor.",
        "close_limit_from": "Cierra {the_window} ahora para que {other} no se enfríe demasiado. Vuelve a ventilar un poco más tarde.",
        "test_title": "SmartHomeShop: mensaje de prueba",
        "test": "Los avisos del consejo de ventilación llegan a este teléfono.",
        "done": "Ventilado",
        "snooze": "Pausar 1 hora",
        "and": "y",
        "a_window": "una ventana",
        "the_windows": "las ventanas",
        "the_window": "la ventana",
        "in_room": "{what} en {via}",
        "keep_door": "deja la puerta abierta",
        "keep_doors": "deja las puertas abiertas",
    },
}


def message_language(language: str | None) -> str:
    """Return the notification language for a Home Assistant language."""
    base = (language or "en").lower().replace("_", "-").split("-")[0]
    return base if base in LANGUAGES else "en"


def action_titles(language: str | None) -> tuple[str, str]:
    """Return the titles of the Aired and Pause buttons."""
    text = _TEXT[message_language(language)]
    return text["done"], text["snooze"]


def _number(value: Any, digits: int = 0) -> str:
    if value is None:
        return "?"
    return f"{value:.{digits}f}" if digits else str(round(value))


def _names(names: list[str], text: dict[str, str]) -> str:
    if len(names) <= 1:
        return "".join(names)
    return f"{', '.join(names[:-1])} {text['and']} {names[-1]}"


def test_message(language: str | None) -> tuple[str, str]:
    """Return the title and the text of the test notification."""
    text = _TEXT[message_language(language)]
    return text["test_title"], text["test"]


def build_message(
    kind: str, room: dict[str, Any], language: str | None
) -> tuple[str, str]:
    """Return the title and the text of one notification.

    `kind` is "recommend", "enough" or "close"; `room` the advice of the room
    as the air runtime publishes it.
    """
    text = _TEXT[message_language(language)]
    name = str(room.get("room_name") or "Room")
    airing = room.get("airing") or {}
    via_names = [str(item) for item in room.get("via_names") or []]
    via = _names(via_names, text)
    # The time is worked out for every window that opens, so ask for all of them.
    many_windows = (room.get("route_windows") or 1) > 1
    window = text["the_windows" if many_windows else "a_window"]
    # A room without a window of its own names where the window to close is.
    the_window = text["the_windows" if many_windows else "the_window"]
    if via:
        the_window = text["in_room"].format(what=the_window, via=via)
    title = text[f"{kind}_title"].format(room=name, the_window=the_window)

    if kind == "enough":
        if airing.get("unmeasured"):
            # A sensor went quiet: the clock ended it, nobody knows the air is fresh.
            title = text["time_title"].format(room=name)
            return title, text["enough_time"].format(the_window=the_window)
        if room.get("airing_reason") == "cooling":
            # Aired to cool down: the air was fine, the room is cool now.
            title = text["cool_title"].format(room=name)
            return title, text["enough_cool"].format(
                temperature=_number(room.get("temperature"), 1), the_window=the_window
            )
        measured = room.get("co2") is not None and not room.get("co2_estimated")
        if measured and room.get("airing_reason") == "co2":
            return title, text["enough_co2"].format(
                co2=_number(room.get("co2")), the_window=the_window
            )
        return title, text["enough"].format(the_window=the_window)

    if kind == "close":
        reason = room.get("close_reason")
        source = room.get("close_from") or {}
        if reason == "heat":
            return title, text["close_heat"].format(the_window=the_window)
        if source.get("room_name") and reason in ("cooled", "limit"):
            # The shared window closes for the sake of another room: name it.
            return title, text[f"close_{reason}_from"].format(
                other=source["room_name"],
                cooled=_number(source.get("cooled"), 1),
                the_window=the_window,
            )
        if reason == "limit":
            return title, text["close_limit"].format(the_window=the_window)
        if reason == "cooled":
            return title, text["close_cooled"].format(
                cooled=_number(airing.get("cooled"), 1), the_window=the_window
            )
        return title, text["close_long"].format(
            elapsed=_number(airing.get("elapsed_minutes")), the_window=the_window
        )

    reason = room.get("reason")
    if reason == "co2":
        why = (
            text["stale"]
            if room.get("co2_estimated") or room.get("co2") is None
            else text["co2"].format(co2=_number(room.get("co2")))
        )
    elif reason == "humidity":
        # Only say the outdoor air is drier when the advice knows it is.
        why = text["humidity" if room.get("effect") == "dries" else "humidity_only"].format(
            humidity=_number(room.get("humidity"))
        )
    elif reason == "mould":
        # The risk is judged on the day average, so the text names that number.
        surface = room.get("surface_humidity_day")
        if surface is None:
            surface = room.get("surface_humidity")
        why = text["mould"].format(surface=_number(surface))
    elif reason == "cooling":
        why = (
            text["warm"].format(temperature=_number(room.get("temperature")))
            if room.get("outdoor_temperature") is None
            else text["cooling"].format(outdoor=_number(room.get("outdoor_temperature")))
        )
    else:
        why = text["stale"]

    minutes = room.get("minutes")
    many_doors = len(via_names) > 1 or (room.get("route_doors") or 1) > 1
    keep_door = text["keep_doors" if many_doors else "keep_door"]
    if minutes is None:
        # Without an outdoor temperature it is not known whether it is cooler.
        key = "open_cooling" if room.get("outdoor_temperature") is not None else "open_cooling_check"
        if key == "open_cooling_check":
            title = text["later_title"].format(room=name)
        how = text[f"{key}_via" if via else key].format(
            via=via, keep_door=keep_door, window=window
        )
        return title, f"{why} {how}"
    duration = (
        text["duration_one"]
        if round(minutes) == 1
        else text["duration_many"].format(minutes=_number(minutes))
    )
    if room.get("state") == "air_briefly":
        if room.get("limited_by") == "dry_air":
            short = text["why_dry"]
        elif room.get("limited_by") == "temperature":
            short = text["why_cold"]
        elif "cooling" in (room.get("blocked") or []):
            short = text["why_hot"]
        else:
            short = text["why_humid"]
        how = text["open_via_briefly" if via else "open_briefly"].format(
            duration=duration, via=via, why=short, window=window, keep_door=keep_door
        )
    else:
        how = text["open_via" if via else "open"].format(
            duration=duration, via=via, window=window, keep_door=keep_door
        )
    return title, f"{why} {how}"
