import { LitElement, html, css, nothing } from 'lit';
import { property, state } from 'lit/decorators.js';
import type { HomeAssistant } from '../types';
import { panelText } from '../utils/panel-translations';

// Energy sources (smart-energy). Our P1 meter only sees the grid connection
// point, so it cannot see solar production or what a home battery charges and
// discharges. Here the user maps their own HA entities for those (they already
// have the hardware in HA), which lets us compute true PV surplus and gate the
// battery on a real state-of-charge. Read-only: we never touch the HA Energy
// Dashboard preferences.

interface EnergySources {
  solar_power?: string;
  solar_invert?: boolean;
  battery_power?: string;
  battery_invert?: boolean;
  battery_soc?: string;
  battery_capacity_kwh?: number | null;
  battery_capacity_entity?: string;
  pv_forecast?: string;
}

const dom = (e: string): string => e.split('.')[0];
type EntityKind = 'power' | 'battery' | 'energy';
// Where solar forecasts keep their values per hour.
const HOURLY = ['hourly', 'forecast', 'detailedHourly'];

export class EnergySourcesCard extends LitElement {
  @property({ attribute: false }) public hass!: HomeAssistant;

  @state() private _loaded = false;
  @state() private _cfg: EnergySources = {};
  @state() private _modal = false;
  @state() private _busy = false;
  @state() private _error = '';
  @state() private _form: EnergySources = {};

  static styles = css`
    :host { display: block; --shs-primary: #4361ee; margin-top: 16px; }
    .card { background: var(--card-background-color); border: 1px solid var(--divider-color); border-radius: 12px; padding: 14px; }
    .row { display: flex; align-items: center; gap: 12px; }
    .row-icon { width: 38px; height: 38px; border-radius: 9px; display: flex; align-items: center; justify-content: center; background: rgba(234,179,8,.14); color: #eab308; flex-shrink: 0; }
    .row-main { flex: 1; min-width: 0; }
    .row-title { font-size: 14px; font-weight: 600; color: var(--primary-text-color); }
    .row-meta { font-size: 13px; line-height: 1.45; color: var(--secondary-text-color); margin-top: 2px; }
    .btn { display: inline-flex; align-items: center; gap: 6px; padding: 8px 14px; border: none; border-radius: 8px; background: var(--shs-primary); color: #fff; font-size: 13px; font-weight: 600; font-family: inherit; cursor: pointer; }
    .btn.ghost { background: transparent; border: 1px solid var(--divider-color); color: var(--primary-text-color); }
    .btn ha-icon { --mdc-icon-size: 15px; }
    .warn { background: rgba(239,68,68,.1); border: 1px solid rgba(239,68,68,.3); border-radius: 10px; padding: 12px 14px; margin: 8px 0; font-size: 13px; color: var(--primary-text-color); }

    .modal-backdrop { position: fixed; inset: 0; background: rgba(0,0,0,.55); display: flex; align-items: center; justify-content: center; z-index: 999; padding: 20px; }
    .modal { width: 100%; max-width: 480px; max-height: 90vh; overflow-y: auto; background: var(--card-background-color); border: 1px solid var(--divider-color); border-radius: 16px; box-shadow: 0 20px 60px rgba(0,0,0,.4); }
    .modal-head { display: flex; align-items: center; gap: 12px; padding: 18px 20px; border-bottom: 1px solid var(--divider-color); position: sticky; top: 0; background: var(--card-background-color); }
    .modal-title { font-size: 16px; font-weight: 700; color: var(--primary-text-color); }
    .modal-x { margin-left: auto; background: none; border: none; color: var(--secondary-text-color); cursor: pointer; padding: 10px; display: flex; }
    .modal-body { padding: 18px 20px; }
    .section { font-size: 15px; font-weight: 700; color: var(--primary-text-color); margin: 22px 0 10px; }
    .section:first-child { margin-top: 0; }
    .field { margin-bottom: 14px; }
    label.f { display: block; font-size: 13px; font-weight: 600; color: var(--primary-text-color); margin: 0 0 6px; }
    .field .help { font-size: 12.5px; color: var(--secondary-text-color); margin-top: 5px; line-height: 1.45; }
    .live { font-size: 12.5px; font-weight: 600; margin-top: 5px; line-height: 1.45; color: var(--primary-text-color); }
    .live.dead { color: var(--error-color, #c62828); }
    ha-entity-picker { display: block; width: 100%; --mdc-theme-primary: var(--shs-primary); }
    input[type="number"] { width: 100%; box-sizing: border-box; padding: 9px 12px; border: 1px solid var(--divider-color); border-radius: 8px; background: var(--secondary-background-color); color: var(--primary-text-color); font-size: 14px; font-family: inherit; }
    input:focus { outline: none; border-color: var(--shs-primary); }
    .check { display: flex; align-items: center; gap: 8px; min-height: 32px; font-size: 13px; color: var(--primary-text-color); margin-top: 4px; cursor: pointer; }
    .check input { width: auto; }
    .two { display: flex; gap: 10px; }
    .two > div { flex: 1; }
    .modal-foot { display: flex; justify-content: space-between; gap: 10px; padding: 16px 20px; border-top: 1px solid var(--divider-color); position: sticky; bottom: 0; background: var(--card-background-color); }
    .modal-foot .right { display: flex; gap: 10px; }
  `;

  connectedCallback(): void {
    super.connectedCallback();
    this._load();
  }

  private async _load(): Promise<void> {
    if (!this.hass) return;
    try {
      const res = await this.hass.callWS<{ sources: EnergySources }>({ type: 'smarthomeshop/energy_sources' });
      this._cfg = res.sources || {};
    } catch (err) { console.error('energy-sources: load failed', err); }
    this._loaded = true;
  }

  private _matchesKind(entity: string | { entity_id?: string }, kind: EntityKind): boolean {
    const entityId = typeof entity === 'string' ? entity : entity.entity_id || '';
    if (dom(entityId) !== 'sensor') return false;
    const st = this.hass.states?.[entityId];
    if (!st) return false;
    const dc = st.attributes?.device_class;
    const unit = String(st.attributes?.unit_of_measurement || '');
    if (kind === 'power') return dc === 'power' || /^k?W$/i.test(unit);
    if (kind === 'battery') return dc === 'battery' || unit === '%';
    return dc === 'energy' || /^(?:Wh|kWh|MWh)$/i.test(unit);
  }

  private _capacityKwh(entityId?: string): { value: number; text: string } | null {
    if (!entityId) return null;
    const state = this.hass.states?.[entityId];
    if (!state || state.state === 'unknown' || state.state === 'unavailable') return null;

    const raw = Number(state.state);
    if (!Number.isFinite(raw)) return null;

    const unit = String(state.attributes?.unit_of_measurement || '').trim().toLowerCase();
    let value: number;
    if (unit === 'wh') value = raw / 1000;
    else if (unit === 'kwh') value = raw;
    else if (unit === 'mwh') value = raw * 1000;
    else return null;

    return {
      value,
      text: `${value.toLocaleString(this.hass.language || undefined, { maximumFractionDigits: 2 })} kWh`,
    };
  }

  // What the chosen sensor says now, so a wrong choice shows right away.
  private _liveValue(key: keyof EnergySources, entityId?: string, invert = false): { text: string; dead: boolean } | null {
    if (!entityId) return null;
    const st = this.hass.states[entityId];
    if (!st || st.state === 'unavailable' || st.state === 'unknown') return { text: panelText(this.hass, 'No reading now'), dead: true };
    if (key === 'pv_forecast' && !HOURLY.some(name => Array.isArray(st.attributes?.[name]))) {
      return { text: panelText(this.hass, 'This sensor gives no value per hour, so the plan cannot use it. Choose another one or leave this empty.'), dead: true };
    }
    const n = Number(st.state) * (invert ? -1 : 1);
    const unit = String(st.attributes?.unit_of_measurement || '');
    if (key === 'battery_power' && Number.isFinite(n)) {
      const power = Math.round(Math.abs(unit.toLowerCase() === 'kw' ? n * 1000 : n));
      if (power < 30) return { text: panelText(this.hass, 'Rests now'), dead: false };
      return { text: panelText(this.hass, n > 0 ? 'Supplies {power} W now' : 'Charges with {power} W now', { power }), dead: false };
    }
    const value = Number.isFinite(n) ? n.toLocaleString(this.hass.language || undefined, { maximumFractionDigits: 2, useGrouping: false }) : st.state;
    const text = panelText(this.hass, 'Now: {value}', { value: `${value} ${unit}`.trim() });
    return { text: key === 'pv_forecast' && !this._knowsTomorrow(st) ? `${text}. ${panelText(this.hass, 'This sensor gives no values for tomorrow. For that day the plan uses the forecast of your SmartHomeShop.io account, if your solar panels are in it.')}` : text, dead: false };
  }

  // Some forecasts have one sensor for today and another one for tomorrow.
  private _knowsTomorrow(state: { attributes?: Record<string, unknown> }): boolean {
    const midnight = new Date();
    midnight.setHours(24, 0, 0, 0);
    return HOURLY.some(name => {
      const hours = state.attributes?.[name];
      return Array.isArray(hours) && hours.some(hour => new Date(hour?.datetime || hour?.period_start || hour?.start || hour?.time).getTime() >= midnight.getTime());
    });
  }

  private _set<K extends keyof EnergySources>(key: K, value: EnergySources[K]): void {
    this._form = { ...this._form, [key]: value };
  }

  private _openModal(): void {
    this._error = '';
    this._form = { ...this._cfg };
    this._modal = true;
  }

  // A click next to the window must not throw away what was chosen.
  private _dismissModal(): void {
    if (JSON.stringify(this._form) === JSON.stringify(this._cfg)) this._modal = false;
  }

  private async _save(): Promise<void> {
    if (this._busy) return;
    const capacity = this._form.battery_capacity_kwh;
    if (capacity != null && !(capacity >= 0.5 && capacity <= 500)) {
      this._error = panelText(this.hass, '{field}: fill in a number from {min} to {max}.', { field: panelText(this.hass, 'How much fits in it? (kWh)'), min: 0.5, max: 500 });
      return;
    }
    if (!this.hass.user?.is_admin) { this._error = panelText(this.hass, 'Administrator required.'); return; }
    this._busy = true; this._error = '';
    try {
      // Send only the fields this card owns. The P1 meter choice lives in
      // the same store slot but is written by the Energy settings dialog;
      // passing a stale copy of it here would silently revert that pick.
      const { p1_device: _theirs, ...ownFields } = this._form as Record<string, unknown>;
      await this.hass.callWS({ type: 'smarthomeshop/energy_sources/set', config: ownFields });
      this._cfg = { ...this._form };
      this._modal = false;
      // Let sibling cards (battery prefill) pick up the change.
      this.dispatchEvent(new CustomEvent('shs-energy-sources-changed', { bubbles: true, composed: true }));
    } catch (err: any) {
      console.error('energy-sources: save failed', err);
      this._error = `${panelText(this.hass, 'Saving did not work. Try it again.')} ${err?.message || ''}`.trim();
    }
    this._busy = false;
  }

  private _summary(): string {
    const c = this._cfg;
    const bits: string[] = [];
    if (c.solar_power) bits.push('Solar panels');
    if (c.battery_power || c.battery_soc) bits.push('Battery');
    if (c.pv_forecast) bits.push('Solar forecast');
    return bits.map(bit => panelText(this.hass, bit)).join(', ');
  }

  private _hasDead(): boolean {
    return (['solar_power', 'battery_power', 'battery_soc', 'pv_forecast'] as const)
      .some(key => this._liveValue(key, this._cfg[key])?.dead);
  }

  private _picker(label: string, key: keyof EnergySources, kind: EntityKind, invertKey?: keyof EnergySources, help?: string) {
    const val = this._form[key] as string | undefined;
    const live = this._liveValue(key, val, invertKey ? !!this._form[invertKey] : false);
    return html`
      <div class="field" role="group" aria-label=${panelText(this.hass, label)}>
        <label class="f">${panelText(this.hass, label)}</label>
        <ha-entity-picker
          .hass=${this.hass}
          .value=${val || ''}
          .includeDomains=${['sensor']}
          .entityFilter=${(entity: string | { entity_id?: string }) => this._matchesKind(entity, kind)}
          .allowCustomEntity=${false}
          @value-changed=${(e: CustomEvent<{ value?: string }>) => this._set(key, (e.detail?.value || '') as any)}
        ></ha-entity-picker>
        ${help ? html`<div class="help">${panelText(this.hass, help)}</div>` : nothing}
        ${live ? html`<div class="live ${live.dead ? 'dead' : 'ok'}">${live.text}</div>` : nothing}
        ${invertKey && val ? html`
          <label class="check">
            <input type="checkbox" ?checked=${!!this._form[invertKey]}
              @change=${(e: Event) => this._set(invertKey, (e.target as HTMLInputElement).checked as any)} />
            ${panelText(this.hass, 'Read the sensor the other way around')}
          </label>` : nothing}
      </div>`;
  }

  private _renderModal() {
    if (!this._modal) return nothing;
    return html`
      <div class="modal-backdrop" @click=${this._dismissModal} @keydown=${(e: KeyboardEvent) => { if (e.key === 'Escape') this._dismissModal(); }}>
        <div class="modal" role="dialog" aria-modal="true" aria-labelledby="sources-dialog-title" @click=${(e: Event) => e.stopPropagation()}>
          <div class="modal-head">
            <div class="row-icon"><ha-icon icon="mdi:solar-power-variant"></ha-icon></div>
            <div class="modal-title" id="sources-dialog-title">${panelText(this.hass, 'Solar panels and battery')}</div>
            <button class="modal-x" title=${panelText(this.hass, 'Close')} aria-label=${panelText(this.hass, 'Close')} @click=${() => { this._modal = false; }}><ha-icon icon="mdi:close"></ha-icon></button>
          </div>
          <div class="modal-body">
            <div class="section">${panelText(this.hass, 'Battery')}</div>
            ${this._picker('Battery level (%)', 'battery_soc', 'battery', undefined,
              'How full your battery is.')}
            ${this._picker('Power of your battery (W)', 'battery_power', 'power', 'battery_invert',
              'Below this field you see what your battery does now, according to this sensor. Is it the other way around in reality? Then turn on Read the sensor the other way around.')}
            ${this._picker('Sensor with how much fits in your battery (optional)', 'battery_capacity_entity', 'energy', undefined,
              'Only if your battery has such a sensor. Otherwise fill in the number below.')}
            ${this._form.battery_capacity_entity && !this._capacityKwh(this._form.battery_capacity_entity)
              ? html`<div class="live dead">${panelText(this.hass, 'This sensor gives no number in kWh now, so the number below is used.')}</div>` : nothing}
            <div class="field">
              <label class="f" for="battery-capacity">${panelText(this.hass, 'How much fits in it? (kWh)')}</label>
              <input id="battery-capacity" type="number" min="0.5" max="500" step="0.1"
                .value=${this._form.battery_capacity_kwh != null ? String(this._form.battery_capacity_kwh) : ''}
                @input=${(e: Event) => {
                  const { value } = e.target as HTMLInputElement;
                  this._set('battery_capacity_kwh', value === '' ? null : Number(value));
                }} />
              <div class="help">${panelText(this.hass, 'You find this in the app or the manual of your battery, as usable capacity.')}</div>
            </div>

            <div class="section">${panelText(this.hass, 'Solar panels')}</div>
            ${this._picker('Power of your solar panels (W)', 'solar_power', 'power', 'solar_invert',
              'What your solar panels produce now. With this, the plan learns how much your house uses itself.')}
            ${this._picker('Solar forecast (optional)', 'pv_forecast', 'energy', undefined,
              'Leave this empty if your SmartHomeShop.io account knows your solar panels: that forecast is used by itself. Another sensor only helps when it has a value per hour.')}

            ${this._error ? html`<div class="warn" role="alert">${this._error}</div>` : nothing}
          </div>
          <div class="modal-foot">
            <span></span>
            <div class="right">
              <button class="btn ghost" @click=${() => { this._modal = false; }}>${panelText(this.hass, 'Cancel')}</button>
              <button class="btn" ?disabled=${this._busy} @click=${this._save}><ha-icon icon="mdi:check"></ha-icon> ${panelText(this.hass, this._busy ? 'Saving...' : 'Save')}</button>
            </div>
          </div>
        </div>
      </div>`;
  }

  protected render() {
    if (!this._loaded) return nothing;
    const isAdmin = !!this.hass.user?.is_admin;
    const configured = !!(this._cfg.solar_power || this._cfg.battery_power || this._cfg.battery_soc || this._cfg.pv_forecast);
    return html`
      <div class="card">
        <div class="row">
          <div class="row-icon"><ha-icon icon="mdi:solar-power-variant"></ha-icon></div>
          <div class="row-main">
            <div class="row-title">${panelText(this.hass, configured ? (this._hasDead() ? 'One of these sensors cannot be used now' : 'Chosen') : 'Nothing chosen yet')}</div>
            <div class="row-meta">${configured ? this._summary() : panelText(this.hass, 'You find these sensors in Home Assistant, at your inverter and your battery.')}</div>
          </div>
          ${isAdmin ? html`<button class="btn ${configured ? 'ghost' : ''}" @click=${this._openModal}>
            <ha-icon icon=${configured ? 'mdi:cog-outline' : 'mdi:plus'}></ha-icon> ${panelText(this.hass, configured ? 'Change' : 'Choose sensors')}
          </button>` : nothing}
        </div>
      </div>
      ${this._renderModal()}
    `;
  }
}

if (!customElements.get('shs-energy-sources')) {
  customElements.define('shs-energy-sources', EnergySourcesCard);
}

declare global {
  interface HTMLElementTagNameMap {
    'shs-energy-sources': EnergySourcesCard;
  }
}
