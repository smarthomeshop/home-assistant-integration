import assert from 'node:assert/strict';
import { readFileSync } from 'node:fs';
import { stripTypeScriptTypes } from 'node:module';
import test from 'node:test';

import * as battery from '../src/utils/battery-plan.ts';
import { PANEL_TRANSLATIONS, panelText } from '../src/utils/panel-translations.ts';

const LANGUAGES = ['nl', 'de', 'fr', 'es'];
const page = readFileSync(new URL('../src/pages/energy-battery.ts', import.meta.url), 'utf8');
const sourcesPage = readFileSync(new URL('../src/pages/energy-sources.ts', import.meta.url), 'utf8');
const python = name => readFileSync(new URL(`../../${name}`, import.meta.url), 'utf8');
// The whole text, not only its first sentence.
const translated = key => LANGUAGES.every(language => PANEL_TRANSLATIONS[language][key]);

// The real card without a browser: its templates become plain text with tags.
const flat = value => Array.isArray(value) ? value.map(flat).join('')
  : value === undefined || value === null || value === false || typeof value === 'function' ? '' : String(value);
const handlers = [];
// A handler is written as its number, so a test can press the button it sees.
const html = (strings, ...values) => {
  const shown = values.map(value => typeof value === 'function' ? `"${handlers.push(value) - 1}"` : flat(value));
  return strings.map((text, index) => text + (shown[index] ?? '')).join('');
};
const names = ['EnergyBattery', 'EnergySourcesCard', 'FAULT_TITLES', 'LOG_LABELS', 'NUMBERS', 'LIVE_NOTES', 'QUIET_NOTES', 'MODES', 'CONTROLS', 'ACTIONS', 'UNIT_NOTE', 'UNIT_NO_SALE_NOTE'];
const code = file => stripTypeScriptTypes(file
  .split("\nif (!customElements.get(")[0]
  .replace(/^import .*$/gm, '')
  .replace(/@(?:state|property)\([^)]*\) /g, '')
  .replace('export class', 'class'));
// Both pages have a helper with this name.
const source = `${code(page)}\nconst EnergySourcesCard = (() => {${code(sourcesPage)}\nreturn EnergySourcesCard; })();`;
const parts = new Function('LitElement', 'html', 'css', 'nothing', 'panelText', ...Object.keys(battery),
  `${source}\nreturn { ${names.join(', ')} };`)(class {}, html, () => '', '', panelText, ...Object.values(battery));

const HOUR = 3_600_000;
const start = new Date(); start.setMinutes(0, 0, 0);
const at = hours => new Date(start.getTime() + hours * HOUR).toISOString();
// Per hour: what the battery does, with how much power, and the price.
const timeline = hours => hours.map(([action, power_w, consumer_price, kind = 'confirmed'], index) => ({
  start: at(index), end: at(index + 1), action, power_w, consumer_price, kind, target_soc: 50 + index,
}));
const CHEAP_NOW = [['charge', 3000, 0.09], ['charge', 3000, 0.08], ['hold', 0, 0.2], ['self_use', -900, 0.41], ['self_use', -900, 0.36, 'predicted']];
const ready = (hours, plan = {}) => ({
  status: 'ready', recommendation: hours[0][0], original_recommendation: hours[0][0], reason: 'A reason',
  timeline: timeline(hours), available_actions: ['self_use', 'store_solar', 'hold', 'charge'], forecast_hours: 36, expected_savings: 1.34, ...plan,
});
const card = (fields = {}, { language = 'en', states = {}, admin = true, ...hass } = {}) => Object.assign(new parts.EnergyBattery(), {
  _loaded: true, _pricesOk: true, _accountStatus: 'ok',
  _cfg: { enabled: true, execution_mode: 'automatic', control_kind: 'select', self_use_option: 'Self-use', control_entity: 'select.mode', soc_sensor: 'sensor.soc', capacity_kwh: 10, charge_power: 2500, reserve_soc: 15 },
  hass: { language, user: { is_admin: admin }, config: { time_zone: 'Europe/Amsterdam' }, ...hass,
    states: { 'select.mode': { state: 'Self-use', attributes: { options: ['Self-use', 'Force charge', 'Force discharge', 'Standby'] } }, 'sensor.soc': { state: '63', attributes: { friendly_name: 'Battery level' } }, ...states } },
  ...fields,
});
const text = markup => markup.replace(/<[^>]*>/g, ' ').replace(/\s+/g, ' ').trim();
const method = (name, fields) => (...args) => Object.assign(new parts.EnergyBattery(), { hass: { language: 'en' }, ...fields })[name](...args);

test('every text of the battery card and the Sources tab is translated', () => {
  const texts = file => file.slice(0, file.indexOf('static styles')) + file.slice(file.indexOf('connectedCallback'));
  const body = texts(page) + texts(sourcesPage);
  const literals = [...body.matchAll(/'((?:[^'\\\n]|\\.)*)'/g)].map(match => match[1].replace(/\\'/g, "'"));
  // Sentences and labels start with a capital, a digit or a filled-in value.
  const keys = new Set(literals.filter(key => /^[A-Z0-9{].* \S/.test(key) || /^[A-Z][a-z]+(\.\.\.)?$/.test(key)));
  for (const known of ['Escape']) keys.delete(known);
  assert.ok(keys.size > 150);
  assert.deepEqual([...keys].filter(key => !translated(key)), []);
});

test('every reason the planner and the control write down is translated', () => {
  const planner = python('battery_planner.py');
  const reasons = [
    ...planner.slice(planner.indexOf('_REASONS = {'), planner.indexOf('@dataclass')).matchAll(/: "([^"]+)"/g),
    ...planner.matchAll(/reason = "([^"]+)"/g),
    ...planner.matchAll(/empty_plan\(\s*"\w+",\s*"([^"]+)"/g),
    ...python('battery_control.py').matchAll(/return "\w+", "([^"]+)"/g),
    ...python('battery_follow.py').matchAll(/"((?:The|A) [^"]+ battery rests)"/g),
    ...python('battery_control.py').matchAll(/"((?:The b|B)attery (?:now |seems |is |follows )[^"]+[a-zW]|The battery is not checked[^"]+)"/g),
    ...python('battery_follow.py').matchAll(/TimeoutError\("([^"]+)"\)/g),
  ].map(match => match[1]);
  assert.ok(reasons.length > 10);
  assert.deepEqual([...new Set(reasons)].filter(key => !translated(key)), []);
});

test('every live state of the following battery is explained in every language', () => {
  const follower = python('battery_follow.py');
  const notes = Object.entries(parts.LIVE_NOTES);
  assert.ok(notes.length >= 6);
  for (const [status, note] of notes) {
    assert.ok(translated(note), note);
    assert.ok(follower.includes(`"${status}"`), status);
    for (const language of ['en', ...LANGUAGES]) {
      const shown = text(card({ _plan: ready([['self_use', -400, 0.3], ['hold', 0, 0.2]]), _follow: { status } }, { language }).render());
      assert.ok(shown.includes(panelText({ language }, note)), `${language} ${status}`);
    }
  }
});

test('a battery that does the opposite is explained while it does not follow too', () => {
  assert.ok(python('battery_follow.py').includes('"status": "recheck" if again else "reversed"'));
  const shown = text(card({ _plan: ready(CHEAP_NOW), _follow: { active: false, status: 'reversed' } }).render());
  assert.match(shown, /do the opposite of what is asked/);
});

test('the card shows what the battery really does now', () => {
  const now = (power, { unit = 'W', invert = false, follow = {}, sensor = true } = {}) => card({
    _sources: sensor ? { battery_power: 'sensor.power', battery_invert: invert } : {}, _follow: follow,
  }, { states: { 'sensor.power': { state: String(power), attributes: { unit_of_measurement: unit } } } })._nowText();
  // The sensor counts supplying as positive.
  assert.equal(now(420), 'Supplies 420 W now');
  assert.equal(now(-2.95, { unit: 'kW' }), 'Charges with 2950 W now');
  assert.equal(now(420, { invert: true }), 'Charges with 420 W now');
  assert.equal(now(0), 'Rests now');
  assert.equal(now('unavailable'), '');
  // Without a sensor only a battery that is steered is known.
  assert.equal(now(0, { sensor: false }), '');
  assert.equal(now(0, { sensor: false, follow: { steering: true, power_w: -400 } }), 'Supplies 400 W now');
  assert.equal(now(0, { sensor: false, follow: { steering: false, power_w: -400 } }), '');
});

test('the card first tells whether it only advises or controls the battery', () => {
  const shown = mode => text(card({ _plan: ready(CHEAP_NOW), _cfg: { ...card()._cfg, execution_mode: mode } }).render());
  assert.match(shown('advice'), /^Advice only You only get advice\. Your battery is not controlled\./);
  assert.match(shown('shadow'), /^Practice run .*your battery is not controlled\./);
  assert.match(shown('automatic'), /^Automatic Your battery is controlled automatically\./);
  assert.match(shown('advice'), /Best thing to do now Charge from the grid/);
  assert.match(shown('automatic'), /The plan for now Charge from the grid/);
  // Advice alone saves nothing yet.
  assert.match(shown('advice'), /Could save you about €1\.34/);
  assert.match(shown('automatic'), /Saves you about €1\.34/);
  // A setup of before this choice existed.
  assert.match(text(card({ _cfg: { enabled: true, automatic_control: true } }).render()), /^Automatic/);
  assert.match(text(card({ _cfg: { enabled: true } }).render()), /^Advice only/);
});

test('the card explains the plan with the prices of the plan itself', () => {
  const why = (hours, plan, options) => card({ _plan: ready(hours, plan) }, options)._why();
  assert.match(why(CHEAP_NOW), /^Electricity costs €0\.09 per kWh now and €0\.41 later on \(.+\)\. Then your house runs on the battery\.$/);
  assert.match(why([['charge', 3000, 0.09], ['hold', 0, 0.2]]), /^Electricity is cheap now: €0\.09 per kWh\.$/);
  assert.match(why([['hold', 0, 0.2], ['self_use', -900, 0.41]]), /keeps its energy\. .*€0\.20 .*€0\.41/);
  assert.match(why([['store_solar', 300, 0.2], ['self_use', -900, 0.41]]), /Your house uses the grid now, for €0\.20/);
  // It never says that later is dearer when that is not so.
  assert.equal(why([['hold', 0, 0.41], ['self_use', -900, 0.2]]), 'A reason.');
  assert.equal(why([['hold', 0, 0.25], ['self_use', -900, 0.25]]), 'A reason.');
  assert.match(why([['self_use', -400, 0.25], ['self_use', -900, 0.25]]), /as little electricity from the grid as possible/);
  // Prices to doubt are the reason themselves, whatever the plan wanted.
  assert.match(why([['self_use', -400, 0.2]], { reason: 'The prices ahead are too uncertain to buy or sell on' }), /too uncertain/);
  // Selling and using the battery are not the same.
  assert.match(why([['discharge', -3000, 0.6]]), /^Selling pays more/);
  const sale = timeline([['discharge', -3000, 0.6]]).map(period => ({ ...period, feed_in_price: 0.47 }));
  assert.match(card({ _plan: ready([['discharge', -3000, 0.6]], { timeline: sale }) })._why(), /^You get €0\.47 per kWh now/);
  assert.match(why([['discharge', -3000, 0.6]], { available_actions: ['hold', 'charge', 'discharge'] }), /good moment to use the battery/);
  for (const language of LANGUAGES) {
    for (const action of ['charge', 'hold', 'store_solar']) {
      assert.match(why([[action, 0, 0.2], ['self_use', -900, 0.41]], {}, { language }), /0[.,]20.*0[.,]41/, `${language} ${action}`);
    }
  }
});

test('an old P1 meter is not told as something that goes away', () => {
  // The plan knows it, and while it follows the battery does too.
  assert.match(python('battery_coordinator.py'), /fuse_unknown=no_charging/);
  const plan = known => ready([['hold', 0, 0.09], ['self_use', -400, 0.41]], { fuse_unknown: known });
  for (const language of LANGUAGES) {
    const name = panelText({ language }, 'Check your grid connection live');
    const times = (known, follow, mode = 'automatic') => text(card({
      _plan: plan(known), _follow: follow, _cfg: { ...card()._cfg, execution_mode: mode },
    }, { language }).render()).split(name).length - 1;
    // Once, with the setting that can change it.
    assert.deepEqual([
      times(true, {}), times(true, { status: 'fuse_unknown' }), times(false, { status: 'fuse_unknown' }), times(true, {}, 'advice'), times(false, {}),
    ], [1, 1, 1, 1, 0], language);
    // With a tariff tier on, that keeps the check on as well.
    const tier = text(card({ _plan: plan(true), _cfg: { ...card()._cfg, capacity_tariff_enabled: true } }, { language }).render());
    assert.ok(tier.includes(name) && tier.includes(panelText({ language }, 'Stay below a tariff tier')), language);
  }
  const shown = mode => text(card({ _plan: plan(true), _cfg: { ...card()._cfg, execution_mode: mode } }).render());
  assert.match(shown('automatic'), /So your battery does not charge from the grid, and the plan does not count on it\. You can allow it/);
  // Advice does not control the battery, so it says nothing about that.
  for (const mode of ['advice', 'shadow']) assert.match(shown(mode), /So the plan does not count on charging from the grid\. You can allow it/);
});

test('a battery that has to wait says so, everywhere on the card', () => {
  const waiting = ready(CHEAP_NOW, {
    recommendation: 'hold', reason: 'A reason Safety guard: There is too little room left on your main fuse',
  });
  const shown = text(card({ _plan: waiting }).render());
  assert.match(shown, /The plan for now Rest The battery would like to charge, but has to wait\. There is too little room left on your main fuse\./);
  assert.match(shown, /Charge from the grid Waits now, and starts as soon as that is possible\./);
  const limited = text(card({ _plan: { ...waiting, recommendation: 'charge' } }).render());
  assert.match(limited, /The plan for now Charge from the grid The battery does this with less power\./);
  assert.doesNotMatch(limited, /Waits now/);
});

test('the plan is shown as hours and as steps', () => {
  const shown = card({ _plan: ready(CHEAP_NOW) }).render();
  assert.equal(shown.match(/class="hour /g).length, 5);
  assert.equal(shown.match(/class="bar \w+ estimate"/g).length, 1);
  assert.match(text(shown), /Striped bars are an estimate/);
  assert.match(text(shown), /Lowest: €0\.08 \(.+?\)\. Highest: €0\.41/);
  // The same thing hour after hour is one step.
  assert.equal(shown.match(/<li>/g).length, 3);
  const same = text(card({ _plan: ready([['self_use', -400, 0.25], ['self_use', 300, 0.25]]) }).render());
  assert.match(same, /Your price is the same all day: €0\.25.*Now until/);
  assert.doesNotMatch(same, /Striped|The higher the bar/);
  // Bars that are all the same tell nothing.
  assert.doesNotMatch(card({ _plan: ready([['self_use', -400, 0.25], ['self_use', 300, 0.25, 'predicted']]) }).render(), /class="chart"|Striped/);
  // Nothing to show is no empty chart.
  assert.doesNotMatch(card({ _plan: { status: 'not_ready', reason: 'There is no electricity price for this moment yet' } }).render(), /class="chart"/);
});

test('hours that are over and negative prices fit in the chart', () => {
  const periods = timeline([['hold', 0, -0.05], ['charge', 3000, 0], ['self_use', -900, 0.3]]);
  assert.deepEqual(battery.barHeights(periods), [20, 31, 100]);
  assert.equal(battery.comingPeriods(periods, start.getTime() + HOUR + 1).length, 2);
  assert.equal(battery.comingPeriods(timeline(Array(40).fill(['hold', 0, 0.2])), start.getTime() + 1).length, 24);
  assert.deepEqual(battery.comingPeriods(undefined, 0), []);
  assert.equal(battery.bestUse(periods).consumer_price, 0.3);
  assert.equal(battery.bestUse(periods.slice(0, 2)), undefined);
});

test('times follow the clock and the day of the home', () => {
  const zone = { config: { time_zone: 'Europe/Amsterdam' } };
  // Tomorrow there, also in the hour in which it is still today in London.
  const day = new Intl.DateTimeFormat('en-CA', { timeZone: 'Europe/Amsterdam' }).format(new Date(Date.now() + 86_400_000));
  const winter = new Intl.DateTimeFormat('en', { timeZone: 'Europe/Amsterdam', timeZoneName: 'shortOffset' }).format(new Date(`${day}T12:00:00Z`)).includes('+1');
  const [from, midnight] = [`${day}T19:00:00Z`, `${day}T${winter ? 23 : 22}:00:00Z`];
  const english = card({}, { ...zone, locale: { time_format: '24' } });
  assert.equal(english._moment(from), `tomorrow ${winter ? '20' : '21'}:00`);
  // An end at midnight still belongs to the day before it.
  assert.equal(english._end(from, midnight), 'midnight');
  assert.equal(card({}, { ...zone, language: 'nl' })._end(from, midnight), 'middernacht');
  assert.match(card({}, { ...zone, locale: { time_format: '12' } })._clock(from), /^\d:00.PM$/);
  assert.match(card({}, { ...zone, language: 'nl' })._clock(`${day}T06:00:00Z`), /^0[78]:00$/);
  assert.match(card({}, { ...zone, language: 'nl' })._moment(from), /^morgen \d\d:00$/);
  // Without a time zone it does not break.
  assert.match(card({}, { config: {} })._clock(from), /\d/);
});

test('the level shows what always stays in the battery', () => {
  const level = (state, cfg = {}) => card({ _plan: ready(CHEAP_NOW), _cfg: { ...card()._cfg, ...cfg } }, { states: { 'sensor.soc': { state, attributes: {} } } })._renderLevel();
  assert.match(text(level('63')), /^63% full about 6\.3 kWh The line marks the 15%/);
  assert.match(level('12'), /level-fill low/);
  assert.doesNotMatch(level('63', { reserve_soc: 0 }), /level-reserve/);
  for (const state of ['unavailable', 'unknown', '']) assert.equal(level(state), '');
});

test('a battery that is not set up yet gets an explanation and one button', () => {
  const shown = text(card({ _cfg: {} }).render());
  assert.match(shown, /^Get more out of your home battery .*starts with advice only.* Set up$/);
  assert.match(text(card({ _cfg: {} }, { admin: false }).render()), /Ask an administrator/);
});

test('settings are asked in plain words, with only what matters', () => {
  const settings = (form, fields = {}, options) => card({ _modal: true, _form: { ...card()._cfg, ...form }, ...fields }, options)._renderModal();
  const advice = text(settings({ execution_mode: 'advice' }));
  assert.doesNotMatch(advice, /How can your battery be controlled/);
  assert.match(advice, /1 How do you want to use this\?.*2 Your battery.*3 What may the plan use\?.*More settings/);
  const automatic = text(settings({}));
  assert.match(automatic, /3 How can your battery be controlled\?.*4 What may your battery do\?|3 How can your battery be controlled\?/);
  // The power of the battery is needed for its use and for the main fuse.
  assert.match(automatic, /Tip: also choose the power sensor/);
  assert.doesNotMatch(text(settings({}, { _sources: { battery_power: 'sensor.p' } })), /Tip: also choose the power sensor/);
  // People think in percent, the planner in fractions.
  const form = settings({ charge_efficiency: 0.93, minimum_confidence: 0.55 });
  assert.match(form, /id=field-charge_efficiency type="number"[^>]*value=93\s/);
  assert.match(form, /id=field-minimum_confidence type="number"[^>]*value=55\s/);
  // What went wrong stands next to the button that was pressed.
  const wrong = settings({}, { _error: 'Fill in how much fits in your battery.' });
  assert.ok(wrong.indexOf('role="alert"') > wrong.indexOf('modal-foot'));
});

const typing = (setup, key, value, validity = {}) => {
  setup._renderNumber(key);
  handlers.at(-1)({ target: { value, validity } });
};
const shownIn = (setup, key) => setup._renderNumber(key).match(/value=(\S*)\s/)[1];

test('a percentage that is typed is saved as a fraction', () => {
  const setup = card({ _form: { charge_efficiency: 0.95 }, _typed: {} });
  typing(setup, 'charge_efficiency', '93');
  assert.equal(setup._form.charge_efficiency, 0.93);
  typing(setup, 'charge_power', '2500');
  assert.equal(setup._form.charge_power, 2500);
});

test('a number field keeps what is typed, also when it is empty', () => {
  const setup = card({ _form: { charge_power: 3000 }, _typed: {} });
  assert.equal(shownIn(setup, 'charge_power'), '3000');
  typing(setup, 'charge_power', '');
  assert.equal(shownIn(setup, 'charge_power'), '');
  assert.equal(setup._form.charge_power, undefined);
  typing(setup, 'charge_power', '8');
  assert.equal(shownIn(setup, 'charge_power'), '8');
  // Half a number is not written back over what somebody is typing.
  typing(setup, 'charge_power', '', { badInput: true });
  assert.equal(shownIn(setup, 'charge_power'), '8');
  assert.ok(Number.isNaN(setup._form.charge_power));
  // A field that nobody filled in says so, with an example.
  const empty = card({ _form: {}, _typed: {} });
  for (const [key, example] of [['capacity_kwh', 10], ['charge_power', 3000], ['max_discharge_power', 3000]]) {
    assert.equal(shownIn(empty, key), '');
    assert.ok(empty._renderNumber(key).includes(`placeholder=For example ${example}`), key);
  }
});

const saving = (form = {}, fields = {}, options = {}) => {
  const log = [];
  const setup = card({
    _form: { ...card()._cfg, charge_option: 'Force charge', max_discharge_power: 2500, target_soc: 90, ...form },
    _modal: true, _typed: {}, _journal: [], ...fields,
  }, {
    callApi: async (verb, path, body) => { log.push([verb, path.split('/').pop(), body]); },
    callWS: async message => {
      log.push([message.type.split('smarthomeshop/')[1], message.config]);
      return options.answer?.(message) ?? { battery: message.config };
    },
    callService: async (_domain, service, data) => { log.push([service, data.action]); },
    ...options,
  });
  setup.log = log;
  return setup;
};

test('numbers that cannot be right are not saved', async () => {
  const error = async (form, fields, options) => {
    const setup = saving(form, fields, options);
    await setup._save();
    assert.equal(setup._modal, !!setup._error);
    assert.equal(setup.log.length > 0, !setup._error);
    return setup._error;
  };
  assert.equal(await error({}), '');
  assert.match(await error({ charge_power: 5 }), /in watts, not in kilowatts/);
  assert.match(await error({ max_discharge_power: 5 }), /in watts, not in kilowatts/);
  assert.match(await error({ charge_power: undefined }), /how fast your battery charges/);
  assert.match(await error({ capacity_kwh: undefined }), /how much fits/);
  assert.match(await error({ capacity_kwh: undefined }, { _sources: { battery_capacity_entity: 'sensor.x' } }), /gives no reading now/);
  assert.equal(await error({ planning_hours: 60 }), 'Look ahead (hours): fill in a number from 6 to 48.');
  assert.match(await error({ planning_hours: 60 }, {}, { language: 'nl' }), /vul een getal in van 6 tot en met 48\.$/);
  assert.equal(await error({ charge_efficiency: 9.5 }), 'Efficiency when charging (%): fill in a number from 50 to 100.');
  assert.match(await error({ grid_safety_margin: NaN }), /Keep this much room free/);
  assert.match(await error({ reserve_soc: 90 }), /must be less than/);
  // A field that nobody sees cannot be the problem.
  assert.equal(await error({ grid_safety_margin: NaN, grid_guard_enabled: false }), '');
  assert.equal(await error({ capacity_tariff_target_kw: NaN }), '');
  // An empty field gets its usual value.
  const usual = saving({ charge_efficiency: undefined, reserve_soc: undefined });
  await usual._save();
  const saved = usual.log.find(([type]) => type === 'battery/set')[1];
  assert.deepEqual([saved.charge_efficiency, saved.reserve_soc], [0.95, 15]);
});

test('the field that has to be put right is pointed at', async () => {
  const setup = saving({ planning_hours: 60 });
  await setup._save();
  assert.match(setup._renderNumber('planning_hours'), /aria-invalid=true/);
  assert.doesNotMatch(setup._renderNumber('capacity_kwh'), /aria-invalid=true/);
  // It is under More settings, and that may be closed.
  const [more, focused] = [{ open: false }, []];
  setup.renderRoot = { querySelector: selector => ({ closest: () => more, focus: () => focused.push(selector) }) };
  setup.updated(new Map([['_wrong', undefined]]));
  assert.equal(more.open, true);
  assert.deepEqual(focused, ['#field-planning_hours']);
  // Typing takes the message away, but not when it is about another field.
  typing(setup, 'capacity_kwh', '12');
  assert.notEqual(setup._error, '');
  typing(setup, 'planning_hours', '24');
  assert.equal(setup._error, '');
  assert.doesNotMatch(setup._renderNumber('planning_hours'), /aria-invalid=true/);
  await setup._save();
  assert.equal(setup._modal, false);

  const reserve = saving({ reserve_soc: 90 });
  await reserve._save();
  assert.match(reserve._renderNumber('reserve_soc'), /aria-invalid=true/);
  // This one is not about a number.
  const sensor = saving({ soc_sensor: '' });
  await sensor._save();
  assert.match(sensor._error, /Choose the sensor with the level/);
  assert.equal(sensor._wrong, undefined);
  const control = saving({ control_entity: '' });
  await control._save();
  assert.match(control._error, /Choose what controls your battery/);
  assert.equal(control._wrong, undefined);
});

test('the page and Home Assistant agree on what numbers are allowed', () => {
  const schema = python('websocket_api.py').split('_BATTERY_SCHEMA = ')[1].split('extra=vol')[0];
  for (const [key, { min, max, percent }] of Object.entries(parts.NUMBERS)) {
    const range = schema.split(`vol.Optional("${key}"`)[1].split('vol.Optional(')[0].match(/Range\(min=([\d.]+), max=([\d.]+)\)/);
    if (!range) continue;
    const scale = percent ? 100 : 1;
    assert.ok(min >= Number(range[1]) * scale && max <= Number(range[2]) * scale, key);
  }
  for (const key of ['capacity_kwh', 'charge_power', 'max_discharge_power', 'planning_hours']) {
    assert.match(schema.split(`vol.Optional("${key}"`)[1].split('vol.Optional(')[0], /Range\(/, key);
  }
});

test('a practice run gets the automation that writes down its commands', async () => {
  const order = async (form, cfg = {}) => {
    const setup = saving(form, { _cfg: { ...card()._cfg, ...cfg } });
    await setup._save();
    assert.equal(setup._error, '');
    return setup.log.map(([what, id]) => [what, typeof id === 'string' ? id : ''].join(' ').trim())
      .filter(line => !/journal|plan$|DELETE shs_batt_/.test(line));
  };
  // It starts after saving, so it can never send anything to the battery.
  assert.deepEqual(await order({ execution_mode: 'shadow' }), [
    'apply_battery_recommendation self_use', 'DELETE shs_batt', 'battery/set', 'POST shs_batt',
  ]);
  assert.deepEqual(await order({ execution_mode: 'advice' }, { execution_mode: 'shadow' }), ['DELETE shs_batt', 'battery/set']);
  assert.deepEqual(await order({}), ['POST shs_batt', 'battery/set']);
});

test('what went wrong while saving or removing is told in the window', async () => {
  const failed = async (error, language = 'en') => {
    const setup = saving({}, {}, { language, answer: ({ type }) => { if (type.endsWith('battery/set')) throw error; } });
    await setup._save();
    assert.equal(setup._modal, true);
    assert.equal(setup._busy, false);
    return setup._error;
  };
  const conflict = name => ({ code: 'control_conflict', message: `Battery control is already used by automatic ${name}` });
  assert.match(await failed(conflict('Smart EV')), /^Smart EV already uses this to control your car/);
  assert.match(await failed(conflict('Smart Loads')), /^Smart Loads already uses this/);
  assert.match(await failed(conflict('Smart Loads'), 'nl'), /^Slimme apparaten gebruikt dit al/);
  assert.equal(await failed({ message: 'boom' }), 'Saving did not work. Try it again. boom');
  // The names come from the backend.
  for (const name of ['Smart EV', 'Smart Loads']) assert.ok(python('websocket_api.py').includes(conflict(name).message));

  globalThis.window = { confirm: () => true };
  try {
    const setup = saving({}, {}, { answer: () => { throw new Error('boom'); } });
    await setup._remove();
    assert.equal(setup._error, 'Removing did not work. Try it again.');
    assert.equal(setup._modal, true);
  } finally { delete globalThis.window; }
});

test('a swapped battery can be put right with one press', async () => {
  const press = async (language, label, options = {}) => {
    const setup = saving({}, { _cfg: { ...card()._cfg, control_kind: 'number', control_entity: 'select.mode', ...options.cfg }, _follow: { status: 'reversed' }, ...options.fields }, { language });
    handlers.length = 0;
    const shown = setup._renderNotices();
    setup.shown = text(flat(shown));
    const buttons = [...flat(shown).matchAll(/<button[^>]*@click="(\d+)"[^>]*>(.*?)<\/button>/gs)].map(match => [text(match[2]), handlers[match[1]]]);
    const pressed = buttons.find(([name]) => name === label)?.[1];
    assert.ok(pressed, `${label} in ${buttons.map(([name]) => name)}`);
    setup._load = async () => { setup.log.push(['load']); };
    await pressed.call(setup);
    return setup;
  };
  const AROUND = 'Control the battery the other way around';
  const following = { follow_house: true };
  const around = await press('en', AROUND, { cfg: following });
  assert.match(around.shown, /kept at 0 W\. Press Control the battery the other way around\./);
  assert.equal(around.log[0][0], 'battery/set');
  assert.equal(around.log[0][1].control_invert, true);
  assert.equal(around.log[0][1].charge_power, 2500);
  assert.deepEqual(around.log[1], ['load']);
  assert.equal((await press('en', AROUND, { cfg: { control_invert: true } })).log[0][1].control_invert, false);
  // The same settings once more start a new check.
  assert.equal((await press('nl', 'Opnieuw controleren', { cfg: { ...following, control_invert: true } })).log[0][1].control_invert, true);
  // Every language names the buttons the way they are written.
  for (const language of LANGUAGES) {
    const { shown } = await press(language, panelText({ language }, 'Check again'), { cfg: following });
    for (const label of [AROUND, 'Check again']) {
      assert.equal(shown.split(panelText({ language }, label)).length, 3, `${language} ${label}`);
    }
    // Without the meter or a sensor nothing can show whether it is solved.
    const blind = (await press(language, panelText({ language }, AROUND))).shown;
    assert.ok(!blind.includes(panelText({ language }, 'Check again')), language);
    assert.ok(blind.includes(panelText({ language }, 'Follow your house')), language);
  }
  // The sensor of the battery can show it too.
  await press('en', 'Check again', { fields: { _sources: { battery_power: 'sensor.power' } } });
  const sensor = await press('en', 'Read the sensor the other way around', { fields: { _sensorFinding: 'sensor' } });
  assert.match(sensor.shown, /counts the other way around/);
  assert.deepEqual(sensor.log[0], ['energy_sources/set', { battery_invert: true }]);
  // Somebody without rights is told who can do this.
  const visitor = card({ _plan: ready(CHEAP_NOW), _follow: { status: 'reversed' }, _sensorFinding: 'sensor' }, { admin: false });
  assert.match(text(flat(visitor._renderNotices())), /Ask an administrator of Home Assistant to solve this/);
  assert.doesNotMatch(flat(visitor._renderNotices()), /<button|Press/);
});

test('nobody is blamed before the meter has shown who is right', () => {
  const shown = (finding, mode = 'automatic', language = 'en') => flat(card({ _plan: ready(CHEAP_NOW), _sensorFinding: finding, _cfg: { ...card()._cfg, execution_mode: mode } }, { language })._renderNotices());
  const unsure = shown('unsure');
  assert.match(text(unsure), /contradict each other.*Look in the app of your battery whether it does what the plan wants\. Does it\?.*Does it do the opposite\?.*step 3/);
  assert.doesNotMatch(unsure, /<button|notice warn/);
  // Only a meter that is there can find it out.
  assert.doesNotMatch(text(unsure), /P1 meter/);
  const plan = ready(CHEAP_NOW, { guard: { status: 'safe', fuse_entity_id: 'sensor.fuse', grid_entity_id: 'sensor.grid' } });
  assert.match(text(flat(card({ _plan: plan, _sensorFinding: 'unsure' })._renderNotices())), /Your P1 meter finds out by itself which one is right\. You only have to do something when this stays for more than a day\. Then look/);
  assert.match(shown('sensor'), /<button/);
  // Without control there is nothing to find out, but a sensor stays wrong.
  assert.doesNotMatch(text(shown('unsure', 'advice')), /contradict/);
  assert.match(text(shown('sensor', 'advice')), /counts the other way around/);
  for (const finding of ['', 'something new']) assert.doesNotMatch(text(shown(finding)), /contradict|opposite|undefined/);
  // The card knows every finding of the backend.
  const names = [...python('energy_guard.py').matchAll(/^(?:SENSOR_UNSURE|SENSOR_OPPOSITE|BATTERY_OPPOSITE) = "(\w+)"/gm)].map(match => match[1]);
  assert.deepEqual(names.sort(), ['battery', 'sensor', 'unsure']);
  for (const name of names) assert.notEqual(text(shown(name)), text(shown('')), name);
  // The step and the button are called what they are called in the window.
  for (const language of LANGUAGES) {
    const name = panelText({ language }, 'Read the sensor the other way around');
    for (const finding of ['sensor', 'unsure']) assert.ok(text(shown(finding, 'automatic', language)).includes(name), `${language} ${finding}`);
    const panels = card({ _plan: ready(CHEAP_NOW, { history_issue: 'solar_without_sensor' }) }, { language });
    assert.ok(panels._historyNote().includes(name), language);
  }
});

test('wrong modes stop the plan until they are chosen again', () => {
  const shown = (fields = {}, options = {}) => card({ _plan: ready(CHEAP_NOW), _sensorFinding: 'battery', ...fields }, options);
  for (const language of LANGUAGES) {
    const words = text(shown({}, { language }).render());
    const say = key => panelText({ language }, key);
    for (const line of [
      'Your battery is only partly used now. Below you see why.',
      'This only happens once the problem above is solved.',
      'Your battery is not set up right',
      'It does the opposite of what is asked. So it does not charge from the grid now and does not sell.',
      'Choose the right switch or the right modes under Settings, step 3, and press Save. Then your battery does everything the plan wants again.',
    ]) assert.ok(words.includes(say(line)), `${language}: ${line}`);
    // The note names the window and its button as they are written.
    assert.ok(say(parts.LIVE_NOTES.opposite).includes(say('Settings')) && say(parts.LIVE_NOTES.opposite).includes(say('Save')), language);
  }
  assert.doesNotMatch(text(shown().render()), /Saves you|Electricity costs/);
  // Following the house goes on, so only charging and selling do not happen.
  const steps = hours => text(shown({ _plan: ready(hours) })._renderPlan());
  const later = steps([['self_use', -400, 0.2], ['charge', 3000, 0.1], ['discharge', -3000, 0.5]]);
  assert.match(later, /Follow your house Stores solar[^.]*\.(?! This only).*Charge from the grid This only happens once.*This only happens once/);
  assert.doesNotMatch(later, /Waits now|afterwards/);
  assert.match(steps(CHEAP_NOW), /Charge from the grid This only happens once the problem above is solved\./);
  // The button opens the settings right there.
  assert.match(flat(shown()._renderNotices()), /notice warn.*<button.*Settings/s);
  const visitor = flat(shown({}, { admin: false })._renderNotices());
  assert.match(text(visitor), /Ask an administrator of Home Assistant to solve this/);
  assert.doesNotMatch(visitor, /<button/);
  // Advice controls nothing, so nothing is stopped either.
  assert.equal(shown({ _cfg: { ...card()._cfg, execution_mode: 'advice' } })._fault(), '');
});

test('a repair that does not work says so', async () => {
  const setup = saving({}, { _follow: { status: 'reversed' } }, { answer: () => { throw new Error('boom'); } });
  await setup._checkAgain(true);
  assert.equal(setup._busy, false);
  assert.match(text(flat(setup._renderNotices())), /That did not work\. Try it again\./);
});

test('a battery that is not controlled now does not look as if it is', () => {
  const states = Object.keys(parts.FAULT_TITLES).filter(status => status !== 'opposite');
  assert.deepEqual(states, ['reversed', 'recheck', 'meter_unavailable', 'battery_unavailable', 'failed']);
  const shown = (follow, fields = {}, options) => text(card({ _plan: ready([['self_use', -400, 0.2], ['hold', 0, 0.4]]), _follow: follow, ...fields }, options).render());
  for (const status of states) {
    const fault = shown({ active: true, status });
    assert.match(fault, /^Automatic Your battery is not controlled at this moment\. Below you see why\./, status);
    assert.ok(fault.includes(`At this moment ${parts.FAULT_TITLES[status]} The plan wants: Follow your house. That is not possible at this moment.`), status);
    // What goes away by itself, and what somebody has to solve.
    const own = status !== 'reversed';
    assert.equal(/Waits now, and starts as soon as that is possible/.test(fault), own, status);
    assert.equal(/full afterwards/.test(fault), own, status);
    assert.equal(fault.split('This only happens once the problem above is solved.').length - 1, own ? 0 : 1, status);
    assert.doesNotMatch(fault, /Saves you|supplies your house\. So you use/, status);
  }
  // Standing still is no problem for a plan that wants the battery to rest.
  for (const status of ['reversed', 'recheck', 'meter_unavailable']) {
    const rest = shown({ active: true, status }, { _plan: ready([['hold', 0, 0.2], ['self_use', -400, 0.4]]) });
    assert.ok(rest.includes(`${parts.FAULT_TITLES[status]} The plan wants it to rest now, and that is what it does.`), status);
    assert.match(rest, /Rest Does nothing and keeps its energy\./, status);
    assert.doesNotMatch(rest, /That is not possible|Waits now/, status);
  }
  assert.match(shown({ active: true, status: 'battery_unavailable' }, { _plan: ready([['hold', 0, 0.2], ['self_use', -400, 0.4]]) }), /The plan wants: Rest\. That is not possible at this moment\./);
  // The strip looks different too, not only the words in it.
  const strip = follow => card({ _plan: ready(CHEAP_NOW), _follow: follow }).render().match(/<div class="mode (\w+)">/)[1];
  assert.equal(strip({ status: 'reversed' }), 'fault');
  assert.equal(strip({ active: true, status: 'following' }), 'automatic');
  const fine = shown({ active: true, status: 'following' });
  assert.match(fine, /^Automatic Your battery is controlled automatically\..*Saves you about/);
  // Advice never controls anything, so nothing is wrong with that.
  assert.match(shown({ status: 'failed' }, { _cfg: { ...card()._cfg, execution_mode: 'advice' } }), /Best thing to do now Follow your house/);
  // The control itself is gone.
  assert.match(shown({}, {}, { states: { 'select.mode': { state: 'unavailable', attributes: { friendly_name: 'Mode' } } } }), /Your battery does not answer .*No reading now: Mode\./);
  // A fixed command that failed a moment ago, and one of an hour ago.
  const failed = minutes => [{ kind: 'verification', status: 'unavailable' }, { kind: 'execution', status: 'failed', action: 'charge', timestamp: new Date(Date.now() - minutes * 60_000).toISOString() }];
  assert.match(shown({}, { _journal: failed(4) }), /did not take the last command/);
  assert.doesNotMatch(shown({}, { _journal: failed(60) }), /did not take the last command/);
  assert.doesNotMatch(shown({ active: true }, { _journal: failed(4) }), /did not take the last command/);
  assert.doesNotMatch(shown({}, { _journal: [{ kind: 'execution', status: 'sent' }, ...failed(4)] }), /did not take the last command/);
});

test('a control that never tells what was set is not missing', () => {
  const states = { 'number.x': { state: 'unknown', attributes: { unit_of_measurement: 'W' } } };
  const cfg = { ...card()._cfg, control_kind: 'number', control_entity: 'number.x', follow_house: true };
  assert.deepEqual(card({ _cfg: cfg }, { states })._missingEntities(), []);
  assert.deepEqual(card({ _cfg: { ...cfg, pv_forecast_sensor: 'sensor.gone' } }, { states })._missingEntities(), ['sensor.gone']);
});

test('a sensor that counts the other way around is read that way', () => {
  const now = (invert, finding) => card({ _sources: { battery_power: 'sensor.power', battery_invert: invert }, _sensorFinding: finding },
    { states: { 'sensor.power': { state: '3000', attributes: { unit_of_measurement: 'W' } } } })._nowText();
  assert.equal(now(false, ''), 'Supplies 3000 W now');
  assert.equal(now(false, 'sensor'), 'Charges with 3000 W now');
  assert.equal(now(true, 'sensor'), 'Supplies 3000 W now');
  assert.equal(now(false, 'battery'), 'Supplies 3000 W now');
  // Nobody knows which way it is, so nothing is said about it.
  assert.doesNotMatch(now(false, 'unsure'), /3000/);
});

test('the card tells when nothing watches the main fuse', () => {
  const shown = (guard, cfg = {}, follow = {}) => text(flat(card({ _plan: ready(CHEAP_NOW, { guard }), _follow: follow, _cfg: { ...card()._cfg, ...cfg } })._renderNotices()));
  assert.match(shown({ status: 'safe' }), /Nothing watches your main fuse.*Take at most from the grid/);
  for (const quiet of [
    shown({ status: 'safe', fuse_entity_id: 'sensor.fuse' }),
    shown({ status: 'safe' }, { grid_import_limit: 5000 }),
    shown({ status: 'safe' }, { grid_guard_enabled: false }),
    shown({ status: 'safe' }, { execution_mode: 'advice' }),
    // These already tell the same.
    text(flat(card({ _plan: ready(CHEAP_NOW, { guard: { status: 'safe', fuse_entity_id: 'sensor.fuse' }, fuse_unknown: true }) })._renderNotices())),
    shown({ status: 'safe' }, {}, { status: 'fuse_unknown' }),
  ]) assert.doesNotMatch(quiet, /Nothing watches your main fuse, because/);
  // The notes name fields as they are written, in every language.
  for (const language of LANGUAGES) {
    const note = text(flat(card({ _plan: ready(CHEAP_NOW, { guard: { status: 'safe' } }) }, { language })._renderNotices()));
    assert.match(note, /25 A.*5750.*35 A.*8050/, language);
    assert.ok(note.includes(panelText({ language }, 'Take at most from the grid (W)').replace(' (W)', '')), language);
    assert.ok(note.includes(panelText({ language }, 'More settings')), language);
  }
});

test('the card tells what the solar forecast is good for', () => {
  const note = (plan, sources = {}) => card({ _plan: plan, _sources: sources })._solarNote();
  assert.match(note({ solar_source: 'account', solar_sensor_issue: 'no_hours' }), /uses the solar forecast of your SmartHomeShop\.io account/);
  assert.match(note({ solar_source: 'none', solar_sensor_issue: 'no_hours' }), /cannot use it\. Choose another one/);
  for (const source of ['sensor', 'none']) {
    assert.match(note({ solar_source: source, solar_sensor_issue: 'no_tomorrow' }), /gives no values for tomorrow.*Choose a sensor that also knows tomorrow/);
  }
  assert.equal(note({ solar_source: 'sensor', solar_sensor_issue: null }, { solar_power: 'sensor.solar' }), '');
  assert.match(note({ solar_source: 'none' }, { solar_power: 'sensor.solar' }), /does not know how much sun is coming/);
  assert.equal(note({ solar_source: 'none' }), '');
  assert.equal(note({ solar_source: 'account' }, { solar_power: 'sensor.solar' }), '');
  assert.equal(note({}, { solar_power: 'sensor.solar' }), '');
  assert.match(text(flat(card({ _plan: ready(CHEAP_NOW, { solar_source: 'none', solar_sensor_issue: 'no_hours' }) })._renderNotices())), /no value per hour/);
});

test('the size of the main fuse is shown where the power is filled in', () => {
  const shown = (fuse, form = {}) => text(card({ _modal: true, _form: { ...card()._cfg, ...form }, _mainFuse: fuse })._renderModal());
  assert.match(shown({ amps: 25, phases: 3 }), /Your main fuse: 3 x 25 A\. Your battery stays below it/);
  assert.match(shown({ amps: 35, phases: null }), /Your main fuse: 35 A\./);
  assert.doesNotMatch(shown({}), /Your main fuse:/);
  // The place is named the way Home Assistant writes it, with a way to get there.
  for (const language of LANGUAGES) {
    const modal = card({ _modal: true, _form: card()._cfg, _mainFuse: { amps: 25, phases: 3 } }, { language })._renderModal();
    const name = python(`translations/${language}.json`).match(/"main_fuse_amps": "([^"]+)"/)[1];
    assert.ok(text(modal).includes(name), `${language}: ${name}`);
    assert.match(flat(modal), /href="\/config\/integrations\/integration\/smarthomeshop"/);
  }
  assert.doesNotMatch(shown({ amps: 25 }, { grid_guard_enabled: false }), /Your main fuse:/);
  assert.match(text(card({ _plan: ready(CHEAP_NOW), _mainFuse: { amps: 25, phases: 1 } }).render()), /Your main fuse 1 x 25 A/);
});

test('a number that stops at 0 is told in the settings', () => {
  const note = (min, max, control_invert) => card({}, { states: { 'number.x': { state: '0', attributes: { min, max } } } })._oneWayNote({ control_entity: 'number.x', control_invert });
  assert.equal(note(-3000, 3000), '');
  assert.match(note(0, 3000), /only charge, not supply/);
  assert.match(note(0, 3000, true), /only supply, not charge/);
  assert.match(note(-3000, 0), /only supply, not charge/);
  assert.equal(note(undefined, undefined), '');
  const cfg = { ...card()._cfg, control_kind: 'number', control_entity: 'number.x' };
  const shown = text(card({ _modal: true, _form: cfg }, { states: { 'number.x': { state: '0', attributes: { min: 0, max: 5000 } } } })._renderModal());
  assert.match(shown, /only charge, not supply/);
  assert.match(shown, /Control the battery the other way around For a battery that charges with minus/);
  assert.doesNotMatch(text(card({ _modal: true, _form: card()._cfg })._renderModal()), /the other way around/);
  // Another number may count the other way, so that starts all over.
  const setup = card({ _modal: true, _form: { ...cfg, control_invert: true } });
  setup._setControl('number', 'number.y');
  assert.equal(setup._form.control_invert, false);
});

test('selling is only offered when the battery has a mode for it', () => {
  const shown = form => text(card({ _modal: true, _form: { ...card()._cfg, ...form } })._renderModal());
  assert.match(shown({}), /does not sell to the grid\. Do you want that\?/);
  assert.doesNotMatch(shown({}), /Sell to the grid when that pays/);
  assert.match(shown({ discharge_option: 'Force discharge' }), /Sell to the grid when that pays/);
  assert.match(shown({ control_kind: 'number' }), /Sell to the grid when that pays/);
});

test('selling later is not called running your house on the battery', () => {
  const sale = (action, sell = 0.55) => {
    const hours = [[action, 0, 0.2], ['discharge', -3000, 0.41]];
    const periods = timeline(hours).map((period, index) => ({ ...period, feed_in_price: index ? sell : 0.1 }));
    return plan => card({ _plan: ready(hours, { timeline: periods, ...plan }) })._why();
  };
  assert.match(sale('charge')(), /^Electricity costs €0\.20 per kWh now\. Later on \(.+\) you get €0\.55 per kWh when the battery sells it\.$/);
  assert.match(sale('hold')(), /^The battery keeps its energy\. Later on .*€0\.55/);
  assert.equal(sale('charge', 0.15)(), 'A reason.');
  // Such a battery cannot follow the house, so it supplies at a fixed power.
  assert.match(sale('charge')({ available_actions: ['hold', 'charge', 'discharge'] }), /Then your house runs on the battery/);
  assert.match(sale('discharge')({ available_actions: ['hold', 'charge', 'discharge'] }), /good moment to use the battery/);
});

test('supplying at a fixed power is not always selling', () => {
  const title = available_actions => card({ _plan: { available_actions } })._actionTitle('discharge');
  assert.equal(title(['self_use', 'charge', 'discharge']), 'Sell stored energy');
  assert.equal(title(['hold', 'charge', 'discharge']), 'Supply at a fixed power');
  assert.equal(title(undefined), 'Supply at a fixed power');
});

test('without a plan the card tells what the battery does meanwhile', () => {
  const why = (cfg, follow = {}) => card({ _plan: { status: 'not_ready', reason: 'There is no electricity price for this moment yet' }, _follow: follow, _cfg: { ...card()._cfg, ...cfg } })._why();
  assert.match(why({}), /yet\. Meanwhile your battery follows your house\.$/);
  assert.match(why({ self_use_option: undefined }), /Meanwhile your battery rests\.$/);
  assert.match(why({ control_kind: 'number' }, { active: true }), /follows your house\.$/);
  assert.match(why({ control_kind: 'switch' }), /what is set in its own app\.$/);
  assert.match(why({ execution_mode: 'advice' }), /yet\.$/);
});

test('the chart and the savings say how far they look ahead', () => {
  assert.match(text(card({ _plan: ready(CHEAP_NOW) }).render()), /You see the first 5 hours here\. The plan looks 36 hours ahead/);
  assert.match(text(card({ _plan: ready(CHEAP_NOW, { forecast_hours: 5 }) }).render()), /The plan is made again every few minutes/);
});

test('the logbook only shows what changed, with the day and the power', () => {
  const line = (kind, status, action, target_power_w, reason = 'A reason') => ({ kind, status, action, target_power_w, reason });
  const [first, second] = [line('decision', 'ready', 'charge', 2500), line('execution', 'sent', 'charge', 2500)];
  const newestFirst = [
    line('execution', 'sent', 'charge', 1200),
    line('decision', 'ready', 'charge', 2500),
    line('execution', 'sent', 'charge', 2450),
    second, first,
  ];
  assert.deepEqual(battery.journalChanges(newestFirst), [newestFirst[0], second, first]);
  assert.equal(battery.journalChanges([line('decision', 'ready', 'hold', 0, 'Another'), line('decision', 'ready', 'hold', 0)]).length, 2);
  assert.equal(battery.journalPower(line('execution', 'sent', 'discharge', -1500.4)), 1500);
  // What the house takes is an expectation, not a command.
  assert.equal(battery.journalPower(line('decision', 'ready', 'self_use', -400)), 0);
  const long_ago = new Date(Date.now() - 50 * HOUR).toISOString();
  const shown = text(card({ _plan: ready(CHEAP_NOW), _journal: [{ ...second, timestamp: new Date().toISOString() }, { ...first, timestamp: long_ago }] }).render());
  assert.match(shown, /\d(\s[AP]M)? Sent to your battery Charge from the grid, 2500 W/);
  assert.match(shown, /(Mon|Tue|Wed|Thu|Fri|Sat|Sun) [\d:]+(\s[AP]M)? Plan Charge from the grid, 2500 W/);
  // The plan is made every five minutes, and that is not worth a line each time.
  const all_day = Array.from({ length: 60 }, () => ({ ...first, timestamp: new Date().toISOString() }));
  const quiet = text(card({ _plan: ready(CHEAP_NOW), _journal: all_day }).render());
  assert.equal(quiet.match(/Plan Charge from the grid, 2500 W/g).length, 1);
  // Every kind of line that is written down has its own words.
  const written = python('battery_control.py');
  for (const key of Object.keys(parts.LOG_LABELS)) assert.ok(written.includes(`"${key.split('.')[1]}"`), key);
});

test('the window keeps the keyboard and gives it back', () => {
  const focused = [];
  const setup = card({ _modal: true, _form: card()._cfg, renderRoot: { querySelector: selector => ({ focus: () => focused.push(selector) }) }, _openedFrom: { focus: () => focused.push('button') } });
  setup.updated(new Map([['_modal', false]]));
  handlers.length = 0;
  const shown = setup._renderModal();
  assert.equal(shown.match(/<span tabindex="0" @focus=/g).length, 2);
  for (const handler of handlers.filter(item => String(item).includes('_focusIn'))) handler();
  setup._modal = false;
  setup.updated(new Map([['_modal', true]]));
  setup.updated(new Map([['_hour', 1]]));
  assert.deepEqual(focused, ['.modal', '.right .btn:last-child', '.modal-x', 'button']);
});

const sources = (cfg = {}, { language = 'en', states = {}, ...fields } = {}) => Object.assign(new parts.EnergySourcesCard(), {
  _loaded: true, _cfg: cfg, _form: { ...cfg }, hass: { language, user: { is_admin: true }, states }, ...fields,
});

test('the Sources tab shows what a sensor means', () => {
  const live = (key, state, attributes, invert) => sources({}, { states: { 'sensor.x': { state, attributes } } })._liveValue(key, 'sensor.x', invert);
  const watts = { unit_of_measurement: 'W' };
  assert.equal(live('battery_power', '420', watts).text, 'Supplies 420 W now');
  assert.equal(live('battery_power', '420', watts, true).text, 'Charges with 420 W now');
  assert.equal(live('battery_power', '-2.5', { unit_of_measurement: 'kW' }).text, 'Charges with 2500 W now');
  assert.equal(live('battery_power', '3', watts).text, 'Rests now');
  assert.equal(live('battery_soc', '63', { unit_of_measurement: '%' }).text, 'Now: 63 %');
  // Written like the powers on the card.
  assert.equal(live('solar_power', '12840', watts).text, 'Now: 12840 W');
  assert.deepEqual(live('battery_soc', 'unavailable', {}), { text: 'No reading now', dead: true });
  // One number for a whole day is no forecast for the plan.
  assert.match(live('pv_forecast', '3', { unit_of_measurement: 'kWh' }).text, /gives no value per hour/);
  for (const name of python('battery_coordinator.py').match(/_HOURLY_ATTRIBUTES = \(([^)]*)\)/)[1].match(/\w+/g)) {
    assert.match(live('pv_forecast', '3', { unit_of_measurement: 'kWh', [name]: [] }).text, /^Now: 3 kWh\. /, name);
  }
  // Many forecasts have one sensor per day, and the plan needs tomorrow too.
  const hours = days => ['datetime', 'period_start', 'start', 'time'].map(name => {
    const noon = new Date();
    noon.setDate(noon.getDate() + days);
    noon.setHours(12, 0, 0, 0);
    return live('pv_forecast', '3', { unit_of_measurement: 'kWh', hourly: [{ [name]: noon.toISOString(), power: 1 }] }).text;
  });
  for (const today of hours(0)) assert.match(today, /^Now: 3 kWh\. This sensor gives no values for tomorrow\./);
  for (const tomorrow of hours(1)) assert.equal(tomorrow, 'Now: 3 kWh');
});

test('the Sources tab speaks the language of the user', () => {
  const cfg = { solar_power: 'sensor.sun', battery_soc: 'sensor.soc' };
  const states = { 'sensor.sun': { state: '900', attributes: { unit_of_measurement: 'W' } }, 'sensor.soc': { state: '50', attributes: { unit_of_measurement: '%' } } };
  const shown = language => text(sources(cfg, { language, states, _modal: true }).render());
  // The same thing has the same name everywhere.
  assert.doesNotMatch(shown('nl') + shown('de'), /\b(Accu|Akku)/i);
  assert.match(shown('nl'), /^Gekozen Zonnepanelen, Batterij .*Aanpassen .*Lading van je batterij \(%\).*Nu: 900 W/);
  const english = new Set(shown('en').split(/(?<=[.?]) /).filter(sentence => sentence.length > 25));
  for (const language of LANGUAGES) {
    for (const sentence of english) assert.ok(!shown(language).includes(sentence), `${language}: ${sentence}`);
  }
  assert.match(text(sources().render()), /^Nothing chosen yet .*Choose sensors$/);
});

test('the Sources tab refuses a capacity that cannot be right', async () => {
  const setup = sources({}, { _modal: true, _form: { battery_capacity_kwh: 10000 } });
  await setup._save();
  assert.equal(setup._error, 'How much fits in it? (kWh): fill in a number from 0.5 to 500.');
  setup._dismissModal();
  assert.equal(setup._modal, true);
});

test('modes are recognised but never taken for their opposite', () => {
  const guess = (options, form = {}) => {
    const setup = card({ _form: { control_entity: 'select.x', ...form } }, { states: { 'select.x': { state: '', attributes: { options } } } });
    setup._suggestModes();
    const { self_use_option, charge_option, idle_option, discharge_option } = setup._form;
    return [self_use_option, charge_option, idle_option, discharge_option];
  };
  assert.deepEqual(guess(['Self-use', 'Force charge', 'Force discharge', 'Standby', 'Backup']), ['Self-use', 'Force charge', 'Standby', 'Force discharge']);
  assert.deepEqual(guess(['Eigen verbruik', 'Opladen', 'Ontladen', 'Rust']), ['Eigen verbruik', 'Opladen', 'Rust', 'Ontladen']);
  assert.deepEqual(guess(['Eigenverbrauch', 'Laden', 'Entladen', 'Bereitschaft']), ['Eigenverbrauch', 'Laden', 'Bereitschaft', 'Entladen']);
  assert.deepEqual(guess(['Autoconsommation', 'Charger', 'Décharger', 'Veille']), ['Autoconsommation', 'Charger', 'Veille', 'Décharger']);
  assert.deepEqual(guess(['Autoconsumo', 'Cargar', 'Descargar', 'Reposo']), ['Autoconsumo', 'Cargar', 'Reposo', 'Descargar']);
  // Two that fit are no guess, and a choice of the user stays.
  assert.deepEqual(guess(['Charge PV', 'Charge grid', 'Time of use']), [undefined, undefined, undefined, undefined]);
  assert.equal(guess(['Self-use', 'Force charge', 'Fast mode'], { charge_option: 'Fast mode' })[1], 'Fast mode');
});

test('closing by accident does not throw away what was filled in', () => {
  const dialog = card({ _modal: true, _form: { reserve_soc: 15 }, _opened: JSON.stringify({ reserve_soc: 15 }) });
  dialog._form = { reserve_soc: 20 };
  dialog._dismissModal();
  assert.equal(dialog._modal, true);
  dialog._form = { reserve_soc: 15 };
  dialog._dismissModal();
  assert.equal(dialog._modal, false);
});

test('the card of a battery that is set up stays without new prices', () => {
  assert.match(page, /if \(!this\._pricesOk && !this\._cfg\.enabled\) \{\s*return html/);
  assert.match(page, /if \(this\._pricesOk \|\| this\._cfg\.enabled\) \{\s*const \[sources, plan\]/);
  const shown = text(card({ _plan: ready(CHEAP_NOW), _pricesOk: false, _accountStatus: 'error' }).render());
  assert.match(shown, /Charge from the grid.*last known prices/);
  const note = (status, ok = false) => method('_priceNote', {
    _pricesOk: ok, _accountStatus: status, _accountMessage: method('_accountMessage', { _accountStatus: status }),
  })();
  assert.equal(note('ok', true), '');
  // Right after a start nothing is known yet, and that is no problem.
  assert.equal(note('connecting'), '');
  assert.match(note('error'), /last known prices/);
  assert.match(note('unauthorized'), /API key is invalid/);
  for (const status of ['error', 'unauthorized', 'no_contract', 'unconfigured']) assert.ok(translated(note(status)), status);
});

test('only a number in W or kW can follow the house', () => {
  const blocked = (unit, config = {}) => method('_unitBlocksFollowing', {
    hass: { states: { 'number.x': { attributes: { unit_of_measurement: unit } } } },
  })({ control_kind: 'number', control_entity: 'number.x', ...config });
  assert.deepEqual(['W', 'kW', 'kw', undefined, '%', 'A'].map(unit => blocked(unit)), [false, false, false, false, true, true]);
  // Full power or nothing also matters to someone who does not follow.
  assert.equal(blocked('%', { follow_house: false }), true);
  assert.equal(blocked('%', { control_kind: 'select' }), false);
  assert.ok(translated(parts.UNIT_NOTE));
  // The card and the settings both say so.
  const percent = { states: { 'number.x': { state: '0', attributes: { unit_of_measurement: '%' } } } };
  const cfg = { enabled: true, execution_mode: 'automatic', control_kind: 'number', control_entity: 'number.x' };
  assert.ok(text(card({ _cfg: cfg, _plan: ready(CHEAP_NOW) }, percent).render()).includes(parts.UNIT_NOTE));
  const settings = text(card({ _modal: true, _form: cfg }, percent)._renderModal());
  assert.ok(settings.includes(parts.UNIT_NOTE));
  assert.doesNotMatch(settings, /The power changes every few seconds/);
});

test('a number in percent tells what it does when selling is off', () => {
  const [unit, noSale] = [parts.UNIT_NOTE, parts.UNIT_NO_SALE_NOTE];
  assert.ok(translated(noSale));
  const note = method('_unitNote', {});
  assert.equal(note({}), unit);
  assert.equal(note({ allow_grid_discharge: true }), unit);
  assert.equal(note({ allow_grid_discharge: false }), `${unit} ${noSale}`);
});

test('every reason of the safety guard is translated the way the card shows it', () => {
  // The sentences of one Python function; adjacent strings are one sentence.
  const sentences = (file, name) => {
    const body = python(file).split(`\ndef ${name}(`)[1].split('\ndef ')[0].replace(/"""[^]*?"""/g, '');
    return [...body.matchAll(/(?:"[^"\n]*"\s*)+/g)]
      .map(match => [...match[0].matchAll(/"([^"]*)"/g)].map(part => part[1]).join(''))
      .filter(text => /^[A-Z].* /.test(text));
  };
  const guard = [...sentences('energy_guard.py', 'evaluate_battery_guard'), ...sentences('energy_intelligence.py', 'guard_battery_power')];
  for (const part of ['main fuse, so selling waits', 'main fuse, so charging waits', 'room left on your main fuse', 'just started', 'take from the grid', 'send to the grid', 'so the battery waits', 'no grid limit applies', 'enough room']) {
    assert.ok(guard.some(text => text.includes(part)), part);
  }
  for (const language of LANGUAGES) {
    const shown = method('_translatedReason', { hass: { language } });
    for (const reason of guard) {
      for (const half of reason.split('; ')) assert.notEqual(shown(half), half, `${language}: ${half}`);
      const together = shown(`Keeping the energy in the battery is the cheapest choice now Safety guard: ${reason}`);
      for (const half of reason.split('; ')) assert.ok(!together.includes(half), `${language}: ${together}`);
    }
    // The grid limit and the main fuse can both be the reason.
    const both = shown('The battery stays below the most you want to take from the grid; There is too little room left on your main fuse');
    assert.doesNotMatch(both, /The battery|main fuse/);
  }
});

test('the card only invites to follow when that is possible', () => {
  const invites = (config, automatic = true, blocked = false) => method('_invitesToFollow', {
    _cfg: config, _unitBlocksFollowing: () => blocked,
  })(automatic);
  assert.equal(invites({ control_kind: 'number' }), true);
  assert.equal(invites({ control_kind: 'number', follow_house: true }), false);
  // Another note already says that this number cannot follow.
  assert.equal(invites({ control_kind: 'number' }, true, true), false);
  assert.equal(invites({ control_kind: 'select' }), true);
  assert.equal(invites({ control_kind: 'select', self_use_option: 'Self-use' }), false);
  assert.equal(invites({ control_kind: 'switch' }), false);
  // Advice alone can follow with every kind of control.
  assert.equal(invites({ control_kind: 'switch' }, false), true);
});

test('the card tells when the battery takes more than was filled in', () => {
  const note = (seen_charge_power, language = 'en', cfg = {}) =>
    method('_seenPowerNote', { hass: { language }, _plan: { seen_charge_power }, _cfg: { charge_power: 2500, ...cfg } })();
  assert.match(note(5000), /charged with 5000 W, but 2500 W is filled in/);
  for (const language of LANGUAGES) assert.match(note(5000, language), /5000 W.*2500 W.*5000 W/);
  // A few watts more is normal, and without the guard no fuse is checked.
  assert.equal(note(2512), '');
  assert.equal(note(2625), '');
  assert.notEqual(note(2700), '');
  assert.equal(note(5000, 'en', { grid_guard_enabled: false }), '');
  assert.equal(note(undefined), '');
  assert.equal(note(null), '');
  assert.match(text(card({ _plan: ready(CHEAP_NOW, { seen_charge_power: 5000 }) }).render()), /charged with 5000 W/);
});

test('the card tells why your own use does not count', () => {
  const note = (plan, cfg = {}) => method('_historyNote', { _plan: plan, _cfg: cfg })();
  assert.match(note({ history_issue: 'battery_without_sensor', load_source: 'typical' }), /power of your battery is not measured/);
  assert.match(note({ history_issue: 'solar_without_sensor', load_source: 'learned' }), /solar energy that is not measured/);
  for (const issue of ['battery_without_sensor', 'solar_without_sensor']) {
    assert.ok(python('load_history.py').includes(`"${issue}"`));
    assert.ok(translated(note({ history_issue: issue })), issue);
  }
  assert.match(note({ load_source: 'typical' }, { learning_enabled: true, learning_use_for_planning: true }), /gets better by itself/);
  assert.match(note({ load_source: 'typical' }, { learning_enabled: true }), /Turn on Use what was learned in the plan/);
  assert.equal(note({ load_source: 'learned' }), '');
});

test('only states in which nothing is wrong go without a warning sign', () => {
  const tone = status => card({ _plan: ready(CHEAP_NOW), _follow: { status } })._notices(true).at(0).tone;
  for (const status of ['checking', 'unverified', 'fuse_unknown', 'paused_for_reserve']) assert.equal(tone(status), 'info', status);
  for (const status of ['charge_unknown', 'reversed', 'failed', 'fuse_unavailable']) assert.equal(tone(status), 'warn', status);
});

test('live battery power is refreshed while the card is open and stops with it', () => {
  assert.match(page, /window\.setInterval\(\(\) => this\._tick\(\), 5000\)/);
  assert.match(page, /disconnectedCallback\(\): void \{\s*window\.clearInterval\(this\._timer\)/);
  const read = [];
  const open = card({ _follow: { active: true }, _load: () => read.push('all'), _loadPlan: () => read.push('plan') });
  globalThis.document = { hidden: false };
  try {
    for (let tick = 0; tick < 12; tick += 1) open._tick();
    assert.deepEqual(read, [...Array(11).fill('plan'), 'all']);
    // Not while a dialog is open, the page is hidden or nothing follows.
    open._modal = true; open._tick(); open._modal = false;
    globalThis.document.hidden = true; open._tick(); globalThis.document.hidden = false;
    open._follow = {}; open._tick();
    assert.equal(read.length, 12);
  } finally {
    delete globalThis.document;
  }
});

test('the power limit of an unchecked battery is the one the texts name', () => {
  const limit = Number(python('battery_follow.py').match(/^UNVERIFIED_W = ([\d.]+)/m)[1]);
  assert.match(page, new RegExp(`it does no more than ${limit} W`));
});

test('another way of working keeps the choice to follow the house', () => {
  const change = (cfg, to) => {
    const setup = card({ _cfg: cfg, _form: { ...cfg } });
    setup._setExecutionMode(to);
    return setup._form;
  };
  for (const follow_house of [true, false]) {
    const cfg = { ...card()._cfg, execution_mode: 'advice', control_kind: 'number', control_entity: 'number.x', follow_house };
    assert.deepEqual(['shadow', 'automatic'].map(mode => change(cfg, mode).follow_house), [follow_house, follow_house]);
    assert.equal(change(cfg, 'automatic').automatic_control, true);
    // The window says what the choice means.
    const shown = text(card({ _modal: true, _form: change(cfg, 'automatic') })._renderModal());
    assert.match(shown, follow_house ? /The power changes every few seconds.*frequent changes/ : /With this off, your battery only charges and supplies at a fixed power/);
  }
});

test('an older automation is reported, also before the battery is set up', () => {
  const states = { 'automation.old': { state: 'on', attributes: { friendly_name: 'Night charge', id: 'x_battery_charge_cheap_hold_peak_1' } } };
  assert.match(text(card({ _plan: ready(CHEAP_NOW) }, { states }).render()), /older automation also controls your battery: Night charge.* Remove/);
  const fresh = text(card({ _cfg: {} }, { states }).render());
  assert.match(fresh, /Night charge/);
  assert.doesNotMatch(fresh, /can now also follow/);
});

test('a sensor without a reading is named', () => {
  const shown = text(card({ _plan: ready(CHEAP_NOW) }, { states: { 'sensor.soc': { state: 'unavailable', attributes: { friendly_name: 'Battery level' } } } }).render());
  assert.match(shown, /No reading now: Battery level\./);
  // Other sensors are optional, so the plan itself stays in view.
  assert.match(shown, /The plan for now Charge from the grid/);
});
