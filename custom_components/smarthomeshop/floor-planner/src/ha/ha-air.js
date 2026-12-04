// Air advice on the plan: one short line under the name of a room.
//
// Takes the answer of smarthomeshop/air and returns, by room id, what the
// editor shows as a room note: { text, tone }. A room that is fine gets no
// line, so the plan only speaks up where there is something to do.

const airCopy = {
    nl: {
        humid: 'Droogt niet meer, raam dichtdoen', humidMany: 'Droogt niet meer, ramen dichtdoen', humidVia: 'Droogt niet meer, raam in {rooms} dichtdoen', humidViaMany: 'Droogt niet meer, ramen in {rooms} dichtdoen',
        air: 'Nu luchten, {minutes} min', airOpen: 'Nu luchten', brief: 'Kort luchten, {minutes} min',
        via: 'Luchten via {rooms}, {minutes} min', viaOpen: 'Luchten via {rooms}', noWindow: 'Frisse lucht nodig',
        more: 'Nog niet fris, raam open laten',
        airing: 'Aan het luchten, {elapsed} van {planned} min', airingOpen: 'Aan het luchten, {elapsed} min',
        enough: 'Genoeg gelucht', close: 'Raam dichtdoen', keepClosed: 'Ramen dicht houden',
        enoughVia: 'Genoeg gelucht, raam in {rooms} dichtdoen', closeVia: 'Raam in {rooms} dichtdoen',
        timeToClose: 'Tijd om dicht te doen', timeToCloseVia: 'Tijd om het raam in {rooms} dicht te doen',
        closeMany: 'Ramen dichtdoen', closeViaMany: 'Ramen in {rooms} dichtdoen',
        enoughViaMany: 'Genoeg gelucht, ramen in {rooms} dichtdoen', timeToCloseViaMany: 'Tijd om de ramen in {rooms} dicht te doen',
        timeUp: 'Tijd is om', timeUpVia: 'Tijd is om, raam in {rooms} dichtdoen', timeUpViaMany: 'Tijd is om, ramen in {rooms} dichtdoen',
        held: 'Fris, open laten voor {rooms}', wait: 'Luchten droogt nu niet', waitUnknown: 'Luchten droogt nu misschien niet',
        later: 'Luchten zodra het buiten koeler is', laterVia: 'Via {rooms} luchten zodra het buiten koeler is', heldTime: 'Tijd is om, open laten voor {rooms}', heldCool: 'Koel genoeg, open laten voor {rooms}', cool: 'Koel genoeg', coolVia: 'Koel genoeg, raam in {rooms} dichtdoen', coolViaMany: 'Koel genoeg, ramen in {rooms} dichtdoen',
        warm: 'Warmt op, over {minutes} min weer luchten', warmOpen: 'Warmt op na het luchten',
    },
    en: {
        humid: 'No longer drying, close the window', humidMany: 'No longer drying, close the windows', humidVia: 'No longer drying, close the window in {rooms}', humidViaMany: 'No longer drying, close the windows in {rooms}',
        air: 'Air now, {minutes} min', airOpen: 'Air now', brief: 'Air briefly, {minutes} min',
        via: 'Air via {rooms}, {minutes} min', viaOpen: 'Air via {rooms}', noWindow: 'Needs fresh air',
        more: 'Not fresh yet, keep it open',
        airing: 'Airing, {elapsed} of {planned} min', airingOpen: 'Airing, {elapsed} min',
        enough: 'Aired enough', close: 'Close the window', keepClosed: 'Keep windows closed',
        enoughVia: 'Aired enough, close the window in {rooms}', closeVia: 'Close the window in {rooms}',
        timeToClose: 'Time to close', timeToCloseVia: 'Time to close the window in {rooms}',
        closeMany: 'Close the windows', closeViaMany: 'Close the windows in {rooms}',
        enoughViaMany: 'Aired enough, close the windows in {rooms}', timeToCloseViaMany: 'Time to close the windows in {rooms}',
        timeUp: 'Time is up', timeUpVia: 'Time is up, close the window in {rooms}', timeUpViaMany: 'Time is up, close the windows in {rooms}',
        held: 'Fresh, keep open for {rooms}', wait: 'Airing will not dry it now', waitUnknown: 'Airing may not dry it now',
        later: 'Air when cooler outside', laterVia: 'Air via {rooms} when cooler outside', heldTime: 'Time is up here, keep open for {rooms}', heldCool: 'Cool enough, keep open for {rooms}', cool: 'Cool enough', coolVia: 'Cool enough, close the window in {rooms}', coolViaMany: 'Cool enough, close the windows in {rooms}',
        warm: 'Warming up, air again in {minutes} min', warmOpen: 'Warming up after airing',
    },
    de: {
        humid: 'Trocknet nicht mehr, Fenster schließen', humidMany: 'Trocknet nicht mehr, Fenster schließen', humidVia: 'Trocknet nicht mehr, Fenster in {rooms} schließen', humidViaMany: 'Trocknet nicht mehr, Fenster in {rooms} schließen',
        air: 'Jetzt lüften, {minutes} Min.', airOpen: 'Jetzt lüften', brief: 'Kurz lüften, {minutes} Min.',
        via: 'Über {rooms} lüften, {minutes} Min.', viaOpen: 'Über {rooms} lüften', noWindow: 'Braucht frische Luft',
        more: 'Noch nicht frisch, offen lassen',
        airing: 'Wird gelüftet, {elapsed} von {planned} Min.', airingOpen: 'Wird gelüftet, {elapsed} Min.',
        enough: 'Genug gelüftet', close: 'Fenster schließen', keepClosed: 'Fenster geschlossen halten',
        enoughVia: 'Genug gelüftet, Fenster in {rooms} schließen', closeVia: 'Fenster in {rooms} schließen',
        timeToClose: 'Zeit zum Schließen', timeToCloseVia: 'Zeit, das Fenster in {rooms} zu schließen',
        closeMany: 'Fenster schließen', closeViaMany: 'Fenster in {rooms} schließen',
        enoughViaMany: 'Genug gelüftet, Fenster in {rooms} schließen', timeToCloseViaMany: 'Zeit, die Fenster in {rooms} zu schließen',
        timeUp: 'Zeit ist um', timeUpVia: 'Zeit ist um, Fenster in {rooms} schließen', timeUpViaMany: 'Zeit ist um, Fenster in {rooms} schließen',
        held: 'Frisch, für {rooms} offen lassen', wait: 'Lüften trocknet gerade nicht', waitUnknown: 'Lüften trocknet gerade vielleicht nicht',
        later: 'Lüften, wenn es draußen kühler ist', laterVia: 'Über {rooms} lüften, wenn es draußen kühler ist', heldTime: 'Zeit ist um, für {rooms} offen lassen', heldCool: 'Kühl genug, für {rooms} offen lassen', cool: 'Kühl genug', coolVia: 'Kühl genug, Fenster in {rooms} schließen', coolViaMany: 'Kühl genug, Fenster in {rooms} schließen',
        warm: 'Wärmt auf, in {minutes} Min. wieder lüften', warmOpen: 'Wärmt nach dem Lüften auf',
    },
    fr: {
        humid: "N'assèche plus, fermez la fenêtre", humidMany: "N'assèche plus, fermez les fenêtres", humidVia: "N'assèche plus, fermez la fenêtre dans {rooms}", humidViaMany: "N'assèche plus, fermez les fenêtres dans {rooms}",
        air: 'Aérez maintenant, {minutes} min', airOpen: 'Aérez maintenant', brief: 'Aérez brièvement, {minutes} min',
        via: 'Aérez par {rooms}, {minutes} min', viaOpen: 'Aérez par {rooms}', noWindow: "Besoin d'air frais",
        more: 'Pas encore frais, laissez ouvert',
        airing: 'Aération, {elapsed} sur {planned} min', airingOpen: 'Aération, {elapsed} min',
        enough: 'Assez aéré', close: 'Fermez la fenêtre', keepClosed: 'Gardez les fenêtres fermées',
        enoughVia: 'Assez aéré, fermez la fenêtre dans {rooms}', closeVia: 'Fermez la fenêtre dans {rooms}',
        timeToClose: 'Il est temps de fermer', timeToCloseVia: 'Il est temps de fermer la fenêtre dans {rooms}',
        closeMany: 'Fermez les fenêtres', closeViaMany: 'Fermez les fenêtres dans {rooms}',
        enoughViaMany: 'Assez aéré, fermez les fenêtres dans {rooms}', timeToCloseViaMany: 'Il est temps de fermer les fenêtres dans {rooms}',
        timeUp: 'Temps écoulé', timeUpVia: 'Temps écoulé, fermez la fenêtre dans {rooms}', timeUpViaMany: 'Temps écoulé, fermez les fenêtres dans {rooms}',
        held: 'Frais, laissez ouvert pour {rooms}', wait: "Aérer ne sèche pas maintenant", waitUnknown: "Aérer ne sèche peut-être pas maintenant",
        later: 'Aérez quand il fera plus frais', laterVia: 'Aérez par {rooms} quand il fera plus frais', heldTime: 'Temps écoulé, laissez ouvert pour {rooms}', heldCool: 'Assez frais, laissez ouvert pour {rooms}', cool: 'Assez frais', coolVia: 'Assez frais, fermez la fenêtre dans {rooms}', coolViaMany: 'Assez frais, fermez les fenêtres dans {rooms}',
        warm: 'Se réchauffe, aérez de nouveau dans {minutes} min', warmOpen: "Se réchauffe après l'aération",
    },
    es: {
        humid: 'Ya no seca, cierra la ventana', humidMany: 'Ya no seca, cierra las ventanas', humidVia: 'Ya no seca, cierra la ventana en {rooms}', humidViaMany: 'Ya no seca, cierra las ventanas en {rooms}',
        air: 'Ventila ahora, {minutes} min', airOpen: 'Ventila ahora', brief: 'Ventila brevemente, {minutes} min',
        via: 'Ventila por {rooms}, {minutes} min', viaOpen: 'Ventila por {rooms}', noWindow: 'Necesita aire fresco',
        more: 'Aún no está fresco, déjala abierta',
        airing: 'Ventilando, {elapsed} de {planned} min', airingOpen: 'Ventilando, {elapsed} min',
        enough: 'Ventilación suficiente', close: 'Cierra la ventana', keepClosed: 'Mantén las ventanas cerradas',
        enoughVia: 'Ventilación suficiente, cierra la ventana en {rooms}', closeVia: 'Cierra la ventana en {rooms}',
        timeToClose: 'Hora de cerrar', timeToCloseVia: 'Hora de cerrar la ventana en {rooms}',
        closeMany: 'Cierra las ventanas', closeViaMany: 'Cierra las ventanas en {rooms}',
        enoughViaMany: 'Ventilación suficiente, cierra las ventanas en {rooms}', timeToCloseViaMany: 'Hora de cerrar las ventanas en {rooms}',
        timeUp: 'Tiempo cumplido', timeUpVia: 'Tiempo cumplido, cierra la ventana en {rooms}', timeUpViaMany: 'Tiempo cumplido, cierra las ventanas en {rooms}',
        held: 'Fresco, déjala abierta para {rooms}', wait: 'Ventilar no seca ahora', waitUnknown: 'Puede que ventilar no seque ahora',
        later: 'Ventila cuando haga más fresco', laterVia: 'Ventila por {rooms} cuando haga más fresco', heldTime: 'Tiempo cumplido, déjala abierta para {rooms}', heldCool: 'Ya hace fresco, déjala abierta para {rooms}', cool: 'Ya hace fresco', coolVia: 'Ya hace fresco, cierra la ventana en {rooms}', coolViaMany: 'Ya hace fresco, cierra las ventanas en {rooms}',
        warm: 'Calentándose, ventila de nuevo en {minutes} min', warmOpen: 'Calentándose tras ventilar',
    },
};

export const airText = language => airCopy[String(language ?? '').split('-')[0].toLowerCase()] ?? airCopy.en;

const fill = (text, values) => text.replace(/\{(\w+)\}/g, (match, key) => values[key] ?? match);

// One colour per state, the same as on the dashboard cards.
function roomNote(advice, plan, text, now) {
    if (!advice) return null;
    const airing = advice.airing;
    // A room without a window says where to open and close one.
    const rooms = !plan?.has_window && plan?.via_names?.length ? plan.via_names.join(', ') : '';
    // Every window that counts in the advised time is closed again.
    const many = (plan?.route_windows ?? 1) > 1 ? 'Many' : '';
    // A note and its short form: the words before the first comma say what to
    // do, for a room too small on screen to show the whole line.
    const note = (template, tone, values = {}) => {
        const cut = template.indexOf(', ');
        return cut > 0 ? { text: fill(template, values), tone, short: fill(template.slice(0, cut), values) } : { text: fill(template, values), tone };
    };
    const closeNote = (own, through, tone) => rooms ? note(text[through + many], tone, { rooms }) : note(own, tone);
    switch (advice.state) {
        case 'air':
        case 'air_briefly': {
            // To cool down, but the outdoor temperature is unknown: no "now",
            // and no request either, only a hint for once it is cooler outside.
            // A hint sends no reminders, so a pause does not hide it.
            const later = advice.state === 'air' && advice.reason === 'cooling' && advice.minutes == null && advice.outdoor_temperature == null;
            if (later && !plan?.route_missing) return rooms ? note(text.laterVia, 'info', { rooms }) : note(text.later, 'info');
            // Paused advice stays off the plan as well.
            if (Date.parse(advice.snoozed_until ?? '') > now) return null;
            if (!advice.recommended) return null;
            const tone = advice.state === 'air' ? 'urgent' : 'warn';
            if (plan?.route_missing) return note(text.noWindow, tone);
            if (rooms) return note(advice.minutes == null ? text.viaOpen : text.via, tone, { rooms, minutes: advice.minutes });
            if (advice.minutes == null) return note(text.airOpen, tone);
            return note(advice.state === 'air' ? text.air : text.brief, tone, { minutes: advice.minutes });
        }
        case 'airing': {
            const elapsed = Math.round(airing?.elapsed_minutes ?? 0);
            // Fresh here, but another room aired through the same window is not.
            // Only what is known about this room: by the clock, cool, or fresh.
            if (airing?.waiting_for?.length) {
                const held = airing.unmeasured || airing.timed ? text.heldTime : advice.airing_reason === 'cooling' ? text.heldCool : text.held;
                return note(held, 'active', { rooms: airing.waiting_for.join(', ') });
            }
            if (airing?.extended) return note(text.more, 'active');
            return airing?.planned_minutes
                ? note(text.airing, 'active', { elapsed, planned: airing.planned_minutes })
                : note(text.airingOpen, 'active', { elapsed });
        }
        case 'aired_enough':
            // The clock ended it, so nothing says the air is fresh: a sensor
            // went quiet, or the outdoor humidity is unknown.
            if (airing?.unmeasured || airing?.timed) return closeNote(text.timeUp, 'timeUpVia', 'info');
            // Aired to cool down: the room is cool, which says more than fresh.
            if (advice.airing_reason === 'cooling') return closeNote(text.cool, 'coolVia', 'good');
            return closeNote(text.enough, 'enoughVia', 'good');
        case 'close_window':
            // Closing at a planned limit is routine; a room that cooled down is not.
            if (advice.close_reason === 'limit') return closeNote(text.timeToClose, 'timeToCloseVia', 'warn');
            // The outdoor air stopped drying the room: routine as well.
            if (advice.close_reason === 'humid') return closeNote(many ? text.humidMany : text.humid, 'humidVia', 'warn');
            return closeNote(many ? text.closeMany : text.close, 'closeVia', 'urgent');
        case 'keep_closed':
            return note(text.keepClosed, 'info');
        case 'wait':
            // Without the outdoor humidity it is a maybe, not a no.
            return note(advice.outdoor_humidity_assumed ? text.waitUnknown : text.wait, 'info');
        case 'warming_up':
            return advice.warm_up_minutes ? note(text.warm, 'info', { minutes: advice.warm_up_minutes }) : note(text.warmOpen, 'info');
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
    const notes = {};
    for (const room of overview.rooms ?? []) {
        if (room.settings?.enabled === false) continue;
        const note = roomNote(room.advice, room.plan, text, now);
        if (note) notes[room.room_id] = note;
    }
    return notes;
}
