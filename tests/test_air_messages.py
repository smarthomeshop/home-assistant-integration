"""Tests for the texts of the air advice notifications."""

import string

import pytest

from custom_components.smarthomeshop import air_messages as messages
from custom_components.smarthomeshop.air_messages import (
    LANGUAGES,
    action_titles,
    build_message,
    message_language,
)


def test_decimals_are_written_as_the_language_writes_them():
    room = _room(state="close_window", close_reason="cooled", airing={"cooled": 1.5})
    assert "1.5 °C" in build_message("close", room, "en")[1]
    for language in ("nl", "de", "fr", "es"):
        assert "1,5 °C" in build_message("close", room, language)[1], language


def test_french_and_spanish_ask_to_keep_the_door_open_in_plain_words():
    _title, french = build_message("recommend", _room(also_for=["Salle de bain"]), "fr")
    assert french.endswith("Laissez aussi la porte de Salle de bain ouverte pour aérer cette pièce en même temps.")
    _title, spanish = build_message("recommend", _room(also_for=["Baño"]), "es")
    assert spanish.endswith("Deja también abierta la puerta de Baño para ventilar esa habitación a la vez.")


def _room(**overrides):
    return {
        "room_name": "Bedroom",
        "state": "air",
        "reason": "co2",
        "co2": 1420.0,
        "co2_estimated": False,
        "humidity": 58.0,
        "surface_humidity": 71.0,
        "outdoor_temperature": 6.0,
        "minutes": 7,
        "limited_by": None,
        "blocked": [],
        "via_names": [],
        "airing": None,
        **overrides,
    }


def _fields(text: str) -> set[str]:
    return {name for _literal, name, _spec, _conversion in string.Formatter().parse(text) if name}


def test_every_language_has_the_same_sentences_with_the_same_values():
    english = messages._TEXT["en"]
    assert set(messages._TEXT) == set(LANGUAGES)
    for language in LANGUAGES:
        text = messages._TEXT[language]
        assert set(text) == set(english), language
        for key, sentence in text.items():
            assert sentence.strip(), (language, key)
            assert _fields(sentence) == _fields(english[key]), (language, key)


def test_the_texts_use_plain_punctuation_only():
    for language in LANGUAGES:
        for key, sentence in messages._TEXT[language].items():
            for mark in map(chr, (0x2014, 0x2013, 0x2018, 0x2019, 0x201C, 0x201D, 0x2026)):
                assert mark not in sentence, (language, key)


@pytest.mark.parametrize(
    ("language", "expected"),
    [("nl", "nl"), ("nl-BE", "nl"), ("de_AT", "de"), ("EN-gb", "en"), ("pt", "en"), (None, "en"), ("", "en")],
)
def test_the_language_follows_home_assistant(language, expected):
    assert message_language(language) == expected


def test_the_buttons_are_translated():
    # "Aired" says what the button does: it marks the room as aired.
    assert action_titles("en") == ("Aired", "Pause 1 hour")
    assert action_titles("nl") == ("Gelucht", "1 uur pauzeren")
    assert action_titles("fr") == ("Aéré", "Pause d'une heure")
    assert action_titles("sv") == ("Aired", "Pause 1 hour")


def test_a_measured_co2_value_is_named():
    title, text = build_message("recommend", _room(), "en")
    assert title == "Bedroom: time to air"
    assert text == "CO2 is 1420 ppm. Open a window for about 7 minutes."


def test_a_held_co2_value_is_said_as_the_last_reading():
    # The sensor is quiet for a few minutes: its last reading still counts,
    # and the message says it is the last one, like the card.
    _title, text = build_message("recommend", _room(co2_estimated=True, co2_held=True), "en")
    assert text == "CO2 was 1420 ppm at the last reading. Open a window for about 7 minutes."
    _title, text = build_message("recommend", _room(co2_estimated=True, co2_held=True), "nl")
    assert text.startswith("CO2 was 1420 ppm bij de laatste meting.")
    _title, text = build_message("recommend", _room(co2_estimated=True, co2_held=True), "de")
    assert text.startswith("CO2 lag bei der letzten Messung bei 1420 ppm.")


def test_the_co2_reason_reads_as_it_does_on_the_card():
    # A request reads the same on the phone and on the card: these are the
    # sentences of the card, in its five languages, for a reading and for
    # the last reading of a sensor that is quiet.
    card = {
        "en": ("CO2 is 1420 ppm.", "CO2 was 1420 ppm at the last reading."),
        "nl": ("CO2 is 1420 ppm.", "CO2 was 1420 ppm bij de laatste meting."),
        "de": ("CO2 liegt bei 1420 ppm.", "CO2 lag bei der letzten Messung bei 1420 ppm."),
        "fr": ("Le CO2 est à 1420 ppm.", "Le CO2 était à 1420 ppm à la dernière mesure."),
        "es": ("El CO2 es de 1420 ppm.", "El CO2 era de 1420 ppm en la última medición."),
    }
    assert set(card) == set(LANGUAGES)
    for language, (reading, last) in card.items():
        _title, text = build_message("recommend", _room(), language)
        assert text.startswith(reading + " "), (language, text)
        _title, text = build_message(
            "recommend", _room(co2_estimated=True, co2_held=True), language
        )
        assert text.startswith(last + " "), (language, text)


def test_a_message_about_an_airing_without_a_contact_says_how_it_was_noticed():
    # A door opened to a fresher room can look like an airing: the message
    # says it came from the readings and how to take it back, like the card.
    detected = {"started": "2026-01-10T07:00:00+00:00", "source": "detected", "elapsed_minutes": 8}
    seen = {**detected, "source": "window"}
    hint = 'This airing was recognised from the measurements, not from a window contact. No window open? Tap this message and choose "I did not air" on the room\'s card.'
    for kind, state in (("enough", "aired_enough"), ("close", "close_window")):
        _title, text = build_message(kind, _room(state=state, airing=detected, close_reason="long"), "en")
        assert text.endswith(f" {hint}")
        # A window contact saw it: nothing to doubt.
        _title, plain = build_message(kind, _room(state=state, airing=seen, close_reason="long"), "en")
        assert f"{plain} {hint}" == text
    # The request to air is not about an airing that was noticed.
    _title, text = build_message("recommend", _room(airing=detected), "en")
    assert hint not in text
    for language, words in (
        ("nl", 'Tik op dit bericht en kies "Ik heb niet gelucht" op de kaart van de kamer.'),
        ("de", 'Tippen Sie auf diese Nachricht und wählen Sie auf der Karte des Raums "Ich habe nicht gelüftet".'),
        ("fr", "Touchez ce message, puis \"Je n'ai pas aéré\" sur la carte de la pièce."),
        ("es", 'Toca este mensaje y elige "No he ventilado" en la tarjeta de la habitación.'),
    ):
        _title, text = build_message("enough", _room(state="aired_enough", airing=detected), language)
        assert text.endswith(words)


def test_an_estimated_co2_value_is_not_presented_as_a_measurement():
    _title, text = build_message("recommend", _room(co2_estimated=True), "en")
    assert text == "The air is getting stale. Open a window for about 7 minutes."
    _title, text = build_message("recommend", _room(co2=None), "en")
    assert text.startswith("The air is getting stale.")


def test_each_reason_has_its_own_sentence():
    _title, humid = build_message("recommend", _room(reason="humidity", humidity=71.4, effect="dries"), "en")
    assert humid.startswith("Humidity is 71% and the air outside is drier.")
    _title, mould = build_message("recommend", _room(reason="mould", surface_humidity=86.2), "en")
    assert mould.startswith(
        "Over the past day the estimated humidity near the coldest wall was about 86%. "
        "If it stays that high, mould can grow."
    )
    # The risk is judged on the day average, so the text names that number.
    _title, day = build_message(
        "recommend", _room(reason="mould", surface_humidity=91.0, surface_humidity_day=82.4), "en"
    )
    assert "was about 82%" in day
    _title, unknown = build_message("recommend", _room(reason=None), "en")
    assert unknown.startswith("The air is getting stale.")


def test_cooling_has_no_fixed_time():
    _title, text = build_message(
        "recommend", _room(reason="cooling", minutes=None, outdoor_temperature=17.6), "en"
    )
    # In tenths, as the card gives it.
    assert text == (
        "It is cooler outside (17.6 °C). "
        "Open a window for as long as it stays cooler outside."
    )
    _title, dutch = build_message(
        "recommend", _room(reason="cooling", minutes=None, outdoor_temperature=19.5), "nl"
    )
    assert dutch.startswith("Buiten is het koeler (19,5 °C). ")
    _title, text = build_message(
        "recommend",
        _room(reason="cooling", minutes=None, outdoor_temperature=17.6, route_windows=2),
        "en",
    )
    assert text.endswith("Open the windows for as long as it stays cooler outside.")


def test_cooling_says_both_ends_of_the_airing():
    # The room says to what temperature it cools down: the first message
    # names that next to the outdoor air, so it is complete without the
    # message that follows when the room is cool.
    cooling = {"reason": "cooling", "minutes": None, "outdoor_temperature": 17.6, "cool_to": 24.0}
    expected = {
        "en": "It is cooler outside (17.6 °C). Open a window for as long as it stays cooler outside, until the room is down to 24 °C.",
        "nl": "Buiten is het koeler (17,6 °C). Zet een raam open zolang het buiten koeler blijft, tot de kamer is afgekoeld naar 24 °C.",
        "de": "Draußen ist es kühler (17,6 °C). Öffnen Sie ein Fenster, solange es draußen kühler bleibt, bis der Raum auf 24 °C abgekühlt ist.",
        "fr": "Il fait plus frais dehors (17,6 °C). Ouvrez une fenêtre tant qu'il fait plus frais dehors, jusqu'à ce que la pièce soit redescendue à 24 °C.",
        "es": "Fuera hace más fresco (17,6 °C). Abre una ventana mientras fuera siga haciendo más fresco, hasta que la habitación baje a 24 °C.",
    }
    for language, text in expected.items():
        assert build_message("recommend", _room(**cooling), language)[1] == text, language
    # A limit set in tenths is said in tenths, with the comma of the language.
    _title, half = build_message("recommend", _room(**{**cooling, "cool_to": 24.5}), "nl")
    assert half.endswith("tot de kamer is afgekoeld naar 24,5 °C.")
    _title, many = build_message("recommend", _room(**cooling, route_windows=2), "en")
    assert many.endswith("Open the windows for as long as it stays cooler outside, until the room is down to 24 °C.")

    # Through another room "the room" could be either, so the room that
    # cools down is named.
    via = {
        "en": "Open a window in Hall and keep the door open for as long as it stays cooler outside, until it is down to 24 °C in Bedroom.",
        "nl": "Zet een raam in Hall open en laat de deur openstaan zolang het buiten koeler blijft, tot het in Bedroom is afgekoeld naar 24 °C.",
        "de": "Öffnen Sie ein Fenster in Hall und lassen Sie die Tür offen, solange es draußen kühler bleibt, bis es in Bedroom auf 24 °C abgekühlt ist.",
        "fr": "Ouvrez une fenêtre dans Hall et laissez la porte ouverte tant qu'il fait plus frais dehors, jusqu'à ce que la température soit redescendue à 24 °C dans Bedroom.",
        "es": "Abre una ventana en Hall y deja la puerta abierta mientras fuera siga haciendo más fresco, hasta que la temperatura en Bedroom baje a 24 °C.",
    }
    for language, text in via.items():
        _title, message = build_message("recommend", _room(**cooling, via_names=["Hall"]), language)
        assert message.endswith(text), (language, message)

    # At a shared window the airing lasts until every room that cools down
    # is cool: those are named, also when the message comes from a room that
    # asks for another reason.
    _title, both = build_message(
        "recommend",
        _room(**cooling, cool_rooms=["Bedroom", "Bathroom"], also_for=["Bathroom"], also_cooling=True),
        "en",
    )
    assert both == (
        "It is cooler outside (17.6 °C). Open a window for as long as it stays cooler outside, "
        "until it is down to 24 °C in Bedroom and Bathroom. "
        "Keep the door to Bathroom open too, so it cools down as well."
    )
    _title, other = build_message(
        "recommend",
        _room(minutes=None, cool_to=24.0, cool_rooms=["Bathroom"], also_for=["Bathroom"], also_cooling=True),
        "en",
    )
    assert other == (
        "CO2 is 1420 ppm. Open a window for as long as it stays cooler outside, "
        "until it is down to 24 °C in Bathroom. "
        "Keep the door to Bathroom open too, so it cools down as well."
    )
    for language, clause in {
        "nl": "tot het in Bedroom en Bathroom is afgekoeld naar 24 °C.",
        "de": "bis es in Bedroom und Bathroom auf 24 °C abgekühlt ist.",
        "fr": "jusqu'à ce que la température soit redescendue à 24 °C dans Bedroom et Bathroom.",
        "es": "hasta que la temperatura en Bedroom y Bathroom baje a 24 °C.",
    }.items():
        _title, message = build_message("recommend", _room(**cooling, cool_rooms=["Bedroom", "Bathroom"]), language)
        assert message.endswith(clause), (language, message)
    # A room that is stuffy and warm at once asks for its CO2 and cools down
    # as well: its message has no time either, and says the same two ends.
    # How warm it is goes next to the CO2, as that is what the airing ends on.
    # With the outdoor air next to it, in the sentence its card has.
    warm = {"minutes": None, "cool_to": 24.0, "temperature": 27.5, "outdoor_temperature": 17.6}
    _title, stuffy = build_message("recommend", _room(**warm), "en")
    assert stuffy == (
        "CO2 is 1420 ppm. It is 27.5 °C inside and 17.6 °C outside. "
        "Open a window for as long as it stays cooler outside, until the room is down to 24 °C."
    )
    both_known = {
        "en": "It is 27.5 °C inside and 17.6 °C outside.",
        "nl": "Het is binnen 27,5 °C en buiten 17,6 °C.",
        "de": "Es sind innen 27,5 °C und außen 17,6 °C.",
        "fr": "Il fait 27,5 °C dedans et 17,6 °C dehors.",
        "es": "Hay 27,5 °C dentro y 17,6 °C fuera.",
    }
    inside_only = {
        "en": "It is 27.5 °C inside.",
        "nl": "Binnen is het 27,5 °C.",
        "de": "Drinnen sind es 27,5 °C.",
        "fr": "Il fait 27,5 °C à l'intérieur.",
        "es": "Dentro hay 27,5 °C.",
    }
    for language in both_known:
        # The same message as without it, with that one sentence after the reason.
        _title, plain = build_message("recommend", _room(minutes=None, cool_to=24.0), language)
        _title, message = build_message("recommend", _room(**warm), language)
        assert both_known[language] not in plain and inside_only[language] not in plain, language
        assert message == plain.replace(". ", f". {both_known[language]} ", 1), (language, message)
        # Nothing known about outside: how warm the room is, on its own.
        _title, message = build_message("recommend", _room(**{**warm, "outdoor_temperature": None}), language)
        assert message == plain.replace(". ", f". {inside_only[language]} ", 1), (language, message)
    # Whatever the reason it names: an estimate, or its humidity.
    _title, stale = build_message("recommend", _room(**warm, co2_estimated=True), "en")
    assert stale.startswith("The air is getting stale. It is 27.5 °C inside and 17.6 °C outside. Open a window ")
    _title, damp = build_message("recommend", _room(**warm, reason="humidity"), "en")
    assert damp.startswith("Humidity is 58%. It is 27.5 °C inside and 17.6 °C outside. Open a window ")
    # A room that asks to cool down says that sentence as its reason, once,
    # in place of "It is cooler outside", which the next sentence says
    # anyway. Without its own temperature it names the outdoor air (above).
    for language, sentence in both_known.items():
        _title, cool = build_message("recommend", _room(**cooling, temperature=27.5), language)
        assert cool.startswith(f"{sentence} "), (language, cool)
        assert cool.count("°C") == 3, (language, cool)
        assert cool[len(sentence) + 1:] == expected[language].split(". ", 1)[1], (language, cool)
    # The day Sol named: 28 inside and 25 outside. The room cannot get down
    # to 24 on that air, and the message says both ends, so it does not
    # promise that it will.
    _title, mild = build_message("recommend", _room(**{**cooling, "temperature": 28.0, "outdoor_temperature": 25.0}), "en")
    assert mild == (
        "It is 28.0 °C inside and 25.0 °C outside. "
        "Open a window for as long as it stays cooler outside, until the room is down to 24 °C."
    )
    # A room that only shares its window with one that cools down is not
    # the warm one.
    _title, other = build_message(
        "recommend", _room(**warm, cool_rooms=["Bathroom"], also_for=["Bathroom"], also_cooling=True), "en"
    )
    assert other.startswith("CO2 is 1420 ppm. Open a window ")
    # Among the rooms that cool down at a shared window, it is.
    _title, both = build_message("recommend", _room(**warm, cool_rooms=["Bedroom", "Bathroom"]), "en")
    assert both.startswith("CO2 is 1420 ppm. It is 27.5 °C inside and 17.6 °C outside. Open a window ")
    assert both.endswith("until it is down to 24 °C in Bedroom and Bathroom.")
    # Only this room cools down at its own window: it is "the room".
    _title, alone = build_message("recommend", _room(**cooling, cool_rooms=["Bedroom"]), "en")
    assert alone.endswith("until the room is down to 24 °C.")


def test_a_room_without_a_window_is_aired_through_its_neighbours():
    _title, one = build_message("recommend", _room(via_names=["Hall"]), "en")
    assert one.endswith("Open a window in Hall for about 7 minutes and keep the door open.")
    _title, more = build_message(
        "recommend",
        _room(via_names=["Hall", "Kitchen", "Living room"], route_windows=3),
        "nl",
    )
    assert more.endswith(
        "Zet de ramen in Hall, Kitchen en Living room ongeveer 7 minuten open "
        "en laat de deuren openstaan."
    )
    _title, far = build_message(
        "recommend", _room(via_names=["Hall"], route_doors=2), "de"
    )
    assert far.endswith(
        "Öffnen Sie ein Fenster in Hall für etwa 7 Minuten und lassen Sie die Türen offen."
    )


def test_the_time_counts_on_every_window_so_all_of_them_open():
    _title, one = build_message("recommend", _room(route_windows=1), "en")
    assert one.endswith("Open a window for about 7 minutes.")
    _title, two = build_message("recommend", _room(route_windows=2), "en")
    assert two.endswith("Open the windows for about 7 minutes.")
    _title, cooling = build_message(
        "recommend",
        _room(reason="cooling", minutes=None, outdoor_temperature=17.6, via_names=["Hall"], route_windows=2),
        "en",
    )
    assert cooling.endswith(
        "Open the windows in Hall and keep the door open for as long as it stays cooler outside."
    )


def test_closing_at_the_planned_limit_has_its_own_message():
    _title, text = build_message("close", _room(state="close_window", close_reason="limit"), "en")
    assert text == (
        "Close the window now so the room stays warm. Air again a little later."
    )


@pytest.mark.parametrize(
    ("overrides", "why"),
    [
        ({"limited_by": "dry_air"}, "the room is already dry."),
        ({"limited_by": "temperature"}, "longer would cool the room too far."),
        ({"blocked": ["cooling"], "temperature": 24.0, "outdoor_temperature": 29.0}, "it is warmer outside."),
        # Kept short for the heat only when it really is warmer outside.
        ({"blocked": ["cooling"], "temperature": 24.0, "outdoor_temperature": 20.0}, "the air outside is more humid."),
        ({}, "the air outside is more humid."),
    ],
)
def test_a_short_airing_says_why_it_is_short(overrides, why):
    _title, text = build_message(
        "recommend", _room(state="air_briefly", minutes=3, **overrides), "en"
    )
    assert text == f"CO2 is 1420 ppm. Open a window for only 3 minutes: {why}"


def test_a_short_airing_through_another_room():
    _title, text = build_message(
        "recommend",
        _room(state="air_briefly", minutes=3, limited_by="dry_air", via_names=["Hall"]),
        "en",
    )
    assert text.endswith(
        "Open a window in Hall for only 3 minutes and keep the door open: "
        "the room is already dry."
    )


def test_aired_enough_names_the_co2_that_was_the_reason():
    title, text = build_message(
        "enough", _room(co2=640.0, airing_reason="co2"), "en"
    )
    assert title == "Bedroom: aired enough"
    assert text == "CO2 is down to 640 ppm. You can close the window."
    _title, estimated = build_message(
        "enough", _room(co2=640.0, co2_estimated=True, airing_reason="co2"), "en"
    )
    assert estimated == "The air is refreshed. You can close the window."
    _title, humidity = build_message("enough", _room(airing_reason="humidity"), "en")
    assert humidity == "The air is refreshed. You can close the window."


def test_closing_the_window_says_what_happened():
    airing = {"cooled": 2.34, "elapsed_minutes": 26.4}
    title, cooled = build_message(
        "close", _room(close_reason="cooled", airing=airing), "en"
    )
    assert title == "Bedroom: close the window"
    assert cooled == "The room has cooled by 2.3 °C. Close the window to keep the warmth in."
    # An airing that went as planned: time to close, as on the card.
    for reason in ("limit", "brief", "humid"):
        title, _text = build_message("close", _room(close_reason=reason, airing=airing), "en")
        assert title == "Bedroom: time to close the window"
    title, _text = build_message("close", _room(close_reason="humid", airing=airing), "nl")
    assert title == "Bedroom: tijd om het raam dicht te doen"
    _title, long = build_message("close", _room(close_reason="long", airing=airing), "en")
    assert long == "Aired for 26 minutes. Close the window to keep the warmth in."
    _title, heat = build_message("close", _room(close_reason="heat", airing=airing), "en")
    assert heat.startswith("It is warmer outside than inside now.")


def test_an_airing_the_heating_season_ends_before_the_air_is_fresh_says_so():
    # The card counted down to the minute the window closes for the warmth
    # and said that the room is aired again a little later. The message
    # that follows says the same: this is no window that was forgotten.
    airing = {"elapsed_minutes": 22.0, "planned_minutes": 11, "unfinished": True}
    room = _room(state="close_window", close_reason="long", airing=airing)
    # Its title is that of an airing that went as planned, as on the card:
    # time to close, not a room that asks to.
    assert build_message("close", room, "en") == (
        "Bedroom: time to close the window",
        "The air is not fresh yet, but close the window now to keep the warmth in. Air again a little later.",
    )
    assert build_message("close", room, "nl")[0] == "Bedroom: tijd om het raam dicht te doen"
    said = {language: build_message("close", room, language)[1] for language in ("nl", "de", "fr", "es")}
    assert said == {
        "nl": "De lucht is nog niet fris, maar doe het raam nu dicht om de warmte binnen te houden. Lucht straks nog een keer.",
        "de": "Die Luft ist noch nicht frisch, aber schließen Sie das Fenster jetzt, damit die Wärme drin bleibt. Lüften Sie etwas später noch einmal.",
        "fr": "L'air n'est pas encore frais, mais fermez la fenêtre maintenant pour garder la chaleur. Aérez de nouveau un peu plus tard.",
        "es": "El aire aún no está fresco, pero cierra la ventana ahora para conservar el calor. Vuelve a ventilar un poco más tarde.",
    }
    # It ends as the message of an airing that reached its longest time
    # does: the same reason to close, and the same thing to do next.
    for language in LANGUAGES:
        text = messages._TEXT[language]
        tail = text["close_maximum"].split(". ", 1)[1].split("{the_window}", 1)[1]
        assert text["close_unfinished"].endswith(tail), language
    # A room aired through another one names where the window is, and all
    # of its windows when it has more than one.
    through = _room(state="close_window", close_reason="long", airing=airing, via_names=["Hall"])
    assert build_message("close", through, "en")[1] == (
        "The air is not fresh yet, but close the window in Hall now to keep the warmth in. Air again a little later."
    )
    assert build_message("close", through, "nl")[1].startswith("De lucht is nog niet fris, maar doe het raam in Hall nu dicht")
    several = _room(state="close_window", close_reason="long", airing=airing, route_windows=2)
    assert build_message("close", several, "en")[1].startswith("The air is not fresh yet, but close the windows now")
    # A window left open after the air got fresh, or one whose airing had
    # no planned time to run past: open long, as it was.
    for plain in ({"elapsed_minutes": 22.0}, {"elapsed_minutes": 22.0, "unfinished": False}):
        title, text = build_message("close", _room(state="close_window", close_reason="long", airing=plain), "en")
        assert title == "Bedroom: close the window"
        assert text == "Aired for 22 minutes. Close the window to keep the warmth in."
    # Only for a window that is open long: an airing past its time that
    # closes for another reason says that reason.
    for reason, starts in (
        ("cooled", "The room has cooled by"),
        ("heat", "It is warmer outside"),
        ("not_cooler", "It is no longer cooler outside"),
        ("limit", "Close the window now so"),
        ("brief", "The planned time is over"),
        ("humid", "The room is now about as humid"),
    ):
        _title, text = build_message(
            "close", _room(state="close_window", close_reason=reason, airing={**airing, "cooled": 2.0}), "en"
        )
        assert text.startswith(starts), (reason, text)
    # A reason this version does not know reads as a window open long, on
    # the card and here.
    _title, text = build_message("close", _room(state="close_window", close_reason="later", airing=airing), "en")
    assert text.startswith("The air is not fresh yet, but close the window now")


def test_a_window_that_lets_too_little_air_in_is_said_with_what_to_do_about_it():
    # Still airing with somebody in, and the card has said for a while
    # that too little fresh air comes in through the window. The phones
    # hear what the card says: open it wider if that can be done, and go
    # on airing if not.
    airing = {
        "elapsed_minutes": 40.0, "planned_minutes": 30, "remaining_minutes": None,
        "unreachable": True, "open_wider": True, "tell_wider": True,
    }
    room = _room(state="airing", airing=airing)
    assert build_message("wider", room, "en") == (
        "Bedroom: open the window wider",
        "With somebody in the room, too little fresh air comes in this way. Open the window wider if you can."
        " If not, just keep airing.",
    )
    assert {language: build_message("wider", room, language) for language in ("nl", "de", "fr", "es")} == {
        "nl": (
            "Bedroom: zet het raam verder open",
            "Met iemand in de kamer komt er zo te weinig frisse lucht binnen. Zet het raam verder open als dat kan."
            " Lukt dat niet, blijf dan gewoon luchten.",
        ),
        "de": (
            "Bedroom: das Fenster weiter öffnen",
            "Solange jemand im Raum ist, kommt so zu wenig frische Luft herein. Öffnen Sie das Fenster weiter,"
            " wenn das geht. Wenn nicht, lüften Sie einfach weiter.",
        ),
        "fr": (
            "Bedroom : ouvrez davantage la fenêtre",
            "Avec quelqu'un dans la pièce, trop peu d'air frais entre ainsi. Ouvrez davantage la fenêtre"
            " si vous le pouvez. Sinon, continuez simplement d'aérer.",
        ),
        "es": (
            "Bedroom: abre más la ventana",
            "Con alguien en la habitación, así entra demasiado poco aire fresco. Abre más la ventana si puedes."
            " Si no, sigue ventilando.",
        ),
    }
    # In the heating season the window closes for the warmth before the
    # air is fresh, and the card counts down to that. The message says
    # when, so nobody is told to go on airing for longer than that.
    closing = {**airing, "unreachable": False, "closes_first": True, "remaining_minutes": 16}
    warm = _room(state="airing", airing=closing)
    assert build_message("wider", warm, "en") == (
        "Bedroom: open the window wider",
        "The air is not fresh yet: too little fresh air comes in this way. Open the window wider if you can."
        " In about 16 minutes it is time to close, to keep the warmth in.",
    )
    assert {language: build_message("wider", warm, language)[1] for language in ("nl", "de", "fr", "es")} == {
        "nl": "De lucht is nog niet fris: er komt zo te weinig frisse lucht binnen. Zet het raam verder open als dat kan."
        " Over ongeveer 16 minuten is het tijd om dicht te doen, om de warmte binnen te houden.",
        "de": "Die Luft ist noch nicht frisch: So kommt zu wenig frische Luft herein. Öffnen Sie das Fenster weiter,"
        " wenn das geht. In etwa 16 Minuten ist es Zeit zu schließen, damit die Wärme drin bleibt.",
        "fr": "L'air n'est pas encore frais : trop peu d'air frais entre ainsi. Ouvrez davantage la fenêtre"
        " si vous le pouvez. Dans environ 16 minutes, il sera temps de fermer pour garder la chaleur.",
        "es": "El aire aún no está fresco: así entra demasiado poco aire fresco. Abre más la ventana si puedes."
        " En aproximadamente 16 minutos será hora de cerrar para conservar el calor.",
    }
    # One minute is written as one.
    last = _room(state="airing", airing={**closing, "remaining_minutes": 1})
    assert [build_message("wider", last, language)[1].split(". ")[-1] for language in LANGUAGES] == [
        {
            "en": "In about 1 minute it is time to close, to keep the warmth in.",
            "nl": "Over ongeveer 1 minuut is het tijd om dicht te doen, om de warmte binnen te houden.",
            "de": "In etwa 1 Minute ist es Zeit zu schließen, damit die Wärme drin bleibt.",
            "fr": "Dans environ 1 minute, il sera temps de fermer pour garder la chaleur.",
            "es": "En aproximadamente 1 minuto será hora de cerrar para conservar el calor.",
        }[language]
        for language in LANGUAGES
    ]
    # Minutes that are not those until the window closes are not in it.
    assert build_message("wider", _room(state="airing", airing={**airing, "remaining_minutes": 16}), "en") == (
        build_message("wider", room, "en")
    )
    # Nor is a countdown that has no minutes left to say.
    for left in (0, None):
        over = _room(state="airing", airing={**closing, "remaining_minutes": left})
        assert build_message("wider", over, "en") == build_message("wider", room, "en"), left
    # A room that is aired through another one says where the window is,
    # and one with several windows names them all.
    through = _room(state="airing", airing=airing, via_names=["Hall"])
    assert build_message("wider", through, "en") == (
        "Bedroom: open the window in Hall wider",
        "With somebody in the room, too little fresh air comes in this way. Open the window in Hall wider if you can."
        " If not, just keep airing.",
    )
    assert [build_message("wider", through, language)[0] for language in ("nl", "de", "fr", "es")] == [
        "Bedroom: zet het raam in Hall verder open",
        "Bedroom: das Fenster in Hall weiter öffnen",
        "Bedroom : ouvrez davantage la fenêtre dans Hall",
        "Bedroom: abre más la ventana en Hall",
    ]
    several = _room(state="airing", airing=airing, route_windows=2)
    assert [build_message("wider", several, language)[0] for language in LANGUAGES] == [
        {
            "en": "Bedroom: open the windows wider",
            "nl": "Bedroom: zet de ramen verder open",
            "de": "Bedroom: die Fenster weiter öffnen",
            "fr": "Bedroom : ouvrez davantage les fenêtres",
            "es": "Bedroom: abre más las ventanas",
        }[language]
        for language in LANGUAGES
    ]
    assert "Open the windows wider if you can." in build_message("wider", several, "en")[1]
    # An airing that no window contact saw says how it was noticed, as
    # its other messages do.
    noticed = _room(state="airing", airing={**airing, "source": "detected"})
    plain, text = build_message("wider", room, "en")[1], build_message("wider", noticed, "en")[1]
    assert text == f"{plain} {messages._TEXT['en']['detected']}"


def test_a_fresh_room_says_which_room_at_its_window_is_not_fresh_yet():
    # Bathroom is aired through the window of Bedroom. The air of the
    # bedroom is fresh; that of the bathroom is not when the heating season
    # ends the airing. One message goes out for a window, that of the room
    # it is in: it says which room is to be aired again.
    airing = {"elapsed_minutes": 52.0, "planned_minutes": 26, "unfinished": False, "unfinished_for": ["Bathroom"]}
    room = _room(state="close_window", close_reason="long", airing=airing)
    assert build_message("close", room, "en") == (
        "Bedroom: time to close the window",
        "The air in Bathroom is not fresh yet, but close the window now to keep the warmth in. Air again a little later.",
    )
    said = {language: build_message("close", room, language) for language in ("nl", "de", "fr", "es")}
    assert said == {
        "nl": (
            "Bedroom: tijd om het raam dicht te doen",
            "De lucht in Bathroom is nog niet fris, maar doe het raam nu dicht om de warmte binnen te houden. Lucht straks nog een keer.",
        ),
        "de": (
            "Bedroom: Zeit, das Fenster zu schließen",
            "Die Luft in Bathroom ist noch nicht frisch, aber schließen Sie das Fenster jetzt, damit die Wärme drin bleibt. Lüften Sie etwas später noch einmal.",
        ),
        "fr": (
            "Bedroom : il est temps de fermer la fenêtre",
            "L'air dans Bathroom n'est pas encore frais, mais fermez la fenêtre maintenant pour garder la chaleur. Aérez de nouveau un peu plus tard.",
        ),
        "es": (
            "Bedroom: hora de cerrar la ventana",
            "El aire en Bathroom aún no está fresco, pero cierra la ventana ahora para conservar el calor. Vuelve a ventilar un poco más tarde.",
        ),
    }
    # It is the sentence of a room that is not fresh itself, with the room
    # named in it.
    for language in LANGUAGES:
        text = messages._TEXT[language]
        assert _fields(text["close_unfinished_for"]) == {"rooms", "the_window"}, language
        named = text["close_unfinished_for"].split("{rooms}", 1)[1]
        assert named.startswith(" ") and text["close_unfinished"].endswith(named), language
    # Two rooms behind the window, and three.
    for rooms, names in ((["Bathroom", "Hall"], "Bathroom and Hall"), (["Bathroom", "Hall", "Study"], "Bathroom, Hall and Study")):
        both = _room(state="close_window", close_reason="long", airing={**airing, "unfinished_for": rooms})
        assert build_message("close", both, "en")[1].startswith(f"The air in {names} is not fresh yet, but close"), rooms
    two = _room(state="close_window", close_reason="long", airing={**airing, "unfinished_for": ["Bathroom", "Hall"]})
    assert build_message("close", two, "nl")[1].startswith("De lucht in Bathroom en Hall is nog niet fris, maar doe")
    # More windows than one, and a room whose window is in another room.
    several = _room(state="close_window", close_reason="long", airing=airing, route_windows=2)
    assert build_message("close", several, "en")[1] == (
        "The air in Bathroom is not fresh yet, but close the windows now to keep the warmth in. Air again a little later."
    )
    through = _room(state="close_window", close_reason="long", airing=airing, via_names=["Hall"])
    assert build_message("close", through, "en")[1] == (
        "The air in Bathroom is not fresh yet, but close the window in Hall now to keep the warmth in. Air again a little later."
    )
    # A room that is not fresh itself says that of itself.
    own = _room(state="close_window", close_reason="long", airing={**airing, "unfinished": True})
    assert build_message("close", own, "en")[1].startswith("The air is not fresh yet, but close the window now")
    # No room behind it is named: a window that was left open, as it was.
    for nobody in ([], None):
        left = _room(state="close_window", close_reason="long", airing={**airing, "unfinished_for": nobody})
        assert build_message("close", left, "en") == (
            "Bedroom: close the window",
            "Aired for 52 minutes. Close the window to keep the warmth in.",
        ), nobody
    # Only for a window that is open long: another reason to close says
    # that reason, and its own title.
    for reason, title, starts in (
        ("cooled", "Bedroom: close the window", "The room has cooled by"),
        ("heat", "Bedroom: close the window", "It is warmer outside"),
        ("limit", "Bedroom: time to close the window", "Close the window now so"),
        ("humid", "Bedroom: time to close the window", "The room is now about as humid"),
    ):
        other = _room(state="close_window", close_reason=reason, airing={**airing, "cooled": 2.0})
        said = build_message("close", other, "en")
        assert said[0] == title and said[1].startswith(starts), (reason, said)


def test_a_cooling_airing_closes_as_it_is_no_longer_cooler_outside():
    # Aired to cool down: it closes once it is as warm outside as inside,
    # which is not yet warmer, so the message does not call it warmer.
    room = _room(close_reason="not_cooler", airing={"elapsed_minutes": 40, "cooling": True})
    assert build_message("close", room, "en") == (
        "Bedroom: close the window",
        "It is no longer cooler outside than inside. Close the window before the heat comes in.",
    )
    said = {language: build_message("close", room, language)[1] for language in ("nl", "de", "fr", "es")}
    assert said == {
        "nl": "Buiten is het niet meer koeler dan binnen. Doe het raam dicht voordat de warmte binnenkomt.",
        "de": "Draußen ist es nicht mehr kühler als drinnen. Schließen Sie das Fenster, bevor die Hitze hereinkommt.",
        "fr": "Il fait maintenant au moins aussi chaud dehors que dedans. Fermez la fenêtre avant que la chaleur n'entre.",
        "es": "Fuera ya no hace más fresco que dentro. Cierra la ventana antes de que entre el calor.",
    }
    # Warmer outside is the heat, also for an airing to cool down, and for
    # every room at a shared window, where it names the room it is about.
    warmer = _room(close_reason="heat", airing={"elapsed_minutes": 40, "cooling": True})
    assert build_message("close", warmer, "en")[1].startswith("It is warmer outside than inside now.")
    shared = _room(
        close_reason="heat",
        airing={"elapsed_minutes": 12},
        close_from={"room_name": "Bathroom"},
    )
    assert build_message("close", shared, "en")[1].startswith("It is warmer outside than in Bathroom now.")


def test_missing_values_never_break_a_message():
    title, text = build_message("close", {"close_reason": "cooled"}, "de")
    assert title == "Room: das Fenster schließen"
    assert "? °C" in text
    for kind in ("recommend", "enough", "close"):
        for language in LANGUAGES:
            title, text = build_message(kind, {"room_name": "Bad"}, language)
            assert title and text


def test_humidity_is_only_called_drier_outside_when_it_is():
    title, message = build_message(
        "recommend",
        {"room_name": "Bathroom", "reason": "humidity", "humidity": 72, "minutes": 8, "effect": None},
        "en",
    )
    assert message.startswith("Humidity is 72%. Open a window")


def test_an_airing_the_outdoor_air_cannot_dry_says_why_it_closes():
    _title, text = build_message("close", _room(state="close_window", close_reason="humid"), "en")
    assert text == (
        "The room is now about as humid as the air outside, so airing longer does not dry it. "
        "Close the window."
    )
    # Humidity never closes a window for another room, so this close is
    # always about the room itself.
    _title, text = build_message("close", _room(state="close_window", close_reason="humid"), "nl")
    assert text.startswith("De kamer is nu ongeveer even vochtig als de buitenlucht")
    for language in LANGUAGES:
        assert "close_humid_from" not in messages._TEXT[language]


def test_the_mould_reason_says_how_many_hours_it_knows():
    _title, text = build_message(
        "recommend", _room(reason="mould", surface_humidity_day=84.0, day_hours=9), "en"
    )
    assert text.startswith("Over the past 9 hours the estimated humidity near the coldest wall was about 84%.")
    _title, text = build_message(
        "recommend", _room(reason="mould", surface_humidity_day=84.0, day_hours=24), "en"
    )
    assert text.startswith("Over the past day")


def test_a_phone_that_marks_an_open_window_hears_why_nothing_was_recorded():
    title, text = messages.still_open_message("nl", "Slaapkamer")
    assert title == "Slaapkamer: het raam staat nog open"
    assert text == "Deze luchtbeurt telt vanzelf mee zodra het raam dicht is."
    for language in LANGUAGES:
        title, text = messages.still_open_message(language, "Study")
        assert "Study" in title and text


def test_an_airing_ended_by_the_clock_is_not_called_aired_enough():
    title, message = build_message(
        "enough",
        {"room_name": "Bedroom", "airing": {"unmeasured": True}},
        "en",
    )
    assert title == "Bedroom: airing time is over"
    assert message == "The planned airing time is over. You can close the window."


def test_spanish_reads_well_for_one_minute():
    _title, message = build_message(
        "recommend",
        {"room_name": "Baño", "reason": "co2", "co2": 1300, "minutes": 1},
        "es",
    )
    assert "durante aproximadamente 1 minuto" in message


def test_aired_enough_after_cooling_says_the_room_is_cool():
    title, message = build_message(
        "enough", _room(airing={"cooling": True}, temperature=22.46), "en"
    )
    assert title == "Bedroom: cool enough"
    assert message == "The room is down to 22.5 °C. You can close the window."
    # A sensor that went quiet still wins: then only the clock is known.
    title, _message = build_message(
        "enough", _room(airing={"unmeasured": True, "cooling": True}), "en"
    )
    assert title == "Bedroom: airing time is over"
    # Cooling whose temperature went quiet: check the window, never "cool".
    title, message = build_message(
        "enough", _room(airing={"unmeasured": True, "cooling": True, "cool_unknown": True}), "en"
    )
    assert title == "Bedroom: check the window"
    assert message == (
        "The temperature is unknown now. Close the window once the room feels cool enough."
    )
    title, message = build_message(
        "enough", _room(airing={"unmeasured": True, "cooling": True, "cool_unknown": True}), "nl"
    )
    assert title == "Bedroom: controleer het raam"
    assert "koel genoeg voelt" in message
    # The outdoor temperature it counted on went quiet: the room's own
    # temperature is known, so the message is about the outdoor air.
    blind = _room(airing={"cooling": True, "cool_unknown": True, "outdoor_unknown": True})
    assert build_message("enough", blind, "en") == (
        "Bedroom: check the window",
        "The outdoor temperature is unknown. Close the window once the air coming in no longer feels cooler.",
    )
    said = {language: build_message("enough", blind, language) for language in ("nl", "de", "fr", "es")}
    assert said == {
        "nl": (
            "Bedroom: controleer het raam",
            "De buitentemperatuur is onbekend. Doe het raam dicht zodra de lucht die binnenkomt niet meer koeler voelt.",
        ),
        "de": (
            "Bedroom: das Fenster prüfen",
            "Die Außentemperatur ist unbekannt. Schließen Sie das Fenster, sobald sich die hereinkommende Luft nicht mehr kühler anfühlt.",
        ),
        "fr": (
            "Bedroom : vérifiez la fenêtre",
            "La température extérieure est inconnue. Fermez la fenêtre dès que l'air qui entre ne vous semble plus rafraîchir la pièce.",
        ),
        "es": (
            "Bedroom: revisa la ventana",
            "Se desconoce la temperatura exterior. Cierra la ventana cuando notes que el aire que entra ya no es más fresco.",
        ),
    }
    # An airing for fresh air on a warm day is not called cool.
    title, _message = build_message("enough", _room(airing_reason="cooling", airing={}), "en")
    assert title == "Bedroom: aired enough"


def test_a_shared_window_closing_for_another_room_names_that_room():
    airing = {"cooled": 0.4, "elapsed_minutes": 12}
    _title, cooled = build_message(
        "close",
        _room(
            close_reason="cooled",
            airing=airing,
            close_from={"room_name": "Bathroom", "cooled": 2.06},
        ),
        "en",
    )
    assert cooled == "Bathroom has cooled by 2.1 °C. Close the window to keep the warmth in."
    _title, limit = build_message(
        "close",
        _room(close_reason="limit", airing=airing, close_from={"room_name": "Bathroom", "cooled": None}),
        "nl",
    )
    assert limit == (
        "Doe het raam nu dicht, zodat Bathroom warm blijft. Lucht straks nog een keer."
    )
    # The heat as well: it is warmer outside than in that room, which the
    # readings of this room need not show.
    heat = {
        language: build_message(
            "close",
            _room(close_reason="heat", airing=airing, close_from={"room_name": "Bathroom"}),
            language,
        )[1]
        for language in LANGUAGES
    }
    assert heat == {
        "en": "It is warmer outside than in Bathroom now. Close the window to keep the heat out.",
        "nl": "Buiten is het nu warmer dan in Bathroom. Doe het raam dicht om de warmte buiten te houden.",
        "de": "Draußen ist es jetzt wärmer als in Bathroom. Schließen Sie das Fenster, damit die Hitze draußen bleibt.",
        "fr": "Il fait maintenant plus chaud dehors que dans Bathroom. Fermez la fenêtre pour garder la chaleur dehors.",
        "es": "Ahora hace más calor fuera que en Bathroom. Cierra la ventana para que no entre el calor.",
    }
    # About as warm outside as in this room is about this room alone.
    _title, own = build_message(
        "close",
        _room(close_reason="not_cooler", airing=airing, close_from={"room_name": "Bathroom"}),
        "en",
    )
    assert own.startswith("It is no longer cooler outside than inside.")


def test_the_test_message_is_translated():
    for language in LANGUAGES:
        title, text = messages.test_message(language)
        assert title.startswith("SmartHomeShop")
        assert text
    assert messages.test_message("nl") == (
        "SmartHomeShop: testbericht",
        "Meldingen van luchtadvies komen aan op deze telefoon.",
    )


def test_percentages_have_no_space_in_any_language():
    for language in LANGUAGES:
        for key, sentence in messages._TEXT[language].items():
            assert " %" not in sentence, (language, key)


def test_a_brief_airing_and_the_longest_time_close_with_their_own_reason():
    room = {"room_name": "Bedroom", "close_reason": "brief", "airing": {"brief": "humid"}}
    assert build_message("close", room, "en")[1] == (
        "The planned time is over. Close the window now: the air outside is more humid."
    )
    assert build_message("close", {**room, "airing": {"brief": "hot"}}, "nl")[1] == (
        "De geplande tijd is om. Doe het raam nu dicht: buiten is het warmer."
    )
    # Closed for another room that is already dry: that room is named.
    other = {**room, "airing": {}, "close_from": {"room_name": "Bathroom", "brief": "dry"}}
    assert build_message("close", other, "en")[1] == (
        "The planned time is over. Close the window now: Bathroom is already dry."
    )
    longest = {"room_name": "Bedroom", "close_reason": "limit", "airing": {"limited_by": "maximum"}}
    assert build_message("close", longest, "en")[1] == (
        "This airing has reached the maximum of 30 minutes. Close the window now to keep the warmth in. Air again a little later."
    )


def test_a_message_says_which_other_rooms_its_buttons_count_for():
    room = {
        "room_name": "Kitchen", "reason": "co2", "co2": 1300, "minutes": 10, "state": "air",
        "also_for": ["Hall"], "buttons_for": ["Living room", "Hall"],
    }
    assert build_message("recommend", room, "en")[1].endswith(
        'Keep the door to Hall open too, so it is aired as well. The buttons "Aired" and "Pause 1 hour" also count for Living room and Hall.'
    )
    assert build_message("recommend", room, "de")[1].endswith(
        'Die Schaltflächen "Gelüftet" und "1 Stunde pausieren" gelten auch für Living room und Hall.'
    )
    assert build_message("recommend", room, "nl")[1].endswith(
        'De knoppen "Gelucht" en "1 uur pauzeren" gelden ook voor Living room en Hall.'
    )
    assert build_message("recommend", room, "fr")[1].endswith(
        'Les boutons "Aéré" et "Pause d\'une heure" valent aussi pour Living room et Hall.'
    )
    assert build_message("recommend", room, "es")[1].endswith(
        'Los botones "Ventilado" y "Pausar 1 hora" también cuentan para Living room y Hall.'
    )
