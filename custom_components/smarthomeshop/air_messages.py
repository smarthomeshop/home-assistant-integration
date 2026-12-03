"""The texts of the air advice notifications, in the five panel languages."""

from __future__ import annotations

from typing import Any

LANGUAGES = ("en", "nl", "de", "fr", "es")

_TEXT: dict[str, dict[str, str]] = {
    "en": {
        "recommend_title": "{room}: time to air",
        "enough_title": "{room}: aired enough",
        "close_title": "{room}: close the window",
        "co2": "CO2 is at {co2} ppm.",
        "stale": "The air is getting stale.",
        "humidity": "Humidity is {humidity}% and the air outside is drier.",
        "mould": "The cold walls are damp enough for mould ({surface}% at the wall).",
        "cooling": "It is cooler outside ({outdoor}°).",
        "open": "Open a window for about {minutes} minutes.",
        "open_briefly": "Open a window for only {minutes} minutes: {why}",
        "open_cooling": "Open the windows for as long as it stays cooler outside.",
        "open_via": "Open the door and air through {via} for about {minutes} minutes.",
        "open_via_briefly": "Open the door and air through {via} for only {minutes} minutes: {why}",
        "why_humid": "the air outside is more humid.",
        "why_hot": "it is warmer outside.",
        "why_dry": "the room is already dry.",
        "why_cold": "longer would cool the room too far.",
        "enough": "The air is fresh again. You can close the window.",
        "enough_co2": "CO2 is down to {co2} ppm. You can close the window.",
        "close_cooled": "The room has cooled by {cooled}°. Close the window to keep the warmth in.",
        "close_long": "The window has been open for {elapsed} minutes while the heating is on.",
        "close_heat": "It is warmer outside than inside now. Close the window to keep the heat out.",
        "done": "Done",
        "snooze": "Snooze 1 hour",
        "and": "and",
    },
    "nl": {
        "recommend_title": "{room}: tijd om te luchten",
        "enough_title": "{room}: genoeg gelucht",
        "close_title": "{room}: doe het raam dicht",
        "co2": "CO2 staat op {co2} ppm.",
        "stale": "De lucht wordt muf.",
        "humidity": "De luchtvochtigheid is {humidity}% en de buitenlucht is droger.",
        "mould": "De koude muren zijn vochtig genoeg voor schimmel ({surface}% bij de muur).",
        "cooling": "Buiten is het koeler ({outdoor}°).",
        "open": "Zet een raam ongeveer {minutes} minuten open.",
        "open_briefly": "Zet een raam maar {minutes} minuten open: {why}",
        "open_cooling": "Zet de ramen open zolang het buiten koeler blijft.",
        "open_via": "Zet de deur open en lucht ongeveer {minutes} minuten via {via}.",
        "open_via_briefly": "Zet de deur open en lucht maar {minutes} minuten via {via}: {why}",
        "why_humid": "de buitenlucht is vochtiger.",
        "why_hot": "buiten is het warmer.",
        "why_dry": "de kamer is al droog.",
        "why_cold": "langer koelt de kamer te ver af.",
        "enough": "De lucht is weer fris. Het raam mag dicht.",
        "enough_co2": "CO2 is gezakt naar {co2} ppm. Het raam mag dicht.",
        "close_cooled": "De kamer is {cooled}° afgekoeld. Doe het raam dicht om de warmte binnen te houden.",
        "close_long": "Het raam staat al {elapsed} minuten open terwijl de verwarming aan is.",
        "close_heat": "Buiten is het nu warmer dan binnen. Doe het raam dicht om de warmte buiten te houden.",
        "done": "Klaar",
        "snooze": "1 uur uitstellen",
        "and": "en",
    },
    "de": {
        "recommend_title": "{room}: Zeit zum Lüften",
        "enough_title": "{room}: genug gelüftet",
        "close_title": "{room}: Fenster schließen",
        "co2": "CO2 liegt bei {co2} ppm.",
        "stale": "Die Luft wird stickig.",
        "humidity": "Die Luftfeuchtigkeit beträgt {humidity}% und die Außenluft ist trockener.",
        "mould": "Die kalten Wände sind feucht genug für Schimmel ({surface}% an der Wand).",
        "cooling": "Draußen ist es kühler ({outdoor}°).",
        "open": "Öffnen Sie ein Fenster für etwa {minutes} Minuten.",
        "open_briefly": "Öffnen Sie ein Fenster nur {minutes} Minuten: {why}",
        "open_cooling": "Öffnen Sie die Fenster, solange es draußen kühler bleibt.",
        "open_via": "Öffnen Sie die Tür und lüften Sie etwa {minutes} Minuten über {via}.",
        "open_via_briefly": "Öffnen Sie die Tür und lüften Sie nur {minutes} Minuten über {via}: {why}",
        "why_humid": "die Außenluft ist feuchter.",
        "why_hot": "draußen ist es wärmer.",
        "why_dry": "der Raum ist bereits trocken.",
        "why_cold": "länger würde den Raum zu stark auskühlen.",
        "enough": "Die Luft ist wieder frisch. Sie können das Fenster schließen.",
        "enough_co2": "CO2 ist auf {co2} ppm gesunken. Sie können das Fenster schließen.",
        "close_cooled": "Der Raum ist um {cooled}° abgekühlt. Schließen Sie das Fenster, damit die Wärme drin bleibt.",
        "close_long": "Das Fenster ist seit {elapsed} Minuten offen, während die Heizung läuft.",
        "close_heat": "Draußen ist es jetzt wärmer als drinnen. Schließen Sie das Fenster, damit die Hitze draußen bleibt.",
        "done": "Erledigt",
        "snooze": "1 Stunde später",
        "and": "und",
    },
    "fr": {
        "recommend_title": "{room} : il est temps d'aérer",
        "enough_title": "{room} : assez aéré",
        "close_title": "{room} : fermez la fenêtre",
        "co2": "Le CO2 est à {co2} ppm.",
        "stale": "L'air devient vicié.",
        "humidity": "L'humidité est de {humidity} % et l'air extérieur est plus sec.",
        "mould": "Les murs froids sont assez humides pour la moisissure ({surface} % au mur).",
        "cooling": "Il fait plus frais dehors ({outdoor}°).",
        "open": "Ouvrez une fenêtre pendant environ {minutes} minutes.",
        "open_briefly": "Ouvrez une fenêtre seulement {minutes} minutes : {why}",
        "open_cooling": "Ouvrez les fenêtres tant qu'il fait plus frais dehors.",
        "open_via": "Ouvrez la porte et aérez environ {minutes} minutes par {via}.",
        "open_via_briefly": "Ouvrez la porte et aérez seulement {minutes} minutes par {via} : {why}",
        "why_humid": "l'air extérieur est plus humide.",
        "why_hot": "il fait plus chaud dehors.",
        "why_dry": "la pièce est déjà sèche.",
        "why_cold": "plus longtemps refroidirait trop la pièce.",
        "enough": "L'air est de nouveau frais. Vous pouvez fermer la fenêtre.",
        "enough_co2": "Le CO2 est descendu à {co2} ppm. Vous pouvez fermer la fenêtre.",
        "close_cooled": "La pièce a perdu {cooled}°. Fermez la fenêtre pour garder la chaleur.",
        "close_long": "La fenêtre est ouverte depuis {elapsed} minutes alors que le chauffage fonctionne.",
        "close_heat": "Il fait maintenant plus chaud dehors que dedans. Fermez la fenêtre pour garder la chaleur dehors.",
        "done": "Terminé",
        "snooze": "Reporter d'1 heure",
        "and": "et",
    },
    "es": {
        "recommend_title": "{room}: hora de ventilar",
        "enough_title": "{room}: ya está ventilado",
        "close_title": "{room}: cierra la ventana",
        "co2": "El CO2 está en {co2} ppm.",
        "stale": "El aire se está cargando.",
        "humidity": "La humedad es del {humidity} % y el aire exterior es más seco.",
        "mould": "Las paredes frías están lo bastante húmedas para el moho ({surface} % en la pared).",
        "cooling": "Fuera hace más fresco ({outdoor}°).",
        "open": "Abre una ventana durante unos {minutes} minutos.",
        "open_briefly": "Abre una ventana solo {minutes} minutos: {why}",
        "open_cooling": "Abre las ventanas mientras fuera siga haciendo más fresco.",
        "open_via": "Abre la puerta y ventila unos {minutes} minutos por {via}.",
        "open_via_briefly": "Abre la puerta y ventila solo {minutes} minutos por {via}: {why}",
        "why_humid": "el aire exterior es más húmedo.",
        "why_hot": "fuera hace más calor.",
        "why_dry": "la habitación ya está seca.",
        "why_cold": "más tiempo enfriaría demasiado la habitación.",
        "enough": "El aire vuelve a estar fresco. Puedes cerrar la ventana.",
        "enough_co2": "El CO2 ha bajado a {co2} ppm. Puedes cerrar la ventana.",
        "close_cooled": "La habitación se ha enfriado {cooled}°. Cierra la ventana para conservar el calor.",
        "close_long": "La ventana lleva {elapsed} minutos abierta con la calefacción encendida.",
        "close_heat": "Ahora hace más calor fuera que dentro. Cierra la ventana para que no entre el calor.",
        "done": "Hecho",
        "snooze": "Posponer 1 hora",
        "and": "y",
    },
}


def message_language(language: str | None) -> str:
    """Return the notification language for a Home Assistant language."""
    base = (language or "en").lower().replace("_", "-").split("-")[0]
    return base if base in LANGUAGES else "en"


def action_titles(language: str | None) -> tuple[str, str]:
    """Return the titles of the Done and Snooze buttons."""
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


def build_message(
    kind: str, room: dict[str, Any], language: str | None
) -> tuple[str, str]:
    """Return the title and the text of one notification.

    `kind` is "recommend", "enough" or "close"; `room` the advice of the room
    as the air runtime publishes it.
    """
    text = _TEXT[message_language(language)]
    name = str(room.get("room_name") or "Room")
    title = text[f"{kind}_title"].format(room=name)
    airing = room.get("airing") or {}

    if kind == "enough":
        measured = room.get("co2") is not None and not room.get("co2_estimated")
        if measured and room.get("airing_reason") == "co2":
            return title, text["enough_co2"].format(co2=_number(room.get("co2")))
        return title, text["enough"]

    if kind == "close":
        if room.get("close_reason") == "heat":
            return title, text["close_heat"]
        if room.get("close_reason") == "cooled":
            return title, text["close_cooled"].format(cooled=_number(airing.get("cooled"), 1))
        return title, text["close_long"].format(
            elapsed=_number(airing.get("elapsed_minutes"))
        )

    reason = room.get("reason")
    if reason == "co2":
        why = (
            text["stale"]
            if room.get("co2_estimated") or room.get("co2") is None
            else text["co2"].format(co2=_number(room.get("co2")))
        )
    elif reason == "humidity":
        why = text["humidity"].format(humidity=_number(room.get("humidity")))
    elif reason == "mould":
        why = text["mould"].format(surface=_number(room.get("surface_humidity")))
    elif reason == "cooling":
        why = text["cooling"].format(outdoor=_number(room.get("outdoor_temperature")))
    else:
        why = text["stale"]

    minutes = room.get("minutes")
    via = _names([str(item) for item in room.get("via_names") or []], text)
    if minutes is None:
        how = text["open_cooling"]
    elif room.get("state") == "air_briefly":
        if room.get("limited_by") == "dry_air":
            short = text["why_dry"]
        elif room.get("limited_by") == "temperature":
            short = text["why_cold"]
        elif "cooling" in (room.get("blocked") or []):
            short = text["why_hot"]
        else:
            short = text["why_humid"]
        how = text["open_via_briefly" if via else "open_briefly"].format(
            minutes=_number(minutes), via=via, why=short
        )
    else:
        how = text["open_via" if via else "open"].format(
            minutes=_number(minutes), via=via
        )
    return title, f"{why} {how}"
