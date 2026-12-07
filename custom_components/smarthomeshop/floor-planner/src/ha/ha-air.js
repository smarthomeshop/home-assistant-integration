// Air advice on the plan: one short line under the name of a room.
//
// Takes the answer of smarthomeshop/air and returns, by room id, what the
// editor shows as a room note: { text, tone }. A room that is fine gets no
// line, so the plan only speaks up where there is something to do.

const airCopy = {
    nl: {
        humid: 'Droogt niet meer, raam dichtdoen', humidMany: 'Droogt niet meer, ramen dichtdoen', humidVia: 'Droogt niet meer, raam in {rooms} dichtdoen', humidViaMany: 'Droogt niet meer, ramen in {rooms} dichtdoen',
        air: 'Nu luchten, {minutes} min', airOpen: 'Nu luchten', brief: 'Kort luchten, {minutes} min',
        via: 'Luchten via {rooms}, {minutes} min', viaOpen: 'Luchten via {rooms}', noWindow: 'Frisse lucht nodig, deur open laten',
        more: 'Nog niet fris, raam open laten', wider: 'Te weinig frisse lucht, raam verder openzetten', widerShort: 'Raam verder openzetten', heldWider: 'Raam verder openzetten voor {rooms}',
        airing: 'Aan het luchten, {elapsed} van {planned} min', airingOpen: 'Aan het luchten, {elapsed} min',
        enough: 'Genoeg gelucht', close: 'Raam dichtdoen', keepClosed: 'Ramen dicht houden',
        enoughVia: 'Genoeg gelucht, raam in {rooms} dichtdoen', closeVia: 'Raam in {rooms} dichtdoen',
        timeToClose: 'Tijd om dicht te doen', timeToCloseVia: 'Tijd om het raam in {rooms} dicht te doen',
        closeMany: 'Ramen dichtdoen', closeViaMany: 'Ramen in {rooms} dichtdoen',
        enoughViaMany: 'Genoeg gelucht, ramen in {rooms} dichtdoen', timeToCloseViaMany: 'Tijd om de ramen in {rooms} dicht te doen',
        timeUp: 'Luchttijd is om', timeUpVia: 'Luchttijd is om, raam in {rooms} dichtdoen', timeUpViaMany: 'Luchttijd is om, ramen in {rooms} dichtdoen',
        held: 'Fris, open laten voor {rooms}', wait: 'Luchten droogt nu niet', waitUnknown: 'Luchten droogt nu misschien niet',
        later: 'Luchten zodra het buiten koeler is', laterVia: 'Via {rooms} luchten zodra het buiten koeler is', heldTime: 'Luchttijd is om, open laten voor {rooms}', heldCool: 'Koel genoeg, open laten voor {rooms}', cool: 'Koel genoeg', coolVia: 'Koel genoeg, raam in {rooms} dichtdoen', coolViaMany: 'Koel genoeg, ramen in {rooms} dichtdoen',
        warm: 'Warmt op, over {minutes} min weer luchten', warmOpen: 'Warmt op na het luchten',
        heldHumid: 'Droogt niet verder, open laten voor {rooms}', heldWarm: 'Koelt niet verder af, open laten voor {rooms}', heldHeat: 'Buiten warmer, open laten voor {rooms}',
        briefOpen: 'Kort luchten', keepIt: 'Raam open laten', airingNow: 'Aan het luchten', keepFor: 'Open laten voor {rooms}',
        enoughOwn: 'Genoeg gelucht, raam dichtdoen', enoughOwnMany: 'Genoeg gelucht, ramen dichtdoen', coolOwn: 'Koel genoeg, raam dichtdoen', coolOwnMany: 'Koel genoeg, ramen dichtdoen',
        timeUpOwn: 'Luchttijd is om, raam dichtdoen', timeUpOwnMany: 'Luchttijd is om, ramen dichtdoen', airLater: 'Later luchten', keepShut: 'Dicht laten', warmVia: 'Wacht tot {rooms} weer warm is', warmViaMany: 'Wacht tot {rooms} weer warm zijn',
        checkOwn: 'Temperatuur onbekend, controleer het raam', checkOwnMany: 'Temperatuur onbekend, controleer de ramen', checkVia: 'Temperatuur onbekend, controleer het raam in {rooms}', checkViaMany: 'Temperatuur onbekend, controleer de ramen in {rooms}', heldCheck: 'Temperatuur hier onbekend, open laten voor {rooms}', check: 'Controleer het raam', closeCool: 'Dicht als het koel is', checkMany: 'Controleer de ramen', checkIn: 'Controleer het raam in {rooms}', checkInMany: 'Controleer de ramen in {rooms}',
        doorOpen: 'Deur open laten', airIn: 'Over {minutes} min luchten',
        openFor: 'Raam openzetten voor {rooms}, {minutes} min', openForOpen: 'Raam openzetten voor {rooms}', openWindow: 'Raam openzetten',
        openForMany: 'Ramen openzetten voor {rooms}, {minutes} min', openForOpenMany: 'Ramen openzetten voor {rooms}', openWindows: 'Ramen openzetten',
    },
    en: {
        humid: 'No longer drying, close the window', humidMany: 'No longer drying, close the windows', humidVia: 'No longer drying, close the window in {rooms}', humidViaMany: 'No longer drying, close the windows in {rooms}',
        air: 'Air now, {minutes} min', airOpen: 'Air now', brief: 'Air briefly, {minutes} min',
        via: 'Air via {rooms}, {minutes} min', viaOpen: 'Air via {rooms}', noWindow: 'Needs fresh air, leave the door open',
        more: 'Not fresh yet, keep it open', wider: 'Too little fresh air, open it wider', widerShort: 'Open it wider', heldWider: 'Open it wider for {rooms}',
        airing: 'Airing, {elapsed} of {planned} min', airingOpen: 'Airing, {elapsed} min',
        enough: 'Aired enough', close: 'Close the window', keepClosed: 'Keep windows closed',
        enoughVia: 'Aired enough, close the window in {rooms}', closeVia: 'Close the window in {rooms}',
        timeToClose: 'Time to close', timeToCloseVia: 'Time to close the window in {rooms}',
        closeMany: 'Close the windows', closeViaMany: 'Close the windows in {rooms}',
        enoughViaMany: 'Aired enough, close the windows in {rooms}', timeToCloseViaMany: 'Time to close the windows in {rooms}',
        timeUp: 'Airing time is over', timeUpVia: 'Airing time is over, close the window in {rooms}', timeUpViaMany: 'Airing time is over, close the windows in {rooms}',
        held: 'Fresh, keep open for {rooms}', wait: 'Airing will not dry it now', waitUnknown: 'Airing may not dry it now',
        later: 'Air when cooler outside', laterVia: 'Air via {rooms} when cooler outside', heldTime: 'Airing time is over here, keep open for {rooms}', heldCool: 'Cool enough, keep open for {rooms}', cool: 'Cool enough', coolVia: 'Cool enough, close the window in {rooms}', coolViaMany: 'Cool enough, close the windows in {rooms}',
        warm: 'Warming up, air again in {minutes} min', warmOpen: 'Warming up after airing',
        heldHumid: 'No longer drying, keep open for {rooms}', heldWarm: 'No longer cooling, keep open for {rooms}', heldHeat: 'Warmer outside, keep open for {rooms}',
        briefOpen: 'Air briefly', keepIt: 'Keep it open', airingNow: 'Airing', keepFor: 'Keep open for {rooms}',
        enoughOwn: 'Aired enough, close the window', enoughOwnMany: 'Aired enough, close the windows', coolOwn: 'Cool enough, close the window', coolOwnMany: 'Cool enough, close the windows',
        timeUpOwn: 'Airing time is over, close the window', timeUpOwnMany: 'Airing time is over, close the windows', airLater: 'Air later', keepShut: 'Keep closed', warmVia: 'Wait for {rooms} to warm up', warmViaMany: 'Wait for {rooms} to warm up',
        checkOwn: 'Temperature unknown, check the window', checkOwnMany: 'Temperature unknown, check the windows', checkVia: 'Temperature unknown, check the window in {rooms}', checkViaMany: 'Temperature unknown, check the windows in {rooms}', heldCheck: 'Temperature unknown here, keep open for {rooms}', check: 'Check the window', closeCool: 'Close when cool', checkMany: 'Check the windows', checkIn: 'Check the window in {rooms}', checkInMany: 'Check the windows in {rooms}',
        doorOpen: 'Leave the door open', airIn: 'Air in {minutes} min',
        openFor: 'Open the window for {rooms}, {minutes} min', openForOpen: 'Open the window for {rooms}', openWindow: 'Open the window',
        openForMany: 'Open the windows for {rooms}, {minutes} min', openForOpenMany: 'Open the windows for {rooms}', openWindows: 'Open the windows',
    },
    de: {
        humid: 'Trocknet nicht mehr, Fenster schließen', humidMany: 'Trocknet nicht mehr, Fenster schließen', humidVia: 'Trocknet nicht mehr, Fenster in {rooms} schließen', humidViaMany: 'Trocknet nicht mehr, Fenster in {rooms} schließen',
        air: 'Jetzt lüften, {minutes} Min.', airOpen: 'Jetzt lüften', brief: 'Kurz lüften, {minutes} Min.',
        via: 'Über {rooms} lüften, {minutes} Min.', viaOpen: 'Über {rooms} lüften', noWindow: 'Braucht frische Luft, Tür offen lassen',
        more: 'Noch nicht frisch, offen lassen', wider: 'Zu wenig frische Luft, weiter öffnen', widerShort: 'Weiter öffnen', heldWider: 'Für {rooms} weiter öffnen',
        airing: 'Wird gelüftet, {elapsed} von {planned} Min.', airingOpen: 'Wird gelüftet, {elapsed} Min.',
        enough: 'Genug gelüftet', close: 'Fenster schließen', keepClosed: 'Fenster geschlossen halten',
        enoughVia: 'Genug gelüftet, Fenster in {rooms} schließen', closeVia: 'Fenster in {rooms} schließen',
        timeToClose: 'Zeit zum Schließen', timeToCloseVia: 'Zeit, das Fenster in {rooms} zu schließen',
        closeMany: 'Fenster schließen', closeViaMany: 'Fenster in {rooms} schließen',
        enoughViaMany: 'Genug gelüftet, Fenster in {rooms} schließen', timeToCloseViaMany: 'Zeit, die Fenster in {rooms} zu schließen',
        timeUp: 'Lüftungszeit ist um', timeUpVia: 'Lüftungszeit ist um, Fenster in {rooms} schließen', timeUpViaMany: 'Lüftungszeit ist um, Fenster in {rooms} schließen',
        held: 'Frisch, für {rooms} offen lassen', wait: 'Lüften trocknet gerade nicht', waitUnknown: 'Lüften trocknet gerade vielleicht nicht',
        later: 'Lüften, wenn es draußen kühler ist', laterVia: 'Über {rooms} lüften, wenn es draußen kühler ist', heldTime: 'Lüftungszeit ist um, für {rooms} offen lassen', heldCool: 'Kühl genug, für {rooms} offen lassen', cool: 'Kühl genug', coolVia: 'Kühl genug, Fenster in {rooms} schließen', coolViaMany: 'Kühl genug, Fenster in {rooms} schließen',
        warm: 'Wärmt auf, in {minutes} Min. wieder lüften', warmOpen: 'Wärmt nach dem Lüften auf',
        heldHumid: 'Trocknet nicht mehr, für {rooms} offen lassen', heldWarm: 'Kühlt nicht mehr ab, für {rooms} offen lassen', heldHeat: 'Draußen wärmer, für {rooms} offen lassen',
        briefOpen: 'Kurz lüften', keepIt: 'Offen lassen', airingNow: 'Wird gelüftet', keepFor: 'Für {rooms} offen lassen',
        enoughOwn: 'Genug gelüftet, Fenster schließen', enoughOwnMany: 'Genug gelüftet, Fenster schließen', coolOwn: 'Kühl genug, Fenster schließen', coolOwnMany: 'Kühl genug, Fenster schließen',
        timeUpOwn: 'Lüftungszeit ist um, Fenster schließen', timeUpOwnMany: 'Lüftungszeit ist um, Fenster schließen', airLater: 'Später lüften', keepShut: 'Geschlossen lassen', warmVia: 'Warten, bis {rooms} wieder warm ist', warmViaMany: 'Warten, bis {rooms} wieder warm sind',
        checkOwn: 'Temperatur unbekannt, Fenster prüfen', checkOwnMany: 'Temperatur unbekannt, Fenster prüfen', checkVia: 'Temperatur unbekannt, Fenster in {rooms} prüfen', checkViaMany: 'Temperatur unbekannt, Fenster in {rooms} prüfen', heldCheck: 'Temperatur hier unbekannt, für {rooms} offen lassen', check: 'Fenster prüfen', closeCool: 'Schließen, wenn kühl', checkMany: 'Fenster prüfen', checkIn: 'Fenster in {rooms} prüfen', checkInMany: 'Fenster in {rooms} prüfen',
        doorOpen: 'Tür offen lassen', airIn: 'In {minutes} Min. lüften',
        openFor: 'Fenster öffnen für {rooms}, {minutes} Min.', openForOpen: 'Fenster öffnen für {rooms}', openWindow: 'Fenster öffnen',
        openForMany: 'Fenster öffnen für {rooms}, {minutes} Min.', openForOpenMany: 'Fenster öffnen für {rooms}', openWindows: 'Fenster öffnen',
    },
    fr: {
        humid: "N'assèche plus, fermez la fenêtre", humidMany: "N'assèche plus, fermez les fenêtres", humidVia: "N'assèche plus, fermez la fenêtre dans {rooms}", humidViaMany: "N'assèche plus, fermez les fenêtres dans {rooms}",
        air: 'Aérez maintenant, {minutes} min', airOpen: 'Aérez maintenant', brief: 'Aérez brièvement, {minutes} min',
        via: 'Aérez par {rooms}, {minutes} min', viaOpen: 'Aérez par {rooms}', noWindow: "Besoin d'air frais, laissez la porte ouverte",
        more: 'Pas encore frais, laissez ouvert', wider: "Trop peu d'air frais, ouvrez davantage", widerShort: 'Ouvrez davantage', heldWider: 'Ouvrez davantage pour {rooms}',
        airing: 'Aération, {elapsed} sur {planned} min', airingOpen: 'Aération, {elapsed} min',
        enough: 'Assez aéré', close: 'Fermez la fenêtre', keepClosed: 'Gardez les fenêtres fermées',
        enoughVia: 'Assez aéré, fermez la fenêtre dans {rooms}', closeVia: 'Fermez la fenêtre dans {rooms}',
        timeToClose: 'Il est temps de fermer', timeToCloseVia: 'Il est temps de fermer la fenêtre dans {rooms}',
        closeMany: 'Fermez les fenêtres', closeViaMany: 'Fermez les fenêtres dans {rooms}',
        enoughViaMany: 'Assez aéré, fermez les fenêtres dans {rooms}', timeToCloseViaMany: 'Il est temps de fermer les fenêtres dans {rooms}',
        timeUp: "Temps d'aération écoulé", timeUpVia: "Temps d'aération écoulé, fermez la fenêtre dans {rooms}", timeUpViaMany: "Temps d'aération écoulé, fermez les fenêtres dans {rooms}",
        held: 'Frais, laissez ouvert pour {rooms}', wait: "Aérer ne sèche pas maintenant", waitUnknown: "Aérer ne sèche peut-être pas maintenant",
        later: 'Aérez quand il fera plus frais', laterVia: 'Aérez par {rooms} quand il fera plus frais', heldTime: "Temps d'aération écoulé, laissez ouvert pour {rooms}", heldCool: 'Assez frais, laissez ouvert pour {rooms}', cool: 'Assez frais', coolVia: 'Assez frais, fermez la fenêtre dans {rooms}', coolViaMany: 'Assez frais, fermez les fenêtres dans {rooms}',
        warm: 'Se réchauffe, aérez de nouveau dans {minutes} min', warmOpen: "Se réchauffe après l'aération",
        heldHumid: "N'assèche plus, laissez ouvert pour {rooms}", heldWarm: 'Ne rafraîchit plus, laissez ouvert pour {rooms}', heldHeat: 'Plus chaud dehors, laissez ouvert pour {rooms}',
        briefOpen: 'Aérez brièvement', keepIt: 'Laissez ouvert', airingNow: 'Aération', keepFor: 'Laissez ouvert pour {rooms}',
        enoughOwn: 'Assez aéré, fermez la fenêtre', enoughOwnMany: 'Assez aéré, fermez les fenêtres', coolOwn: 'Assez frais, fermez la fenêtre', coolOwnMany: 'Assez frais, fermez les fenêtres',
        timeUpOwn: "Temps d'aération écoulé, fermez la fenêtre", timeUpOwnMany: "Temps d'aération écoulé, fermez les fenêtres", airLater: 'Aérez plus tard', keepShut: "N'ouvrez pas", warmVia: 'Attendez que {rooms} se réchauffe', warmViaMany: 'Attendez que {rooms} se réchauffent',
        checkOwn: 'Température inconnue, vérifiez la fenêtre', checkOwnMany: 'Température inconnue, vérifiez les fenêtres', checkVia: 'Température inconnue, vérifiez la fenêtre dans {rooms}', checkViaMany: 'Température inconnue, vérifiez les fenêtres dans {rooms}', heldCheck: 'Température inconnue ici, laissez ouvert pour {rooms}', check: 'Vérifiez la fenêtre', closeCool: 'Fermez quand il fait frais', checkMany: 'Vérifiez les fenêtres', checkIn: 'Vérifiez la fenêtre dans {rooms}', checkInMany: 'Vérifiez les fenêtres dans {rooms}',
        doorOpen: 'Laissez la porte ouverte', airIn: 'Aérez dans {minutes} min',
        openFor: 'Ouvrez la fenêtre pour {rooms}, {minutes} min', openForOpen: 'Ouvrez la fenêtre pour {rooms}', openWindow: 'Ouvrez la fenêtre',
        openForMany: 'Ouvrez les fenêtres pour {rooms}, {minutes} min', openForOpenMany: 'Ouvrez les fenêtres pour {rooms}', openWindows: 'Ouvrez les fenêtres',
    },
    es: {
        humid: 'Ya no seca, cierra la ventana', humidMany: 'Ya no seca, cierra las ventanas', humidVia: 'Ya no seca, cierra la ventana en {rooms}', humidViaMany: 'Ya no seca, cierra las ventanas en {rooms}',
        air: 'Ventila ahora, {minutes} min', airOpen: 'Ventila ahora', brief: 'Ventila brevemente, {minutes} min',
        via: 'Ventila por {rooms}, {minutes} min', viaOpen: 'Ventila por {rooms}', noWindow: 'Necesita aire fresco, deja la puerta abierta',
        more: 'Aún no está fresco, déjala abierta', wider: 'Entra poco aire fresco, ábrela más', widerShort: 'Ábrela más', heldWider: 'Ábrela más para {rooms}',
        airing: 'Ventilando, {elapsed} de {planned} min', airingOpen: 'Ventilando, {elapsed} min',
        enough: 'Ya está ventilado', close: 'Cierra la ventana', keepClosed: 'Mantén las ventanas cerradas',
        enoughVia: 'Ya está ventilado, cierra la ventana en {rooms}', closeVia: 'Cierra la ventana en {rooms}',
        timeToClose: 'Hora de cerrar', timeToCloseVia: 'Hora de cerrar la ventana en {rooms}',
        closeMany: 'Cierra las ventanas', closeViaMany: 'Cierra las ventanas en {rooms}',
        enoughViaMany: 'Ya está ventilado, cierra las ventanas en {rooms}', timeToCloseViaMany: 'Hora de cerrar las ventanas en {rooms}',
        timeUp: 'Tiempo de ventilación cumplido', timeUpVia: 'Tiempo de ventilación cumplido, cierra la ventana en {rooms}', timeUpViaMany: 'Tiempo de ventilación cumplido, cierra las ventanas en {rooms}',
        held: 'Fresco, déjala abierta para {rooms}', wait: 'Ventilar no seca ahora', waitUnknown: 'Puede que ventilar no seque ahora',
        later: 'Ventila cuando haga más fresco', laterVia: 'Ventila por {rooms} cuando haga más fresco', heldTime: 'Tiempo de ventilación cumplido, déjala abierta para {rooms}', heldCool: 'Ya está fresco, déjala abierta para {rooms}', cool: 'Ya está fresco', coolVia: 'Ya está fresco, cierra la ventana en {rooms}', coolViaMany: 'Ya está fresco, cierra las ventanas en {rooms}',
        warm: 'Calentándose, ventila de nuevo en {minutes} min', warmOpen: 'Calentándose tras ventilar',
        heldHumid: 'Ya no seca, déjala abierta para {rooms}', heldWarm: 'Ya no refresca, déjala abierta para {rooms}', heldHeat: 'Más calor fuera, déjala abierta para {rooms}',
        briefOpen: 'Ventila brevemente', keepIt: 'Déjala abierta', airingNow: 'Ventilando', keepFor: 'Déjala abierta para {rooms}',
        enoughOwn: 'Ya está ventilado, cierra la ventana', enoughOwnMany: 'Ya está ventilado, cierra las ventanas', coolOwn: 'Ya está fresco, cierra la ventana', coolOwnMany: 'Ya está fresco, cierra las ventanas',
        timeUpOwn: 'Tiempo de ventilación cumplido, cierra la ventana', timeUpOwnMany: 'Tiempo de ventilación cumplido, cierra las ventanas', airLater: 'Ventila más tarde', keepShut: 'No abras', warmVia: 'Espera a que {rooms} se caliente', warmViaMany: 'Espera a que {rooms} se calienten',
        checkOwn: 'Temperatura desconocida, revisa la ventana', checkOwnMany: 'Temperatura desconocida, revisa las ventanas', checkVia: 'Temperatura desconocida, revisa la ventana en {rooms}', checkViaMany: 'Temperatura desconocida, revisa las ventanas en {rooms}', heldCheck: 'Temperatura desconocida aquí, déjala abierta para {rooms}', check: 'Revisa la ventana', closeCool: 'Cierra cuando esté fresco', checkMany: 'Revisa las ventanas', checkIn: 'Revisa la ventana en {rooms}', checkInMany: 'Revisa las ventanas en {rooms}',
        doorOpen: 'Deja la puerta abierta', airIn: 'Ventila en {minutes} min',
        openFor: 'Abre la ventana para {rooms}, {minutes} min', openForOpen: 'Abre la ventana para {rooms}', openWindow: 'Abre la ventana',
        openForMany: 'Abre las ventanas para {rooms}, {minutes} min', openForOpenMany: 'Abre las ventanas para {rooms}', openWindows: 'Abre las ventanas',
    },
};

// The language the notes are shown in: one of the five, else English.
const airLanguage = language => {
    const base = String(language ?? '').split('-')[0].toLowerCase();
    return airCopy[base] ? base : 'en';
};

export const airText = language => airCopy[airLanguage(language)];

const fill = (text, values) => text.replace(/\{(\w+)\}/g, (match, key) => values[key] ?? match);

// Room names as the language joins them: "Kitchen and Hall", "Keuken en Hal".
export const airList = (names, language) => {
    if (names.length < 2 || typeof Intl.ListFormat !== 'function') return names.join(', ');
    try {
        // British English, as the rest of the wording: "A, B and C".
        const locale = String(language || 'en');
        return new Intl.ListFormat(/^en(-|$)/i.test(locale) ? 'en-GB' : locale, { type: 'conjunction' }).format(names);
    } catch {
        return names.join(', ');
    }
};

// The time a room is aired for: the one plan of a window it shares with
// other rooms, else its own. None to cool down, while it is cooler outside.
const plannedMinutes = advice => {
    const shared = advice.shared;
    return shared && (shared.minutes != null || shared.cooling) ? shared.minutes : advice.minutes;
};

// The short form of a line, for a room too small on screen to show all of
// it: always what to do, never only what is going on.
const shortOf = {
    air: 'airOpen', brief: 'briefOpen', via: 'viaOpen', more: 'keepIt', wider: 'widerShort', airing: 'airingNow', airingOpen: 'airingNow', warm: 'airIn', warmOpen: 'airLater',
    wait: 'airLater', waitUnknown: 'airLater', later: 'airLater', laterVia: 'later', keepClosed: 'keepShut',
    noWindow: 'doorOpen',
    openFor: 'openForOpen', openForOpen: 'openWindow', openForMany: 'openForOpenMany', openForOpenMany: 'openWindows',
    enoughOwn: 'close', coolOwn: 'close', timeUpOwn: 'close', enoughOwnMany: 'closeMany', coolOwnMany: 'closeMany', timeUpOwnMany: 'closeMany',
    held: 'keepFor', heldTime: 'keepFor', heldCool: 'keepFor', heldHumid: 'keepFor', heldWarm: 'keepFor', heldHeat: 'keepFor', heldCheck: 'keepFor',
    heldWider: 'widerShort',
    humid: 'close', humidMany: 'closeMany',
    checkOwn: 'check', checkOwnMany: 'checkMany', checkVia: 'checkIn', checkViaMany: 'checkInMany',
    enoughVia: 'closeVia', timeToCloseVia: 'closeVia', timeUpVia: 'closeVia', coolVia: 'closeVia', humidVia: 'closeVia',
    enoughViaMany: 'closeViaMany', timeToCloseViaMany: 'closeViaMany', timeUpViaMany: 'closeViaMany', coolViaMany: 'closeViaMany', humidViaMany: 'closeViaMany',
};

// The action alone, for a room too small even for the short form, such as a
// toilet on a phone. The other rooms the line names are on the dashboard and
// in the list a screen reader gets. A room aired through another one has no
// window of its own, so it is told it is time to close, not to close a window.
const tinyOf = {
    openFor: 'openWindow', openForMany: 'openWindows',
    via: 'airOpen', viaOpen: 'airOpen', laterVia: 'airLater',
    held: 'keepIt', heldTime: 'keepIt', heldCool: 'keepIt', heldHumid: 'keepIt', heldWarm: 'keepIt', heldHeat: 'keepIt', heldCheck: 'keepIt', keepFor: 'keepIt',
    checkVia: 'closeCool', checkViaMany: 'closeCool',
    closeVia: 'timeToClose', enoughVia: 'timeToClose', timeToCloseVia: 'timeToClose', timeUpVia: 'timeToClose', coolVia: 'timeToClose', humidVia: 'timeToClose',
    closeViaMany: 'timeToClose', enoughViaMany: 'timeToClose', timeToCloseViaMany: 'timeToClose', timeUpViaMany: 'timeToClose', coolViaMany: 'timeToClose', humidViaMany: 'timeToClose',
};

// One colour per state, the same as on the dashboard cards.
function roomNote(advice, plan, text, now, list) {
    if (!advice) return null;
    const airing = advice.airing;
    // A room without a window says where to open and close one.
    const rooms = !plan?.has_window && plan?.via_names?.length ? list(plan.via_names) : '';
    // Every window that counts in the advised time is closed again.
    const many = (plan?.route_windows ?? 1) > 1 ? 'Many' : '';
    // A note by the name of its line, with its short form and the action
    // alone, each only when it is shorter than the one before.
    const note = (key, tone, values = {}, shortKey = shortOf[key]) => {
        const form = name => name ? fill(text[name], values) : '';
        const result = { text: fill(text[key], values), tone };
        const short = form(shortKey);
        if (short && short.length < result.text.length) result.short = short;
        const tiny = form(tinyOf[key]);
        if (tiny && tiny.length < (result.short ?? result.text).length) result.tiny = tiny;
        return result;
    };
    const closeNote = (own, through, tone) => rooms ? note(through + many, tone, { rooms }) : note(own, tone);
    // Not asking itself, but a request needs its window for the rooms aired
    // through it: open it there, for them, as its card says. Only rooms that
    // are not paused ask in a request, so it is on, whatever the pause of
    // this room itself, also when it would ask itself but was paused alone.
    const shared = advice.shared;
    const pausedAlone = ['air', 'air_briefly'].includes(advice.state) && Boolean(advice.snoozed_until) && !advice.recommended;
    if (plan?.has_window && !airing && (['ok', 'unknown', 'keep_closed', 'wait'].includes(advice.state) || pausedAlone)
        && shared?.rooms?.length && shared.asked?.length) {
        const names = list(shared.rooms);
        return shared.minutes == null
            ? note(`openForOpen${many}`, 'urgent', { rooms: names })
            : note(`openFor${many}`, 'urgent', { rooms: names, minutes: shared.minutes });
    }
    // Fine itself, paused together with the request it holds: off the plan,
    // as the other rooms of that request, and as its card says Paused.
    if (['keep_closed', 'wait'].includes(advice.state) && advice.paused_request && Date.parse(advice.snoozed_until ?? '') > now) return null;
    switch (advice.state) {
        case 'air':
        case 'air_briefly': {
            // To cool down, but the outdoor temperature is unknown: no "now",
            // and no request either, only a hint for once it is cooler outside.
            // A hint sends no reminders, so a pause does not hide it.
            const later = advice.state === 'air' && advice.reason === 'cooling' && advice.minutes == null && advice.outdoor_temperature == null;
            if (later && !plan?.route_missing) return rooms ? note('laterVia', 'info', { rooms }) : note('later', 'info');
            // Paused advice stays off the plan as well.
            if (Date.parse(advice.snoozed_until ?? '') > now) return null;
            if (!advice.recommended) return null;
            // Rooms that share a window say the time of its one request.
            const minutes = plannedMinutes(advice);
            // Kept open longer for a room behind its window, or for as long as a
            // room cools down: not brief any more. Kept shorter still is brief.
            const raised = advice.minutes != null && (minutes == null || minutes > advice.minutes);
            const brief = advice.state === 'air_briefly' && !raised;
            const tone = brief ? 'warn' : 'urgent';
            if (plan?.route_missing) return note('noWindow', tone);
            if (rooms) return note(minutes == null ? 'viaOpen' : 'via', tone, { rooms, minutes });
            if (minutes == null) return note('airOpen', tone);
            return note(brief ? 'brief' : 'air', tone, { minutes });
        }
        case 'airing': {
            const elapsed = Math.round(airing?.elapsed_minutes ?? 0);
            // Done here, but another room aired through the same window is not.
            // Only what is known about this room: warmer outside than in
            // here, by the clock, as dry or as cool as it gets, cool, or fresh.
            if (airing?.waiting_for?.length) {
                // Too little fresh air reaches a room behind this window
                // while somebody is in there. This is the room that can
                // open it wider, so the plan asks for that here, as its
                // card does. Not where it is warmer outside than in this
                // room: what it says then is why the window is open at all.
                const stuck = airing.waiting_unreachable ?? [];
                if (stuck.length && (airing.cool_unknown || !airing.warmer_outside)) return note('heldWider', 'active', { rooms: list(stuck) });
                // The outdoor temperature went, not the room's own: nothing
                // to say about this room, only that the window stays open.
                const check = airing.outdoor_unknown ? 'keepFor' : 'heldCheck';
                const held = airing.cool_unknown ? check : airing.warmer_outside ? 'heldHeat' : airing.unmeasured || airing.timed ? 'heldTime' : airing.humid ? 'heldHumid' : airing.not_cooler ? 'heldWarm' : airing.cooling ? 'heldCool' : 'held';
                return note(held, 'active', { rooms: list(airing.waiting_for) });
            }
            // Past its time, and with who is in the room too little fresh
            // air comes in through the window: what helps, as the card
            // says, not only to wait. Also while the minutes count down to
            // where the heating season closes the window.
            if (airing?.extended && (airing.unreachable || airing.open_wider)) return note('wider', 'active');
            if (airing?.extended) return note('more', 'active');
            return airing?.planned_minutes
                ? note('airing', 'active', { elapsed, planned: airing.planned_minutes })
                : note('airingOpen', 'active', { elapsed });
        }
        case 'aired_enough':
            // The clock ended it, so nothing says the air is fresh: a sensor
            // went quiet, or the outdoor humidity is unknown.
            // With a window of its own, the note says to close it as well.
            // Cooling without a temperature: nothing says it is cool, check it.
            // When it is the outdoor temperature that went, the room's own
            // is known: the note only says to check, as the card's badge.
            if (airing?.cool_unknown && airing.outdoor_unknown) return closeNote(many ? 'checkMany' : 'check', 'checkIn', 'warn');
            if (airing?.cool_unknown) return closeNote(many ? 'checkOwnMany' : 'checkOwn', 'checkVia', 'warn');
            if (airing?.unmeasured || airing?.timed) return closeNote(many ? 'timeUpOwnMany' : 'timeUpOwn', 'timeUpVia', 'info');
            // Aired to cool down: the room is cool, which says more than fresh.
            if (airing?.cooling) return closeNote(many ? 'coolOwnMany' : 'coolOwn', 'coolVia', 'good');
            return closeNote(many ? 'enoughOwnMany' : 'enoughOwn', 'enoughVia', 'good');
        case 'close_window':
            // Closing at a planned limit or time is routine; a room that cooled down is not.
            if (advice.close_reason === 'limit' || advice.close_reason === 'brief') return closeNote('timeToClose', 'timeToCloseVia', 'warn');
            // The heating season ends an airing that ran past its time
            // before the air is fresh, here or in a room at the same
            // window: the card counted down to it, so no window left open.
            if (advice.close_reason === 'long' && (airing?.unfinished || airing?.unfinished_for?.length)) return closeNote('timeToClose', 'timeToCloseVia', 'warn');
            // The room is as dry as the outdoor air makes it: routine as well.
            if (advice.close_reason === 'humid') return closeNote(many ? 'humidMany' : 'humid', 'humidVia', 'warn');
            return closeNote(many ? 'closeMany' : 'close', 'closeVia', 'urgent');
        case 'keep_closed':
            return note('keepClosed', 'info');
        case 'wait':
            // Without the outdoor humidity it is a maybe, not a no.
            return note(advice.outdoor_humidity_assumed ? 'waitUnknown' : 'wait', 'info');
        case 'warming_up':
            // Aired through rooms that warm up first: it waits for them.
            // The short form says when, as the room's own warm-up does.
            if (advice.warm_up_via && advice.warm_up_rooms?.length) {
                const minutes = advice.warm_up_minutes;
                return note(advice.warm_up_rooms.length > 1 ? 'warmViaMany' : 'warmVia', 'info', { rooms: list(advice.warm_up_rooms), minutes }, minutes ? 'airIn' : 'airLater');
            }
            return advice.warm_up_minutes ? note('warm', 'info', { minutes: advice.warm_up_minutes }) : note('warmOpen', 'info');
        default:
            return null;
    }
}

// The notes are drawn into the picture: the same lines as text, so a screen
// reader can read them too. One line per room on the map that has a note.
export function airNotesSpoken(rooms, notes) {
    if (!notes) return [];
    return (rooms ?? []).flatMap(room => {
        const text = notes[room.haRoom ?? room.id]?.text;
        return text ? [room.name ? `${room.name}: ${text}` : text] : [];
    });
}

export function airRoomNotes(overview, language, now = Date.now()) {
    // Old advice is worse than none: an update that failed shows nothing.
    if (!overview?.settings?.enabled || overview.available === false) return {};
    const text = airText(language);
    // Joined in the language of the sentence around the names.
    const list = names => airList(names, airLanguage(language));
    const notes = {};
    for (const room of overview.rooms ?? []) {
        if (room.settings?.enabled === false) continue;
        const note = roomNote(room.advice, room.plan, text, now, list);
        if (note) notes[room.room_id] = note;
    }
    return notes;
}
