// Air advice on the plan: one short line under the name of a room.
//
// Takes the answer of smarthomeshop/air and returns, by room id, what the
// editor shows as a room note: { text, tone }. A room that is fine gets no
// line, so the plan only speaks up where there is something to do.

const airCopy = {
    nl: {
        air: 'Nu luchten, {minutes} min', airOpen: 'Nu luchten', brief: 'Kort luchten, {minutes} min',
        airing: 'Aan het luchten, {elapsed} van {planned} min', airingOpen: 'Aan het luchten, {elapsed} min',
        enough: 'Genoeg gelucht', close: 'Raam dicht', keepClosed: 'Ramen dicht houden',
    },
    en: {
        air: 'Air now, {minutes} min', airOpen: 'Air now', brief: 'Air briefly, {minutes} min',
        airing: 'Airing, {elapsed} of {planned} min', airingOpen: 'Airing, {elapsed} min',
        enough: 'Aired enough', close: 'Close the window', keepClosed: 'Keep windows closed',
    },
    de: {
        air: 'Jetzt lüften, {minutes} Min.', airOpen: 'Jetzt lüften', brief: 'Kurz lüften, {minutes} Min.',
        airing: 'Wird gelüftet, {elapsed} von {planned} Min.', airingOpen: 'Wird gelüftet, {elapsed} Min.',
        enough: 'Genug gelüftet', close: 'Fenster schließen', keepClosed: 'Fenster geschlossen halten',
    },
    fr: {
        air: 'Aérez maintenant, {minutes} min', airOpen: 'Aérez maintenant', brief: 'Aérez brièvement, {minutes} min',
        airing: 'Aération, {elapsed} sur {planned} min', airingOpen: 'Aération, {elapsed} min',
        enough: 'Assez aéré', close: 'Fermez la fenêtre', keepClosed: 'Gardez les fenêtres fermées',
    },
    es: {
        air: 'Ventila ahora, {minutes} min', airOpen: 'Ventila ahora', brief: 'Ventila brevemente, {minutes} min',
        airing: 'Ventilando, {elapsed} de {planned} min', airingOpen: 'Ventilando, {elapsed} min',
        enough: 'Ventilación suficiente', close: 'Cierra la ventana', keepClosed: 'Mantén las ventanas cerradas',
    },
};

export const airText = language => airCopy[String(language ?? '').split('-')[0].toLowerCase()] ?? airCopy.en;

const fill = (text, values) => text.replace(/\{(\w+)\}/g, (match, key) => values[key] ?? match);

function roomNote(advice, text, now) {
    if (!advice) return null;
    const airing = advice.airing;
    switch (advice.state) {
        case 'air':
        case 'air_briefly': {
            // Paused advice stays off the plan as well.
            if (!advice.recommended || Date.parse(advice.snoozed_until ?? '') > now) return null;
            const tone = advice.need >= 85 ? 'urgent' : 'warn';
            if (advice.minutes == null) return { text: text.airOpen, tone };
            return { text: fill(advice.state === 'air' ? text.air : text.brief, { minutes: advice.minutes }), tone };
        }
        case 'airing': {
            const elapsed = Math.round(airing?.elapsed_minutes ?? 0);
            return { text: airing?.planned_minutes
                ? fill(text.airing, { elapsed, planned: airing.planned_minutes })
                : fill(text.airingOpen, { elapsed }), tone: 'active' };
        }
        case 'aired_enough':
            return { text: text.enough, tone: 'good' };
        case 'close_window':
            return { text: text.close, tone: 'urgent' };
        case 'keep_closed':
            return { text: text.keepClosed, tone: 'warn' };
        default:
            return null;
    }
}

export function airRoomNotes(overview, language, now = Date.now()) {
    if (!overview?.settings?.enabled) return {};
    const text = airText(language);
    const notes = {};
    for (const room of overview.rooms ?? []) {
        if (room.settings?.enabled === false) continue;
        const note = roomNote(room.advice, text, now);
        if (note) notes[room.room_id] = note;
    }
    return notes;
}
