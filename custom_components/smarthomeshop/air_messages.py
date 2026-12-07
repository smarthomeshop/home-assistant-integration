"""The texts of the air advice notifications, in the five panel languages."""

from __future__ import annotations

from typing import Any

from .air_advice import AirSettings, routine_close

LANGUAGES = ("en", "nl", "de", "fr", "es")

_TEXT: dict[str, dict[str, str]] = {
    "en": {
        "recommend_title": "{room}: time to air",
        "enough_title": "{room}: aired enough",
        "time_title": "{room}: airing time is over",
        "check_title": "{room}: check {the_window}",
        "close_title": "{room}: close {the_window}",
        "routine_title": "{room}: time to close {the_window}",
        "wider_title": "{room}: open {the_window} wider",
        "wider": "With somebody in the room, too little fresh air comes in this way. Open {the_window} wider if you can. If not, just keep airing.",
        "wider_closes": "The air is not fresh yet: too little fresh air comes in this way. Open {the_window} wider if you can. In about {duration} it is time to close, to keep the warmth in.",
        "co2": "CO2 is {co2} ppm.",
        "co2_held": "CO2 was {co2} ppm at the last reading.",
        "stale": "The air is getting stale.",
        "humidity": "Humidity is {humidity}% and the air outside is drier.",
        "humidity_only": "Humidity is {humidity}%.",
        "mould": "Over the past day the estimated humidity near the coldest wall was about {surface}%. If it stays that high, mould can grow.",
        "cooling": "It is cooler outside ({outdoor} °C).",
        "warm": "It is {temperature} °C inside.",
        "temperatures": "It is {indoor} °C inside and {outdoor} °C outside.",
        "duration_one": "1 minute",
        "duration_many": "{minutes} minutes",
        "open": "Open {window} for about {duration}.",
        "open_briefly": "Open {window} for only {duration}: {why}",
        "open_cooling": "Open {window} for as long as it stays cooler outside.",
        "open_via": "Open {window} in {via} for about {duration} and {keep_door}.",
        "open_via_briefly": "Open {window} in {via} for only {duration} and {keep_door}: {why}",
        "open_cooling_via": "Open {window} in {via} and {keep_door} for as long as it stays cooler outside.",
        "open_cooling_until": "Open {window} for as long as it stays cooler outside, {until}.",
        "open_cooling_via_until": "Open {window} in {via} and {keep_door} for as long as it stays cooler outside, {until}.",
        "cool_until_room": "until the room is down to {target} °C",
        "cool_until_in": "until it is down to {target} °C in {rooms}",
        "why_humid": "the air outside is more humid.",
        "why_hot": "it is warmer outside.",
        "why_dry": "the room is already dry.",
        "why_cold": "longer would cool the room too far.",
        "why_cold_for": "longer would cool {room} too far.",
        "enough": "The air is refreshed. You can close {the_window}.",
        "enough_co2": "CO2 is down to {co2} ppm. You can close {the_window}.",
        "enough_time": "The planned airing time is over. You can close {the_window}.",
        "enough_cool_unknown": "The temperature is unknown now. Close {the_window} once the room feels cool enough.",
        "enough_outdoor_unknown": "The outdoor temperature is unknown. Close {the_window} once the air coming in no longer feels cooler.",
        "close_cooled": "The room has cooled by {cooled} °C. Close {the_window} to keep the warmth in.",
        "close_long": "Aired for {elapsed} minutes. Close {the_window} to keep the warmth in.",
        "close_unfinished": "The air is not fresh yet, but close {the_window} now to keep the warmth in. Air again a little later.",
        "close_unfinished_for": "The air in {rooms} is not fresh yet, but close {the_window} now to keep the warmth in. Air again a little later.",
        "close_heat": "It is warmer outside than inside now. Close {the_window} to keep the heat out.",
        "close_not_cooler": "It is no longer cooler outside than inside. Close {the_window} before the heat comes in.",
        "close_limit": "Close {the_window} now so the room stays warm. Air again a little later.",
        "cool_title": "{room}: cool enough",
        "enough_cool": "The room is down to {temperature} °C. You can close {the_window}.",
        "close_cooled_from": "{other} has cooled by {cooled} °C. Close {the_window} to keep the warmth in.",
        "close_limit_from": "Close {the_window} now so {other} stays warm. Air again a little later.",
        "close_heat_from": "It is warmer outside than in {other} now. Close {the_window} to keep the heat out.",
        "mould_hours": "Over the past {hours} hours the estimated humidity near the coldest wall was about {surface}%. If it stays that high, mould can grow.",
        "close_humid": "The room is now about as humid as the air outside, so airing longer does not dry it. Close {the_window}.",
        "close_brief": "The planned time is over. Close {the_window} now: {why}",
        "close_maximum": "This airing has reached the maximum of {minutes} minutes. Close {the_window} now to keep the warmth in. Air again a little later.",
        "why_dry_for": "{room} is already dry.",
        "buttons_also": "The buttons \"{done}\" and \"{snooze}\" also count for {rooms}.",
        "detected": "This airing was recognised from the measurements, not from a window contact. No window open? Tap this message and choose \"I did not air\" on the room's card.",
        "open_title": "{room}: the window is still open",
        "still_open": "This airing is recorded automatically once the window is closed.",
        "test_title": "SmartHomeShop: test message",
        "test": "Air advice messages reach this phone.",
        "done": "Aired",
        "snooze": "Pause 1 hour",
        "and": "and",
        "decimal": ".",
        "a_window": "a window",
        "the_windows": "the windows",
        "the_window": "the window",
        "in_room": "{what} in {via}",
        "keep_door": "keep the door open",
        "keep_doors": "keep the doors open",
        "also_one": "Keep the door to {rooms} open too, so it is aired as well.",
        "also_many": "Keep the doors to {rooms} open too, so they are aired as well.",
        "also_cool_one": "Keep the door to {rooms} open too, so it cools down as well.",
        "also_cool_many": "Keep the doors to {rooms} open too, so they cool down as well.",
    },
    "nl": {
        "recommend_title": "{room}: tijd om te luchten",
        "enough_title": "{room}: genoeg gelucht",
        "time_title": "{room}: de luchttijd is om",
        "check_title": "{room}: controleer {the_window}",
        "close_title": "{room}: doe {the_window} dicht",
        "routine_title": "{room}: tijd om {the_window} dicht te doen",
        "wider_title": "{room}: zet {the_window} verder open",
        "wider": "Met iemand in de kamer komt er zo te weinig frisse lucht binnen. Zet {the_window} verder open als dat kan. Lukt dat niet, blijf dan gewoon luchten.",
        "wider_closes": "De lucht is nog niet fris: er komt zo te weinig frisse lucht binnen. Zet {the_window} verder open als dat kan. Over ongeveer {duration} is het tijd om dicht te doen, om de warmte binnen te houden.",
        "co2": "CO2 is {co2} ppm.",
        "co2_held": "CO2 was {co2} ppm bij de laatste meting.",
        "stale": "De lucht wordt muf.",
        "humidity": "De luchtvochtigheid is {humidity}% en de buitenlucht is droger.",
        "humidity_only": "De luchtvochtigheid is {humidity}%.",
        "mould": "Het afgelopen etmaal was de geschatte luchtvochtigheid bij de koudste muur ongeveer {surface}%. Blijft dat zo, dan kan er schimmel groeien.",
        "cooling": "Buiten is het koeler ({outdoor} °C).",
        "warm": "Binnen is het {temperature} °C.",
        "temperatures": "Het is binnen {indoor} °C en buiten {outdoor} °C.",
        "duration_one": "1 minuut",
        "duration_many": "{minutes} minuten",
        "open": "Zet {window} ongeveer {duration} open.",
        "open_briefly": "Zet {window} maar {duration} open: {why}",
        "open_cooling": "Zet {window} open zolang het buiten koeler blijft.",
        "open_via": "Zet {window} in {via} ongeveer {duration} open en {keep_door}.",
        "open_via_briefly": "Zet {window} in {via} maar {duration} open en {keep_door}: {why}",
        "open_cooling_via": "Zet {window} in {via} open en {keep_door} zolang het buiten koeler blijft.",
        "open_cooling_until": "Zet {window} open zolang het buiten koeler blijft, {until}.",
        "open_cooling_via_until": "Zet {window} in {via} open en {keep_door} zolang het buiten koeler blijft, {until}.",
        "cool_until_room": "tot de kamer is afgekoeld naar {target} °C",
        "cool_until_in": "tot het in {rooms} is afgekoeld naar {target} °C",
        "why_humid": "de buitenlucht is vochtiger.",
        "why_hot": "buiten is het warmer.",
        "why_dry": "de kamer is al droog.",
        "why_cold": "langer koelt de kamer te ver af.",
        "why_cold_for": "langer koelt {room} te ver af.",
        "enough": "De lucht is ververst. Je kunt {the_window} dichtdoen.",
        "enough_co2": "CO2 is gezakt naar {co2} ppm. Je kunt {the_window} dichtdoen.",
        "enough_time": "De geplande luchttijd is voorbij. Je kunt {the_window} dichtdoen.",
        "enough_cool_unknown": "De temperatuur is nu onbekend. Doe {the_window} dicht zodra de kamer koel genoeg voelt.",
        "enough_outdoor_unknown": "De buitentemperatuur is onbekend. Doe {the_window} dicht zodra de lucht die binnenkomt niet meer koeler voelt.",
        "close_cooled": "De kamer is {cooled} °C afgekoeld. Doe {the_window} dicht om de warmte binnen te houden.",
        "close_long": "Al {elapsed} minuten gelucht. Doe {the_window} dicht om de warmte binnen te houden.",
        "close_unfinished": "De lucht is nog niet fris, maar doe {the_window} nu dicht om de warmte binnen te houden. Lucht straks nog een keer.",
        "close_unfinished_for": "De lucht in {rooms} is nog niet fris, maar doe {the_window} nu dicht om de warmte binnen te houden. Lucht straks nog een keer.",
        "close_heat": "Buiten is het nu warmer dan binnen. Doe {the_window} dicht om de warmte buiten te houden.",
        "close_not_cooler": "Buiten is het niet meer koeler dan binnen. Doe {the_window} dicht voordat de warmte binnenkomt.",
        "close_limit": "Doe {the_window} nu dicht, zodat de kamer warm blijft. Lucht straks nog een keer.",
        "cool_title": "{room}: koel genoeg",
        "enough_cool": "De kamer is gezakt naar {temperature} °C. Je kunt {the_window} dichtdoen.",
        "close_cooled_from": "{other} is {cooled} °C afgekoeld. Doe {the_window} dicht om de warmte binnen te houden.",
        "close_limit_from": "Doe {the_window} nu dicht, zodat {other} warm blijft. Lucht straks nog een keer.",
        "close_heat_from": "Buiten is het nu warmer dan in {other}. Doe {the_window} dicht om de warmte buiten te houden.",
        "mould_hours": "De afgelopen {hours} uur was de geschatte luchtvochtigheid bij de koudste muur ongeveer {surface}%. Blijft dat zo, dan kan er schimmel groeien.",
        "close_humid": "De kamer is nu ongeveer even vochtig als de buitenlucht, dus langer luchten droogt niet meer. Doe {the_window} dicht.",
        "close_brief": "De geplande tijd is om. Doe {the_window} nu dicht: {why}",
        "close_maximum": "Deze luchtbeurt heeft de maximale tijd van {minutes} minuten bereikt. Doe {the_window} nu dicht om de warmte binnen te houden. Lucht straks nog een keer.",
        "why_dry_for": "{room} is al droog.",
        "buttons_also": "De knoppen \"{done}\" en \"{snooze}\" gelden ook voor {rooms}.",
        "detected": "Deze luchtbeurt is herkend aan de metingen, niet via een raamcontact. Stond er geen raam open? Tik op dit bericht en kies \"Ik heb niet gelucht\" op de kaart van de kamer.",
        "open_title": "{room}: het raam staat nog open",
        "still_open": "Deze luchtbeurt telt vanzelf mee zodra het raam dicht is.",
        "test_title": "SmartHomeShop: testbericht",
        "test": "Meldingen van luchtadvies komen aan op deze telefoon.",
        "done": "Gelucht",
        "snooze": "1 uur pauzeren",
        "and": "en",
        "decimal": ",",
        "a_window": "een raam",
        "the_windows": "de ramen",
        "the_window": "het raam",
        "in_room": "{what} in {via}",
        "keep_door": "laat de deur openstaan",
        "keep_doors": "laat de deuren openstaan",
        "also_one": "Laat ook de deur naar {rooms} openstaan, dan wordt die ook gelucht.",
        "also_many": "Laat ook de deuren naar {rooms} openstaan, dan worden die ook gelucht.",
        "also_cool_one": "Laat ook de deur naar {rooms} openstaan, dan koelt die ook af.",
        "also_cool_many": "Laat ook de deuren naar {rooms} openstaan, dan koelen die ook af.",
    },
    "de": {
        "recommend_title": "{room}: Zeit zum Lüften",
        "enough_title": "{room}: genug gelüftet",
        "time_title": "{room}: Lüftungszeit ist um",
        "check_title": "{room}: {the_window} prüfen",
        "close_title": "{room}: {the_window} schließen",
        "routine_title": "{room}: Zeit, {the_window} zu schließen",
        "wider_title": "{room}: {the_window} weiter öffnen",
        "wider": "Solange jemand im Raum ist, kommt so zu wenig frische Luft herein. Öffnen Sie {the_window} weiter, wenn das geht. Wenn nicht, lüften Sie einfach weiter.",
        "wider_closes": "Die Luft ist noch nicht frisch: So kommt zu wenig frische Luft herein. Öffnen Sie {the_window} weiter, wenn das geht. In etwa {duration} ist es Zeit zu schließen, damit die Wärme drin bleibt.",
        "co2": "CO2 liegt bei {co2} ppm.",
        "co2_held": "CO2 lag bei der letzten Messung bei {co2} ppm.",
        "stale": "Die Luft wird stickig.",
        "humidity": "Die Luftfeuchtigkeit beträgt {humidity}% und die Außenluft ist trockener.",
        "humidity_only": "Die Luftfeuchtigkeit beträgt {humidity}%.",
        "mould": "Am vergangenen Tag lag die geschätzte Luftfeuchtigkeit an der kältesten Wand bei etwa {surface}%. Bleibt das so, kann sich Schimmel bilden.",
        "cooling": "Draußen ist es kühler ({outdoor} °C).",
        "warm": "Drinnen sind es {temperature} °C.",
        "temperatures": "Es sind innen {indoor} °C und außen {outdoor} °C.",
        "duration_one": "1 Minute",
        "duration_many": "{minutes} Minuten",
        "open": "Öffnen Sie {window} für etwa {duration}.",
        "open_briefly": "Öffnen Sie {window} nur {duration}: {why}",
        "open_cooling": "Öffnen Sie {window}, solange es draußen kühler bleibt.",
        "open_via": "Öffnen Sie {window} in {via} für etwa {duration} und {keep_door}.",
        "open_via_briefly": "Öffnen Sie {window} in {via} nur {duration} und {keep_door}: {why}",
        "open_cooling_via": "Öffnen Sie {window} in {via} und {keep_door}, solange es draußen kühler bleibt.",
        "open_cooling_until": "Öffnen Sie {window}, solange es draußen kühler bleibt, {until}.",
        "open_cooling_via_until": "Öffnen Sie {window} in {via} und {keep_door}, solange es draußen kühler bleibt, {until}.",
        "cool_until_room": "bis der Raum auf {target} °C abgekühlt ist",
        "cool_until_in": "bis es in {rooms} auf {target} °C abgekühlt ist",
        "why_humid": "die Außenluft ist feuchter.",
        "why_hot": "draußen ist es wärmer.",
        "why_dry": "der Raum ist bereits trocken.",
        "why_cold": "längeres Lüften würde den Raum zu stark auskühlen.",
        "why_cold_for": "längeres Lüften würde {room} zu stark auskühlen.",
        "enough": "Die Luft ist erneuert. Sie können {the_window} schließen.",
        "enough_co2": "CO2 ist auf {co2} ppm gesunken. Sie können {the_window} schließen.",
        "enough_time": "Die geplante Lüftungszeit ist vorbei. Sie können {the_window} schließen.",
        "enough_cool_unknown": "Die Temperatur ist jetzt unbekannt. Schließen Sie {the_window}, sobald sich der Raum kühl genug anfühlt.",
        "enough_outdoor_unknown": "Die Außentemperatur ist unbekannt. Schließen Sie {the_window}, sobald sich die hereinkommende Luft nicht mehr kühler anfühlt.",
        "close_cooled": "Der Raum ist um {cooled} °C abgekühlt. Schließen Sie {the_window}, damit die Wärme drin bleibt.",
        "close_long": "Seit {elapsed} Minuten gelüftet. Schließen Sie {the_window}, damit die Wärme drin bleibt.",
        "close_unfinished": "Die Luft ist noch nicht frisch, aber schließen Sie {the_window} jetzt, damit die Wärme drin bleibt. Lüften Sie etwas später noch einmal.",
        "close_unfinished_for": "Die Luft in {rooms} ist noch nicht frisch, aber schließen Sie {the_window} jetzt, damit die Wärme drin bleibt. Lüften Sie etwas später noch einmal.",
        "close_heat": "Draußen ist es jetzt wärmer als drinnen. Schließen Sie {the_window}, damit die Hitze draußen bleibt.",
        "close_not_cooler": "Draußen ist es nicht mehr kühler als drinnen. Schließen Sie {the_window}, bevor die Hitze hereinkommt.",
        "close_limit": "Schließen Sie {the_window} jetzt, damit der Raum warm bleibt. Lüften Sie etwas später noch einmal.",
        "cool_title": "{room}: kühl genug",
        "enough_cool": "Der Raum ist auf {temperature} °C gesunken. Sie können {the_window} schließen.",
        "close_cooled_from": "{other} ist um {cooled} °C abgekühlt. Schließen Sie {the_window}, damit die Wärme drin bleibt.",
        "close_limit_from": "Schließen Sie {the_window} jetzt, damit {other} warm bleibt. Lüften Sie etwas später noch einmal.",
        "close_heat_from": "Draußen ist es jetzt wärmer als in {other}. Schließen Sie {the_window}, damit die Hitze draußen bleibt.",
        "mould_hours": "In den vergangenen {hours} Stunden lag die geschätzte Luftfeuchtigkeit an der kältesten Wand bei etwa {surface}%. Bleibt das so, kann sich Schimmel bilden.",
        "close_humid": "Der Raum ist jetzt etwa so feucht wie die Außenluft, längeres Lüften trocknet ihn nicht mehr. Schließen Sie {the_window}.",
        "close_brief": "Die geplante Zeit ist um. Schließen Sie {the_window} jetzt: {why}",
        "close_maximum": "Diese Lüftung hat die Höchstdauer von {minutes} Minuten erreicht. Schließen Sie {the_window} jetzt, damit die Wärme drin bleibt. Lüften Sie etwas später noch einmal.",
        "why_dry_for": "{room} ist bereits trocken.",
        "buttons_also": "Die Schaltflächen \"{done}\" und \"{snooze}\" gelten auch für {rooms}.",
        "detected": "Diese Lüftung wurde an den Messwerten erkannt, nicht über einen Fensterkontakt. War kein Fenster offen? Tippen Sie auf diese Nachricht und wählen Sie auf der Karte des Raums \"Ich habe nicht gelüftet\".",
        "open_title": "{room}: das Fenster ist noch offen",
        "still_open": "Diese Lüftung wird automatisch erfasst, sobald das Fenster geschlossen ist.",
        "test_title": "SmartHomeShop: Testnachricht",
        "test": "Benachrichtigungen der Lüftungsempfehlung kommen auf diesem Telefon an.",
        "done": "Gelüftet",
        "snooze": "1 Stunde pausieren",
        "and": "und",
        "decimal": ",",
        "a_window": "ein Fenster",
        "the_windows": "die Fenster",
        "the_window": "das Fenster",
        "in_room": "{what} in {via}",
        "keep_door": "lassen Sie die Tür offen",
        "keep_doors": "lassen Sie die Türen offen",
        "also_one": "Lassen Sie auch die Tür zu {rooms} offen, damit dort ebenfalls gelüftet wird.",
        "also_many": "Lassen Sie auch die Türen zu {rooms} offen, damit dort ebenfalls gelüftet wird.",
        "also_cool_one": "Lassen Sie auch die Tür zu {rooms} offen, damit es dort ebenfalls abkühlt.",
        "also_cool_many": "Lassen Sie auch die Türen zu {rooms} offen, damit es dort ebenfalls abkühlt.",
    },
    "fr": {
        "recommend_title": "{room} : il est temps d'aérer",
        "enough_title": "{room} : assez aéré",
        "time_title": "{room} : temps d'aération écoulé",
        "check_title": "{room} : vérifiez {the_window}",
        "close_title": "{room} : fermez {the_window}",
        "routine_title": "{room} : il est temps de fermer {the_window}",
        "wider_title": "{room} : ouvrez davantage {the_window}",
        "wider": "Avec quelqu'un dans la pièce, trop peu d'air frais entre ainsi. Ouvrez davantage {the_window} si vous le pouvez. Sinon, continuez simplement d'aérer.",
        "wider_closes": "L'air n'est pas encore frais : trop peu d'air frais entre ainsi. Ouvrez davantage {the_window} si vous le pouvez. Dans environ {duration}, il sera temps de fermer pour garder la chaleur.",
        "co2": "Le CO2 est à {co2} ppm.",
        "co2_held": "Le CO2 était à {co2} ppm à la dernière mesure.",
        "stale": "L'air devient vicié.",
        "humidity": "L'humidité est de {humidity}% et l'air extérieur est plus sec.",
        "humidity_only": "L'humidité est de {humidity}%.",
        "mould": "Ces dernières 24 heures, l'humidité estimée près du mur le plus froid était d'environ {surface}%. Si cela dure, de la moisissure peut se former.",
        "cooling": "Il fait plus frais dehors ({outdoor} °C).",
        "warm": "Il fait {temperature} °C à l'intérieur.",
        "temperatures": "Il fait {indoor} °C dedans et {outdoor} °C dehors.",
        "duration_one": "1 minute",
        "duration_many": "{minutes} minutes",
        "open": "Ouvrez {window} pendant environ {duration}.",
        "open_briefly": "Ouvrez {window} seulement {duration} : {why}",
        "open_cooling": "Ouvrez {window} tant qu'il fait plus frais dehors.",
        "open_via": "Ouvrez {window} dans {via} pendant environ {duration} et {keep_door}.",
        "open_via_briefly": "Ouvrez {window} dans {via} seulement {duration} et {keep_door} : {why}",
        "open_cooling_via": "Ouvrez {window} dans {via} et {keep_door} tant qu'il fait plus frais dehors.",
        "open_cooling_until": "Ouvrez {window} tant qu'il fait plus frais dehors, {until}.",
        "open_cooling_via_until": "Ouvrez {window} dans {via} et {keep_door} tant qu'il fait plus frais dehors, {until}.",
        "cool_until_room": "jusqu'à ce que la pièce soit redescendue à {target} °C",
        "cool_until_in": "jusqu'à ce que la température soit redescendue à {target} °C dans {rooms}",
        "why_humid": "l'air extérieur est plus humide.",
        "why_hot": "il fait plus chaud dehors.",
        "why_dry": "la pièce est déjà sèche.",
        "why_cold": "aérer plus longtemps refroidirait trop la pièce.",
        "why_cold_for": "aérer plus longtemps refroidirait trop {room}.",
        "enough": "L'air est renouvelé. Vous pouvez fermer {the_window}.",
        "enough_co2": "Le CO2 est descendu à {co2} ppm. Vous pouvez fermer {the_window}.",
        "enough_time": "La durée d'aération prévue est écoulée. Vous pouvez fermer {the_window}.",
        "enough_cool_unknown": "La température est maintenant inconnue. Fermez {the_window} dès que la pièce vous semble assez fraîche.",
        "enough_outdoor_unknown": "La température extérieure est inconnue. Fermez {the_window} dès que l'air qui entre ne vous semble plus rafraîchir la pièce.",
        "close_cooled": "La pièce a perdu {cooled} °C. Fermez {the_window} pour garder la chaleur.",
        "close_long": "Aération depuis {elapsed} minutes. Fermez {the_window} pour garder la chaleur.",
        "close_unfinished": "L'air n'est pas encore frais, mais fermez {the_window} maintenant pour garder la chaleur. Aérez de nouveau un peu plus tard.",
        "close_unfinished_for": "L'air dans {rooms} n'est pas encore frais, mais fermez {the_window} maintenant pour garder la chaleur. Aérez de nouveau un peu plus tard.",
        "close_heat": "Il fait maintenant plus chaud dehors que dedans. Fermez {the_window} pour garder la chaleur dehors.",
        "close_not_cooler": "Il fait maintenant au moins aussi chaud dehors que dedans. Fermez {the_window} avant que la chaleur n'entre.",
        "close_limit": "Fermez {the_window} maintenant pour garder la pièce au chaud. Aérez de nouveau un peu plus tard.",
        "cool_title": "{room} : assez frais",
        "enough_cool": "La pièce est descendue à {temperature} °C. Vous pouvez fermer {the_window}.",
        "close_cooled_from": "{other} a perdu {cooled} °C. Fermez {the_window} pour garder la chaleur.",
        "close_limit_from": "Fermez {the_window} maintenant pour garder {other} au chaud. Aérez de nouveau un peu plus tard.",
        "close_heat_from": "Il fait maintenant plus chaud dehors que dans {other}. Fermez {the_window} pour garder la chaleur dehors.",
        "mould_hours": "Ces dernières {hours} heures, l'humidité estimée près du mur le plus froid était d'environ {surface}%. Si cela dure, de la moisissure peut se former.",
        "close_humid": "La pièce est maintenant à peu près aussi humide que l'air extérieur : aérer plus longtemps ne l'assèche plus. Fermez {the_window}.",
        "close_brief": "Le temps prévu est écoulé. Fermez {the_window} maintenant : {why}",
        "close_maximum": "Cette aération a atteint la durée maximale de {minutes} minutes. Fermez {the_window} maintenant pour garder la chaleur. Aérez de nouveau un peu plus tard.",
        "why_dry_for": "l'air de {room} est déjà sec.",
        "buttons_also": "Les boutons \"{done}\" et \"{snooze}\" valent aussi pour {rooms}.",
        "detected": "Cette aération a été reconnue grâce aux mesures, pas par un contact de fenêtre. Aucune fenêtre ouverte ? Touchez ce message, puis \"Je n'ai pas aéré\" sur la carte de la pièce.",
        "open_title": "{room} : la fenêtre est encore ouverte",
        "still_open": "Cette aération sera enregistrée automatiquement dès que la fenêtre sera fermée.",
        "test_title": "SmartHomeShop : message de test",
        "test": "Les notifications du conseil d'aération arrivent sur ce téléphone.",
        "done": "Aéré",
        "snooze": "Pause d'une heure",
        "and": "et",
        "decimal": ",",
        "a_window": "une fenêtre",
        "the_windows": "les fenêtres",
        "the_window": "la fenêtre",
        "in_room": "{what} dans {via}",
        "keep_door": "laissez la porte ouverte",
        "keep_doors": "laissez les portes ouvertes",
        "also_one": "Laissez aussi la porte de {rooms} ouverte pour aérer cette pièce en même temps.",
        "also_many": "Laissez aussi les portes de {rooms} ouvertes pour aérer ces pièces en même temps.",
        "also_cool_one": "Laissez aussi la porte de {rooms} ouverte pour rafraîchir cette pièce en même temps.",
        "also_cool_many": "Laissez aussi les portes de {rooms} ouvertes pour rafraîchir ces pièces en même temps.",
    },
    "es": {
        "recommend_title": "{room}: hora de ventilar",
        "enough_title": "{room}: ya está ventilado",
        "time_title": "{room}: tiempo de ventilación cumplido",
        "check_title": "{room}: revisa {the_window}",
        "close_title": "{room}: cierra {the_window}",
        "routine_title": "{room}: hora de cerrar {the_window}",
        "wider_title": "{room}: abre más {the_window}",
        "wider": "Con alguien en la habitación, así entra demasiado poco aire fresco. Abre más {the_window} si puedes. Si no, sigue ventilando.",
        "wider_closes": "El aire aún no está fresco: así entra demasiado poco aire fresco. Abre más {the_window} si puedes. En aproximadamente {duration} será hora de cerrar para conservar el calor.",
        "co2": "El CO2 es de {co2} ppm.",
        "co2_held": "El CO2 era de {co2} ppm en la última medición.",
        "stale": "El aire se está cargando.",
        "humidity": "La humedad es del {humidity}% y el aire exterior es más seco.",
        "humidity_only": "La humedad es del {humidity}%.",
        "mould": "En el último día, la humedad estimada junto a la pared más fría fue de un {surface}%. Si sigue así, puede aparecer moho.",
        "cooling": "Fuera hace más fresco ({outdoor} °C).",
        "warm": "Dentro hay {temperature} °C.",
        "temperatures": "Hay {indoor} °C dentro y {outdoor} °C fuera.",
        "duration_one": "1 minuto",
        "duration_many": "{minutes} minutos",
        "open": "Abre {window} durante aproximadamente {duration}.",
        "open_briefly": "Abre {window} solo {duration}: {why}",
        "open_cooling": "Abre {window} mientras fuera siga haciendo más fresco.",
        "open_via": "Abre {window} en {via} durante aproximadamente {duration} y {keep_door}.",
        "open_via_briefly": "Abre {window} en {via} solo {duration} y {keep_door}: {why}",
        "open_cooling_via": "Abre {window} en {via} y {keep_door} mientras fuera siga haciendo más fresco.",
        "open_cooling_until": "Abre {window} mientras fuera siga haciendo más fresco, {until}.",
        "open_cooling_via_until": "Abre {window} en {via} y {keep_door} mientras fuera siga haciendo más fresco, {until}.",
        "cool_until_room": "hasta que la habitación baje a {target} °C",
        "cool_until_in": "hasta que la temperatura en {rooms} baje a {target} °C",
        "why_humid": "el aire exterior es más húmedo.",
        "why_hot": "fuera hace más calor.",
        "why_dry": "la habitación ya está seca.",
        "why_cold": "más tiempo enfriaría demasiado la habitación.",
        "why_cold_for": "más tiempo enfriaría demasiado {room}.",
        "enough": "El aire está renovado. Puedes cerrar {the_window}.",
        "enough_co2": "El CO2 ha bajado a {co2} ppm. Puedes cerrar {the_window}.",
        "enough_time": "El tiempo de ventilación previsto ha terminado. Puedes cerrar {the_window}.",
        "enough_cool_unknown": "Ahora se desconoce la temperatura. Cierra {the_window} cuando notes la habitación lo bastante fresca.",
        "enough_outdoor_unknown": "Se desconoce la temperatura exterior. Cierra {the_window} cuando notes que el aire que entra ya no es más fresco.",
        "close_cooled": "La habitación se ha enfriado {cooled} °C. Cierra {the_window} para conservar el calor.",
        "close_long": "Llevas {elapsed} minutos ventilando. Cierra {the_window} para conservar el calor.",
        "close_unfinished": "El aire aún no está fresco, pero cierra {the_window} ahora para conservar el calor. Vuelve a ventilar un poco más tarde.",
        "close_unfinished_for": "El aire en {rooms} aún no está fresco, pero cierra {the_window} ahora para conservar el calor. Vuelve a ventilar un poco más tarde.",
        "close_heat": "Ahora hace más calor fuera que dentro. Cierra {the_window} para que no entre el calor.",
        "close_not_cooler": "Fuera ya no hace más fresco que dentro. Cierra {the_window} antes de que entre el calor.",
        "close_limit": "Cierra {the_window} ahora para que la habitación siga caliente. Vuelve a ventilar un poco más tarde.",
        "cool_title": "{room}: ya está fresco",
        "enough_cool": "La habitación ha bajado a {temperature} °C. Puedes cerrar {the_window}.",
        "close_cooled_from": "{other} se ha enfriado {cooled} °C. Cierra {the_window} para conservar el calor.",
        "close_limit_from": "Cierra {the_window} ahora para que {other} siga caliente. Vuelve a ventilar un poco más tarde.",
        "close_heat_from": "Ahora hace más calor fuera que en {other}. Cierra {the_window} para que no entre el calor.",
        "mould_hours": "En las últimas {hours} horas, la humedad estimada junto a la pared más fría fue de un {surface}%. Si sigue así, puede aparecer moho.",
        "close_humid": "La habitación ya está casi tan húmeda como el aire de fuera, así que ventilar más no la seca. Cierra {the_window}.",
        "close_brief": "El tiempo previsto ha terminado. Cierra {the_window} ahora: {why}",
        "close_maximum": "Esta ventilación ha llegado al tiempo máximo de {minutes} minutos. Cierra {the_window} ahora para conservar el calor. Vuelve a ventilar un poco más tarde.",
        "why_dry_for": "el aire de {room} ya está seco.",
        "buttons_also": "Los botones \"{done}\" y \"{snooze}\" también cuentan para {rooms}.",
        "detected": "Esta ventilación se ha reconocido por las mediciones, no por un contacto de ventana. ¿No había ninguna ventana abierta? Toca este mensaje y elige \"No he ventilado\" en la tarjeta de la habitación.",
        "open_title": "{room}: la ventana sigue abierta",
        "still_open": "Esta ventilación se anotará sola en cuanto cierres la ventana.",
        "test_title": "SmartHomeShop: mensaje de prueba",
        "test": "Los avisos del consejo de ventilación llegan a este teléfono.",
        "done": "Ventilado",
        "snooze": "Pausar 1 hora",
        "and": "y",
        "decimal": ",",
        "a_window": "una ventana",
        "the_windows": "las ventanas",
        "the_window": "la ventana",
        "in_room": "{what} en {via}",
        "keep_door": "deja la puerta abierta",
        "keep_doors": "deja las puertas abiertas",
        "also_one": "Deja también abierta la puerta de {rooms} para ventilar esa habitación a la vez.",
        "also_many": "Deja también abiertas las puertas de {rooms} para ventilar esas habitaciones a la vez.",
        "also_cool_one": "Deja también abierta la puerta de {rooms} para refrescar esa habitación a la vez.",
        "also_cool_many": "Deja también abiertas las puertas de {rooms} para refrescar esas habitaciones a la vez.",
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


def _number(value: Any, digits: int = 0, text: dict[str, str] | None = None) -> str:
    if value is None:
        return "?"
    if not digits:
        return str(round(value))
    shown = f"{value:.{digits}f}"
    # Written as the language writes it: 1,5 °C in Dutch, German, French and Spanish.
    return shown.replace(".", text["decimal"]) if text else shown


def _temperatures(room: dict[str, Any], text: dict[str, str]) -> str | None:
    """Return how warm it is in the room and outside, when both are known."""
    indoor, outdoor = room.get("temperature"), room.get("outdoor_temperature")
    if indoor is None or outdoor is None:
        return None
    return text["temperatures"].format(
        indoor=_number(indoor, 1, text), outdoor=_number(outdoor, 1, text)
    )


def _warmer_outside(room: dict[str, Any]) -> bool:
    """Tell whether it is warmer outside than in the room, as measured."""
    outdoor, indoor = room.get("outdoor_temperature"), room.get("temperature")
    return outdoor is not None and indoor is not None and outdoor > indoor


def _names(names: list[str], text: dict[str, str]) -> str:
    if len(names) <= 1:
        return "".join(names)
    return f"{', '.join(names[:-1])} {text['and']} {names[-1]}"


def test_message(language: str | None) -> tuple[str, str]:
    """Return the title and the text of the test notification."""
    text = _TEXT[message_language(language)]
    return text["test_title"], text["test"]


def still_open_message(language: str | None, room: str) -> tuple[str, str]:
    """Return the answer to Aired on a phone while the window is still open."""
    text = _TEXT[message_language(language)]
    return text["open_title"].format(room=room), text["still_open"]


def build_message(
    kind: str, room: dict[str, Any], language: str | None
) -> tuple[str, str]:
    """Return the title and the text of one notification.

    `kind` is "recommend", "enough", "close" or "wider"; `room` the advice
    of the room as the air runtime publishes it.
    """
    title, message = _message(kind, room, language)
    if kind in ("enough", "close", "wider") and (room.get("airing") or {}).get("source") == "detected":
        # No window contact saw this airing: an open door between two rooms
        # can look the same, so the message says how it was noticed and how
        # to take it back, as the card does. A tap on the message opens that
        # card (`_tap_target` in air_runtime.py).
        message = f"{message} {_TEXT[message_language(language)]['detected']}"
    return title, message


def _message(kind: str, room: dict[str, Any], language: str | None) -> tuple[str, str]:
    """Return the title and the text of a notification for what the room measures."""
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

    if kind == "wider":
        # Still airing, and with who is in the room too little fresh air
        # comes in through the window, as the card has said for a while.
        # In the heating season the window closes for the warmth before
        # the air is fresh: the message says when, as the card does.
        left = airing.get("remaining_minutes")
        if airing.get("closes_first") and left:
            duration = (
                text["duration_one"]
                if round(left) == 1
                else text["duration_many"].format(minutes=_number(left))
            )
            return title, text["wider_closes"].format(the_window=the_window, duration=duration)
        return title, text["wider"].format(the_window=the_window)

    if kind == "enough":
        if airing.get("cool_unknown"):
            # Aired to cool down, and the temperature is not reported any
            # more: nobody knows whether the room is cool, the user decides.
            title = text["check_title"].format(room=name, the_window=the_window)
            # The outdoor temperature it counted on is gone: nobody knows
            # whether it is still cooler outside.
            unknown = "outdoor" if airing.get("outdoor_unknown") else "cool"
            return title, text[f"enough_{unknown}_unknown"].format(the_window=the_window)
        if airing.get("unmeasured") or airing.get("timed"):
            # A sensor went quiet, or the outdoor air is unknown so the
            # humidity could not be judged: the clock ended it, nobody knows
            # the air is fresh.
            title = text["time_title"].format(room=name)
            return title, text["enough_time"].format(the_window=the_window)
        if airing.get("cooling"):
            # Aired to cool down: the room is cool now, as measured.
            title = text["cool_title"].format(room=name)
            return title, text["enough_cool"].format(
                temperature=_number(room.get("temperature"), 1, text), the_window=the_window
            )
        # A held reading is the sensor's own last one and keeps its number.
        measured = room.get("co2") is not None and (
            not room.get("co2_estimated") or room.get("co2_held")
        )
        if measured and room.get("airing_reason") == "co2":
            return title, text["enough_co2"].format(
                co2=_number(room.get("co2")), the_window=the_window
            )
        return title, text["enough"].format(the_window=the_window)

    if kind == "close":
        reason = room.get("close_reason")
        source = room.get("close_from") or {}
        if routine_close(reason, airing):
            # The airing went as planned: time to close, as the card says.
            # Also when the heating season ends it before the air is fresh.
            title = text["routine_title"].format(room=name, the_window=the_window)
        if reason == "heat" and source.get("room_name"):
            # The shared window closes for the heat in another room, which
            # the readings of this room need not show: name that room.
            return title, text["close_heat_from"].format(
                other=source["room_name"], the_window=the_window
            )
        if reason in ("heat", "not_cooler"):
            # Warmer outside lets the heat in. About as warm as inside does
            # not yet, but an airing to cool down gains nothing from it.
            return title, text[f"close_{reason}"].format(the_window=the_window)
        if reason == "brief":
            # Advised briefly: the planned time ends it, for the reason the
            # first message gave.
            brief = (source if source.get("room_name") else airing).get("brief")
            if brief == "dry" and source.get("room_name"):
                why = text["why_dry_for"].format(room=source["room_name"])
            else:
                why = text[{"dry": "why_dry", "hot": "why_hot"}.get(str(brief), "why_humid")]
            return title, text["close_brief"].format(the_window=the_window, why=why)
        if reason == "limit" and (source if source.get("room_name") else airing).get("limited_by") == "maximum":
            # The longest airing time ended it, not the cooling of a room.
            # It was planned at exactly that time.
            minutes = airing.get("planned_minutes") or AirSettings().max_minutes
            return title, text["close_maximum"].format(the_window=the_window, minutes=round(minutes))
        if source.get("room_name") and reason in ("cooled", "limit"):
            # The shared window closes for the sake of another room: name it.
            return title, text[f"close_{reason}_from"].format(
                other=source["room_name"],
                cooled=_number(source.get("cooled"), 1, text),
                the_window=the_window,
            )
        if reason == "limit":
            return title, text["close_limit"].format(the_window=the_window)
        if reason == "humid":
            return title, text["close_humid"].format(the_window=the_window)
        if reason == "cooled":
            return title, text["close_cooled"].format(
                cooled=_number(airing.get("cooled"), 1, text), the_window=the_window
            )
        if airing.get("unfinished"):
            # Open long: the heating season ends an airing that ran past
            # its time before the air is fresh, as its card said it would.
            # Not a window that was forgotten, and the room airs again later.
            return title, text["close_unfinished"].format(the_window=the_window)
        behind = [str(item) for item in airing.get("unfinished_for") or []]
        if behind:
            # The air of this room is fresh, that of a room at the same
            # window is not. Only this message goes out for the window, so
            # it says which room is to be aired again.
            return title, text["close_unfinished_for"].format(
                rooms=_names(behind, text), the_window=the_window
            )
        return title, text["close_long"].format(
            elapsed=_number(airing.get("elapsed_minutes")), the_window=the_window
        )

    reason = room.get("reason")
    if reason == "co2":
        # A held reading is the sensor's own last one and keeps its number,
        # said as the last reading, like the card does.
        if (room.get("co2_estimated") and not room.get("co2_held")) or room.get("co2") is None:
            why = text["stale"]
        else:
            why = text["co2_held" if room.get("co2_held") else "co2"].format(
                co2=_number(room.get("co2"))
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
        # A home followed for less than a day says how many hours it knows.
        hours = room.get("day_hours")
        why = (
            text["mould_hours"].format(hours=_number(hours), surface=_number(surface))
            if hours is not None and hours < 24
            else text["mould"].format(surface=_number(surface))
        )
    elif reason == "cooling":
        # Both temperatures in the sentence of the card. A room that did not
        # say its own names the outdoor air.
        why = _temperatures(room, text) or text["cooling"].format(
            outdoor=_number(room.get("outdoor_temperature"), 1, text)
        )
    else:
        why = text["stale"]

    # Rooms aired through this window that stay quiet so it is asked once.
    also_for = [str(name) for name in room.get("also_for") or []]
    also_kind = "also_cool" if room.get("also_cooling") else "also"
    also = (
        " " + text[f"{also_kind}_many" if len(also_for) > 1 else f"{also_kind}_one"].format(rooms=_names(also_for, text))
        if also_for
        else ""
    )
    # Aired and Pause count for the other rooms of the request too.
    buttons_for = [str(name) for name in room.get("buttons_for") or []]
    also += (
        " "
        + text["buttons_also"].format(
            done=text["done"], snooze=text["snooze"], rooms=_names(buttons_for, text)
        )
        if buttons_for
        else ""
    )
    minutes = room.get("minutes")
    many_doors = len(via_names) > 1 or (room.get("route_doors") or 1) > 1
    keep_door = text["keep_doors" if many_doors else "keep_door"]
    if minutes is None:
        # Cooling has no fixed time: it lasts while it is cooler outside, and
        # no longer than until the room is cool. The message says both ends,
        # as the card does while the window is open, so it is complete
        # without the message that follows when the room is cool.
        target = room.get("cool_to")
        if target is None:
            how = text["open_cooling_via" if via else "open_cooling"].format(
                via=via, keep_door=keep_door, window=window
            )
            return title, f"{why} {how}{also}"
        # At a shared window the rooms that cool down are named: the message
        # can come from a room that asks for another reason.
        cooling = [str(item) for item in room.get("cool_rooms") or []] or [name]
        if reason != "cooling" and name in cooling and room.get("temperature") is not None:
            # This room names another reason and cools down as well: how
            # warm it is goes next to that reason, as that is what its
            # airing ends on. With the outdoor air next to it when that is
            # known, as on its card.
            warm = _temperatures(room, text) or text["warm"].format(
                temperature=_number(room.get("temperature"), 1, text)
            )
            why = f"{why} {warm}"
        until = text["cool_until_in" if via or cooling != [name] else "cool_until_room"].format(
            rooms=_names(cooling, text),
            target=_number(target, 0 if float(target).is_integer() else 1, text),
        )
        how = text["open_cooling_via_until" if via else "open_cooling_until"].format(
            via=via, keep_door=keep_door, window=window, until=until
        )
        return title, f"{why} {how}{also}"
    duration = (
        text["duration_one"]
        if round(minutes) == 1
        else text["duration_many"].format(minutes=_number(minutes))
    )
    # Kept short for the warmth of a room at a shared window, this one or another.
    cut_for = room.get("cut_for")
    if cut_for or (room.get("state") == "air_briefly" and not room.get("raised")):
        if cut_for:
            short = (
                text["why_cold"]
                if cut_for == room.get("room_name")
                else text["why_cold_for"].format(room=cut_for)
            )
        elif room.get("limited_by") == "dry_air":
            short = text["why_dry"]
        elif room.get("limited_by") == "temperature":
            short = text["why_cold"]
        elif "cooling" in (room.get("blocked") or []) and _warmer_outside(room):
            # Kept short for the heat only when it really is warmer outside.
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
    return title, f"{why} {how}{also}"
