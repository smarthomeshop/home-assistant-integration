// Air advice on the plan: one short line under the name of a room.
//
// Takes the answer of smarthomeshop/air and returns, by room id, what the
// editor shows as a room note: { text, tone }. A room that is fine gets no
// line, so the plan only speaks up where there is something to do.

const airCopy = {
    nl: {
        air: 'Nu luchten, {minutes} min', airOpen: 'Nu luchten', brief: 'Kort luchten, {minutes} min',
        via: 'Luchten via {rooms}, {minutes} min', viaOpen: 'Luchten via {rooms}', noWindow: 'Frisse lucht nodig',
        more: 'Nog niet fris, raam open laten',
        airing: 'Aan het luchten, {elapsed} van {planned} min', airingOpen: 'Aan het luchten, {elapsed} min',
        enough: 'Genoeg gelucht', close: 'Raam dichtdoen', keepClosed: 'Ramen dicht houden',
        enoughVia: 'Genoeg gelucht, raam in {rooms} dichtdoen', closeVia: 'Raam in {rooms} dichtdoen',
        timeToClose: 'Tijd om dicht te doen', timeToCloseVia: 'Tijd om het raam in {rooms} dicht te doen',
    },
    en: {
        air: 'Air now, {minutes} min', airOpen: 'Air now', brief: 'Air briefly, {minutes} min',
        via: 'Air via {rooms}, {minutes} min', viaOpen: 'Air via {rooms}', noWindow: 'Needs fresh air',
        more: 'Not fresh yet, keep it open',
        airing: 'Airing, {elapsed} of {planned} min', airingOpen: 'Airing, {elapsed} min',
        enough: 'Aired enough', close: 'Close the window', keepClosed: 'Keep windows closed',
        enoughVia: 'Aired enough, close the window in {rooms}', closeVia: 'Close the window in {rooms}',
        timeToClose: 'Time to close', timeToCloseVia: 'Time to close the window in {rooms}',
    },
    de: {
        air: 'Jetzt lüften, {minutes} Min.', airOpen: 'Jetzt lüften', brief: 'Kurz lüften, {minutes} Min.',
        via: 'Über {rooms} lüften, {minutes} Min.', viaOpen: 'Über {rooms} lüften', noWindow: 'Braucht frische Luft',
        more: 'Noch nicht frisch, offen lassen',
        airing: 'Wird gelüftet, {elapsed} von {planned} Min.', airingOpen: 'Wird gelüftet, {elapsed} Min.',
        enough: 'Genug gelüftet', close: 'Fenster schließen', keepClosed: 'Fenster geschlossen halten',
        enoughVia: 'Genug gelüftet, Fenster in {rooms} schließen', closeVia: 'Fenster in {rooms} schließen',
        timeToClose: 'Zeit zum Schließen', timeToCloseVia: 'Zeit, das Fenster in {rooms} zu schließen',
    },
    fr: {
        air: 'Aérez maintenant, {minutes} min', airOpen: 'Aérez maintenant', brief: 'Aérez brièvement, {minutes} min',
        via: 'Aérez par {rooms}, {minutes} min', viaOpen: 'Aérez par {rooms}', noWindow: "Besoin d'air frais",
        more: 'Pas encore frais, laissez ouvert',
        airing: 'Aération, {elapsed} sur {planned} min', airingOpen: 'Aération, {elapsed} min',
        enough: 'Assez aéré', close: 'Fermez la fenêtre', keepClosed: 'Gardez les fenêtres fermées',
        enoughVia: 'Assez aéré, fermez la fenêtre dans {rooms}', closeVia: 'Fermez la fenêtre dans {rooms}',
        timeToClose: 'Il est temps de fermer', timeToCloseVia: 'Il est temps de fermer la fenêtre dans {rooms}',
    },
    es: {
        air: 'Ventila ahora, {minutes} min', airOpen: 'Ventila ahora', brief: 'Ventila brevemente, {minutes} min',
        via: 'Ventila por {rooms}, {minutes} min', viaOpen: 'Ventila por {rooms}', noWindow: 'Necesita aire fresco',
        more: 'Aún no está fresco, déjala abierta',
        airing: 'Ventilando, {elapsed} de {planned} min', airingOpen: 'Ventilando, {elapsed} min',
        enough: 'Ventilación suficiente', close: 'Cierra la ventana', keepClosed: 'Mantén las ventanas cerradas',
        enoughVia: 'Ventilación suficiente, cierra la ventana en {rooms}', closeVia: 'Cierra la ventana en {rooms}',
        timeToClose: 'Hora de cerrar', timeToCloseVia: 'Hora de cerrar la ventana en {rooms}',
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
    switch (advice.state) {
        case 'air':
        case 'air_briefly': {
            // Paused advice stays off the plan as well.
            if (!advice.recommended || Date.parse(advice.snoozed_until ?? '') > now) return null;
            const tone = advice.state === 'air' ? 'urgent' : 'warn';
            if (plan?.route_missing) return { text: text.noWindow, tone };
            if (rooms) return { text: fill(advice.minutes == null ? text.viaOpen : text.via, { rooms, minutes: advice.minutes }), tone };
            if (advice.minutes == null) return { text: text.airOpen, tone };
            return { text: fill(advice.state === 'air' ? text.air : text.brief, { minutes: advice.minutes }), tone };
        }
        case 'airing': {
            const elapsed = Math.round(airing?.elapsed_minutes ?? 0);
            if (airing?.extended) return { text: text.more, tone: 'active' };
            return { text: airing?.planned_minutes
                ? fill(text.airing, { elapsed, planned: airing.planned_minutes })
                : fill(text.airingOpen, { elapsed }), tone: 'active' };
        }
        case 'aired_enough':
            return { text: rooms ? fill(text.enoughVia, { rooms }) : text.enough, tone: 'good' };
        case 'close_window':
            // Closing at a planned limit is routine; a room that cooled down is not.
            if (advice.close_reason === 'limit') {
                return { text: rooms ? fill(text.timeToCloseVia, { rooms }) : text.timeToClose, tone: 'warn' };
            }
            return { text: rooms ? fill(text.closeVia, { rooms }) : text.close, tone: 'urgent' };
        case 'keep_closed':
            return { text: text.keepClosed, tone: 'info' };
        default:
            return null;
    }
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
