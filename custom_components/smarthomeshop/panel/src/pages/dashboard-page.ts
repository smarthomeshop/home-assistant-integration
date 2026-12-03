import { LitElement, html, css, nothing } from 'lit';
import { property, state } from 'lit/decorators.js';
import type { HomeAssistant, SmartHomeShopDevice, DeviceEntity } from '../types';
import { panelText } from '../utils/panel-translations';
import {
  chooseInitialDeviceFilter,
  filterAndSortDevices,
  summarizeDevices,
  type DeviceFilter,
} from '../utils/device-overview';
import { volumeToLiters } from '../utils/water-units';
import './settings-page';
import './automations-page';
import '../components/ha-energy-sync';
import '../components/device-radar-view';
import '../components/air-advice';

interface DeviceWithEntities extends SmartHomeShopDevice {
  entities?: DeviceEntity[];
}

type DeviceRemovalMode = 'hide' | 'unlink' | 'full';

interface DeviceRemovalResult {
  ok: boolean;
  mode: DeviceRemovalMode;
  removed_smarthomeshop: boolean;
  removed_esphome: boolean;
  require_restart: boolean;
  hidden?: boolean;
}

interface ProductConfig {
  asset?: string;
  icon: string;
  category: string;
  color: string;
}

const PRODUCT_ICON_BASE = '/smarthomeshop_files/product-icons';

// Official SmartHomeShop product artwork with an MDI fallback for unknown products.
const PRODUCT_CONFIG: Record<string, ProductConfig> = {
  ultimatesensor: { asset: `${PRODUCT_ICON_BASE}/icon-ultimatesensor.svg`, icon: 'mdi:radar', category: 'sensor', color: '#4361ee' },
  ultimatesensor_mini: { asset: `${PRODUCT_ICON_BASE}/icon-ultimatesensor-mini.svg`, icon: 'mdi:radar', category: 'sensor', color: '#4361ee' },
  waterp1meterkit: { asset: `${PRODUCT_ICON_BASE}/icon-waterp1meterkit.svg`, icon: 'mdi:water-pump', category: 'water', color: '#0096c7' },
  watermeterkit: { asset: `${PRODUCT_ICON_BASE}/icon-watermeterkit.svg`, icon: 'mdi:water-circle', category: 'water', color: '#0096c7' },
  waterflowkit: { asset: `${PRODUCT_ICON_BASE}/icon-waterflowkit.svg`, icon: 'mdi:waves', category: 'water', color: '#0096c7' },
  p1meterkit: { asset: `${PRODUCT_ICON_BASE}/icon-p1meterkit.svg`, icon: 'mdi:flash', category: 'energy', color: '#f59e0b' },
  ceilsense: { asset: `${PRODUCT_ICON_BASE}/icon-ceilsense.svg`, icon: 'mdi:ceiling-light', category: 'sensor', color: '#7209b7' },
  wallsense: { icon: 'mdi:wall', category: 'sensor', color: '#4361ee' },
};

export class DashboardPage extends LitElement {
  @property({ attribute: false }) public hass!: HomeAssistant;
  @property() public selectedDeviceId?: string;
  @state() private _devices: DeviceWithEntities[] = [];
  @state() private _hiddenDevices: SmartHomeShopDevice[] = [];
  @state() private _loading = true;
  @state() private _refreshing = false;
  @state() private _loadError = '';
  @state() private _deviceQuery = '';
  @state() private _deviceFilter: DeviceFilter | null = null;
  @state() private _detailDevice: DeviceWithEntities | null = null;
  @state() private _insights: any | null = null;
  @state() private _insightsUnavailable = false;
  @state() private _showMeterForm = false;
  @state() private _meterInput = '';
  @state() private _detailTab: 'overview' | 'automations' | 'settings' = 'overview';
  @state() private _linking = false;
  @state() private _linkError = '';
  @state() private _removeDevice: DeviceWithEntities | null = null;
  @state() private _removeMode: DeviceRemovalMode = 'hide';
  @state() private _removeConfirm = '';
  @state() private _removeBusy = false;
  @state() private _removeError = '';
  @state() private _removalNotice = '';
  private _insightsTimer?: number;
  private _insightsRequestGeneration = 0;
  private _insightsRequest?: { deviceId: string; token: symbol };
  private _deviceLoadInFlight = false;

  static styles = css`
    :host {
      display: block;
      max-width: 1100px;
      margin: 0 auto;
      --shs-primary: #4361ee;
    }

    /* Section Headers */
    .section-header {
      display: flex;
      align-items: baseline;
      justify-content: space-between;
      gap: 12px;
      margin: 0 0 12px;
    }

    .section-title {
      font-size: 16px;
      font-weight: 600;
      color: var(--primary-text-color);
      margin: 0;
    }

    .section-count {
      font-size: 13px;
      font-weight: 400;
      color: var(--secondary-text-color);
      margin-left: 8px;
    }

    .shop-link {
      display: inline-flex;
      align-items: center;
      gap: 4px;
      font-size: 13px;
      color: var(--shs-primary);
      text-decoration: none;
    }

    .shop-link:hover {
      text-decoration: underline;
    }

    .shop-link ha-icon {
      --mdc-icon-size: 14px;
    }

    .device-toolbar {
      display: grid;
      grid-template-columns: minmax(220px, 1fr) auto;
      gap: 12px;
      margin-bottom: 14px;
      padding: 12px;
      border: 1px solid var(--divider-color);
      border-radius: var(--ha-card-border-radius, 12px);
      background: var(--card-background-color);
    }

    .device-search {
      position: relative;
      display: flex;
      align-items: center;
      min-width: 0;
    }

    .device-search ha-icon {
      position: absolute;
      left: 13px;
      color: var(--secondary-text-color);
      --mdc-icon-size: 19px;
      pointer-events: none;
    }

    .device-search input {
      width: 100%;
      min-height: 44px;
      box-sizing: border-box;
      padding: 9px 13px 9px 42px;
      border: 1px solid var(--divider-color);
      border-radius: 10px;
      background: var(--secondary-background-color);
      color: var(--primary-text-color);
      font: inherit;
      font-size: 14px;
    }

    .device-search input:focus-visible,
    .device-filter:focus-visible,
    .refresh-devices:focus-visible,
    .clear-filters:focus-visible {
      outline: 2px solid var(--shs-primary);
      outline-offset: 2px;
    }

    .refresh-devices {
      display: inline-flex;
      align-items: center;
      justify-content: center;
      gap: 7px;
      min-height: 44px;
      padding: 8px 13px;
      border: 1px solid var(--divider-color);
      border-radius: 10px;
      background: transparent;
      color: var(--primary-text-color);
      font: inherit;
      font-size: 13px;
      font-weight: 600;
      cursor: pointer;
    }

    .refresh-devices:hover { border-color: var(--shs-primary); }
    .refresh-devices:disabled { opacity: 0.55; cursor: wait; }
    .refresh-devices ha-icon { --mdc-icon-size: 18px; }

    .device-filter-row {
      grid-column: 1 / -1;
      display: flex;
      align-items: center;
      flex-wrap: wrap;
      gap: 8px;
    }

    .device-filter {
      display: inline-flex;
      align-items: center;
      gap: 7px;
      min-height: 40px;
      padding: 7px 12px;
      border: 1px solid var(--divider-color);
      border-radius: 10px;
      background: transparent;
      color: var(--secondary-text-color);
      font: inherit;
      font-size: 12.5px;
      font-weight: 600;
      cursor: pointer;
    }

    .device-filter:hover { color: var(--primary-text-color); border-color: var(--shs-primary); }
    .device-filter[aria-pressed='true'] {
      border-color: color-mix(in srgb, var(--shs-primary) 55%, var(--divider-color));
      background: color-mix(in srgb, var(--shs-primary) 9%, var(--card-background-color));
      color: var(--shs-primary);
    }

    .filter-count {
      min-width: 20px;
      padding: 1px 5px;
      border-radius: 999px;
      background: var(--secondary-background-color);
      color: inherit;
      text-align: center;
      font-variant-numeric: tabular-nums;
      font-size: 11px;
    }

    .filter-result {
      margin-left: auto;
      color: var(--secondary-text-color);
      font-size: 12px;
      font-variant-numeric: tabular-nums;
    }

    .active-first-note {
      display: flex;
      align-items: flex-start;
      gap: 8px;
      margin: -2px 0 14px;
      color: var(--secondary-text-color);
      font-size: 12.5px;
      line-height: 1.45;
    }

    .active-first-note ha-icon { --mdc-icon-size: 17px; color: var(--shs-primary); flex: 0 0 auto; }

    .load-warning {
      display: flex;
      align-items: center;
      gap: 10px;
      margin: 0 0 14px;
      padding: 11px 13px;
      border: 1px solid color-mix(in srgb, #f59e0b 28%, var(--divider-color));
      border-radius: 10px;
      background: color-mix(in srgb, #f59e0b 8%, var(--card-background-color));
      color: var(--primary-text-color);
      font-size: 12.5px;
      line-height: 1.45;
    }

    .load-warning > ha-icon { color: #d97706; --mdc-icon-size: 19px; flex: 0 0 auto; }
    .load-warning-copy { flex: 1; min-width: 0; }
    .load-warning-copy strong { display: block; font-weight: 650; }
    .load-warning-copy span { display: block; margin-top: 1px; color: var(--secondary-text-color); }
    .load-warning button {
      min-height: 36px;
      padding: 6px 11px;
      border: 1px solid var(--divider-color);
      border-radius: 8px;
      background: transparent;
      color: var(--primary-text-color);
      font: inherit;
      font-weight: 600;
      cursor: pointer;
    }
    .load-warning button:focus-visible { outline: 2px solid var(--shs-primary); outline-offset: 2px; }

    /* Device Grid */
    .devices-grid {
      display: grid;
      grid-template-columns: repeat(auto-fill, minmax(320px, 1fr));
      gap: 16px;
      margin-bottom: 32px;
    }

    /* Device Card */
    .device-card {
      position: relative;
      background: var(--card-background-color);
      border: 1px solid var(--divider-color);
      border-radius: var(--ha-card-border-radius, 12px);
      overflow: hidden;
      transition: border-color 160ms ease, box-shadow 160ms ease;
    }

    .device-open {
      position: absolute;
      inset: 0;
      z-index: 1;
      border: 0;
      border-radius: inherit;
      background: transparent;
      color: transparent;
      cursor: pointer;
    }

    .device-open:focus-visible {
      outline: 3px solid var(--shs-primary);
      outline-offset: -3px;
    }

    .device-card:hover,
    .device-card.selected {
      border-color: var(--shs-primary);
    }

    .device-card.selected {
      box-shadow: inset 0 0 0 1px var(--shs-primary);
    }

    .device-header {
      padding: 14px 62px 14px 16px;
      display: flex;
      align-items: center;
      gap: 12px;
    }

    .device-icon {
      width: 40px;
      height: 40px;
      border-radius: 8px;
      display: flex;
      align-items: center;
      justify-content: center;
      flex-shrink: 0;
    }

    .device-icon ha-icon {
      --mdc-icon-size: 22px;
    }

    .product-icon {
      display: block;
      width: 24px;
      height: 24px;
      background: currentColor;
      -webkit-mask: var(--product-icon) center / contain no-repeat;
      mask: var(--product-icon) center / contain no-repeat;
    }

    .device-info {
      flex: 1;
      min-width: 0;
    }

    .device-name {
      font-size: 15px;
      font-weight: 600;
      color: var(--primary-text-color);
      margin: 0 0 3px 0;
      white-space: nowrap;
      overflow: hidden;
      text-overflow: ellipsis;
    }

    .device-type {
      font-size: 12.5px;
      color: var(--secondary-text-color);
      display: flex;
      align-items: center;
      flex-wrap: wrap;
      gap: 8px;
    }

    .device-type-badge {
      padding: 2px 8px;
      border-radius: 4px;
      font-size: 10px;
      font-weight: 600;
      text-transform: uppercase;
      letter-spacing: 0.5px;
    }

    .device-type-badge.water {
      background: rgba(0, 150, 199, 0.12);
      color: #0096c7;
    }

    .device-type-badge.sensor {
      background: rgba(67, 97, 238, 0.12);
      color: #4361ee;
    }

    .device-type-badge.energy {
      background: rgba(247, 37, 133, 0.12);
      color: #f72585;
    }

    .device-type-badge.unlinked {
      background: var(--secondary-background-color);
      color: var(--secondary-text-color);
    }

    .device-remove {
      width: 40px;
      height: 40px;
      position: absolute;
      top: 9px;
      right: 8px;
      z-index: 2;
      display: grid;
      place-items: center;
      padding: 0;
      border: 1px solid transparent;
      border-radius: 9px;
      background: transparent;
      color: var(--secondary-text-color);
      cursor: pointer;
    }

    .device-remove:hover,
    .device-remove:focus-visible {
      border-color: color-mix(in srgb, var(--error-color, #ef4444) 28%, var(--divider-color));
      background: color-mix(in srgb, var(--error-color, #ef4444) 8%, transparent);
      color: var(--error-color, #ef4444);
      outline: none;
    }

    .device-remove ha-icon { --mdc-icon-size: 18px; }

    .online-dot {
      width: 7px;
      height: 7px;
      border-radius: 50%;
      background: #22c55e;
      flex-shrink: 0;
    }

    .offline-badge {
      padding: 2px 8px;
      border-radius: 4px;
      font-size: 10px;
      font-weight: 600;
      text-transform: uppercase;
      letter-spacing: 0.5px;
      background: rgba(239, 68, 68, 0.12);
      color: #ef4444;
    }

    .last-seen {
      font-size: 11.5px;
      color: var(--secondary-text-color);
      white-space: nowrap;
      overflow: hidden;
      text-overflow: ellipsis;
    }

    .device-card.offline .device-icon,
    .device-card.offline .sensor-grid {
      filter: grayscale(1);
      opacity: 0.55;
    }

    /* Sensor Data Grid */
    .sensor-grid {
      display: grid;
      grid-template-columns: repeat(3, 1fr);
      gap: 1px;
      background: var(--divider-color);
      border-top: 1px solid var(--divider-color);
    }

    .sensor-grid.combined {
      grid-template-columns: repeat(4, minmax(0, 1fr));
    }

    .sensor-item {
      background: var(--card-background-color);
      padding: 12px 8px;
      text-align: center;
    }

    .sensor-value {
      font-size: 16px;
      font-weight: 600;
      color: var(--primary-text-color);
      display: block;
    }

    .sensor-label {
      font-size: 10px;
      color: var(--secondary-text-color);
      text-transform: uppercase;
      letter-spacing: 1px;
      margin-top: 4px;
    }

    .sensor-icon {
      --mdc-icon-size: 16px;
      color: var(--secondary-text-color);
      margin-bottom: 4px;
    }

    .sensor-item.water-metric .sensor-icon,
    .sensor-item.humidity-metric .sensor-icon { color: #0096c7; }
    .sensor-item.energy-metric .sensor-icon,
    .sensor-item.temperature-metric .sensor-icon { color: #e58b0a; }
    .sensor-item.air-metric .sensor-icon { color: #16a06b; }
    .sensor-item.light-metric .sensor-icon { color: #d6a20d; }
    .sensor-item.presence-metric .sensor-icon { color: #7c5bd6; }
    .sensor-item.voltage-metric .sensor-icon { color: #4361ee; }


    /* Tools */
    .tools-list {
      background: var(--card-background-color);
      border: 1px solid var(--divider-color);
      border-radius: var(--ha-card-border-radius, 12px);
      overflow: hidden;
    }

    .tool-row {
      display: flex;
      align-items: center;
      gap: 14px;
      width: 100%;
      padding: 14px 16px;
      border: none;
      background: none;
      text-align: left;
      font-family: inherit;
      cursor: pointer;
    }

    .tool-row + .tool-row {
      border-top: 1px solid var(--divider-color);
    }

    .tool-row:hover {
      background: var(--secondary-background-color);
    }

    .tool-icon {
      display: flex;
      color: var(--shs-primary);
      --mdc-icon-size: 22px;
      flex-shrink: 0;
    }

    .tool-icon.energy {
      color: #e58b0a;
    }

    .tool-text {
      flex: 1;
      min-width: 0;
    }

    .tool-title {
      font-size: 14px;
      font-weight: 500;
      color: var(--primary-text-color);
      margin: 0 0 2px 0;
    }

    .tool-desc {
      font-size: 12.5px;
      color: var(--secondary-text-color);
      margin: 0;
    }

    .tool-chevron {
      color: var(--secondary-text-color);
      --mdc-icon-size: 20px;
    }

    /* Empty State */
    .empty-state {
      text-align: center;
      padding: 48px 24px;
      border: 1px dashed var(--divider-color);
      border-radius: var(--ha-card-border-radius, 12px);
      margin-bottom: 32px;
    }

    .empty-state ha-icon {
      --mdc-icon-size: 40px;
      color: var(--secondary-text-color);
      margin-bottom: 12px;
    }

    .empty-state h3 {
      font-size: 16px;
      color: var(--primary-text-color);
      margin: 0 0 8px 0;
    }

    .empty-state p {
      color: var(--secondary-text-color);
      margin: 0 auto;
      font-size: 13.5px;
      max-width: 460px;
      line-height: 1.5;
    }

    .empty-state.compact {
      padding: 32px 20px;
      margin-bottom: 32px;
    }

    .empty-state.error ha-icon { color: var(--error-color, #ef4444); }

    .clear-filters {
      min-height: 42px;
      margin-top: 16px;
      padding: 8px 14px;
      border: 1px solid var(--shs-primary);
      border-radius: 10px;
      background: transparent;
      color: var(--shs-primary);
      font: inherit;
      font-size: 13px;
      font-weight: 600;
      cursor: pointer;
    }

    /* Device detail */
    .detail-header { display: flex; align-items: center; gap: 12px; margin-bottom: 16px; }
    .back-btn { display: flex; align-items: center; gap: 6px; padding: 8px 12px; border: 1px solid var(--divider-color); border-radius: 10px; background: none; color: var(--primary-text-color); font-size: 13px; font-family: inherit; cursor: pointer; }
    .back-btn:hover { border-color: var(--shs-primary); }
    .detail-title { flex: 1; min-width: 0; }
    .detail-name { font-size: 17px; font-weight: 600; color: var(--primary-text-color); }
    .detail-sub { font-size: 12.5px; color: var(--secondary-text-color); }
    .chips-row { display: grid; grid-template-columns: repeat(auto-fit, minmax(130px, 1fr)); gap: 12px; margin-bottom: 16px; }
    .chip-card { background: var(--card-background-color); border: 1px solid var(--divider-color); border-radius: var(--ha-card-border-radius, 12px); padding: 12px 14px; }
    .chip-label { font-size: 11px; text-transform: uppercase; letter-spacing: 0.5px; color: var(--secondary-text-color); }
    .chip-value { margin-top: 4px; font-size: 20px; font-weight: 600; color: var(--primary-text-color); }
    .chip-value .unit { font-size: 12px; font-weight: 500; color: var(--secondary-text-color); }
    .chip-value.good { color: #22c55e; }
    .chip-value.warn { color: #f59e0b; }
    .chip-value.bad { color: #ef4444; }
    .insight-card { background: var(--card-background-color); border: 1px solid var(--divider-color); border-radius: var(--ha-card-border-radius, 12px); padding: 16px; margin-bottom: 16px; }
    .insight-title { display: flex; align-items: center; justify-content: space-between; font-size: 14px; font-weight: 600; color: var(--primary-text-color); margin-bottom: 12px; }
    .insight-badge { font-size: 11px; font-weight: 600; padding: 2px 10px; border-radius: 999px; }
    .meter-set-btn { display: inline-flex; align-items: center; gap: 4px; background: none; border: 1px solid var(--divider-color); border-radius: 999px; padding: 4px 12px; font-size: 12px; font-weight: 500; color: var(--shs-primary, #4361ee); cursor: pointer; }
    .meter-set-btn:hover { border-color: var(--shs-primary, #4361ee); }
    .meter-reading-value { font-size: 28px; font-weight: 700; color: var(--primary-text-color); font-variant-numeric: tabular-nums; }
    .meter-reading-value .unit { font-size: 14px; font-weight: 400; color: var(--secondary-text-color); }
    .meter-form { margin-top: 12px; padding-top: 12px; border-top: 1px solid var(--divider-color); }
    .meter-form-help { font-size: 12.5px; line-height: 1.5; color: var(--secondary-text-color); margin-bottom: 10px; }
    .meter-form-row { display: flex; align-items: center; gap: 8px; }
    .meter-form-row input { flex: 1; min-width: 0; background: var(--secondary-background-color); border: 1px solid var(--divider-color); border-radius: 8px; padding: 10px 12px; font-size: 15px; color: var(--primary-text-color); outline: none; }
    .meter-form-row input:focus { border-color: var(--shs-primary, #4361ee); }
    .meter-form-unit { font-size: 13px; color: var(--secondary-text-color); }
    .meter-form-save { background: var(--shs-primary, #4361ee); color: #fff; border: none; border-radius: 8px; padding: 10px 18px; font-size: 13px; font-weight: 600; cursor: pointer; }
    .meter-form-save:disabled { opacity: 0.4; cursor: not-allowed; }
    .insight-badge.ok { background: rgba(34, 197, 94, 0.12); color: #22c55e; }
    .insight-badge.alert { background: rgba(239, 68, 68, 0.12); color: #ef4444; }
    .score-row { display: flex; align-items: center; gap: 10px; margin-bottom: 8px; }
    .score-label { width: 130px; font-size: 12.5px; color: var(--secondary-text-color); }
    .score-track { flex: 1; height: 6px; border-radius: 3px; background: var(--divider-color); overflow: hidden; }
    .score-fill { height: 100%; border-radius: 3px; background: #22c55e; transition: width 0.4s ease; }
    .score-fill.warn { background: #f59e0b; }
    .score-fill.bad { background: #ef4444; }
    .score-value { width: 34px; text-align: right; font-size: 12px; font-weight: 600; color: var(--primary-text-color); }
    .spark-empty { font-size: 12.5px; color: var(--secondary-text-color); padding: 20px 0; text-align: center; }
    .chart-wrap { position: relative; }
    .chart-svg { width: 100%; height: 110px; display: block; }
    .chart-ylabel { position: absolute; right: 4px; font-size: 10px; color: var(--secondary-text-color); background: color-mix(in srgb, var(--card-background-color) 80%, transparent); padding: 0 4px; border-radius: 4px; pointer-events: none; }
    .chart-axis { display: flex; justify-content: space-between; font-size: 10.5px; color: var(--secondary-text-color); margin-top: 6px; }
    .section-heading { display: flex; align-items: center; gap: 8px; margin: 24px 0 12px; font-size: 12.5px; font-weight: 700; letter-spacing: 1px; text-transform: uppercase; color: var(--secondary-text-color); }
    .section-heading:first-of-type { margin-top: 0; }
    .section-heading ha-icon { --mdc-icon-size: 16px; }
    .section-heading::after { content: ''; flex: 1; height: 1px; background: var(--divider-color); }
    .leak-footnote { margin-top: 12px; padding-top: 10px; border-top: 1px solid var(--divider-color); font-size: 11.5px; color: var(--secondary-text-color); line-height: 1.45; }
    .session-row { display: flex; align-items: center; gap: 12px; padding: 9px 0; border-top: 1px solid var(--divider-color); font-size: 13px; }
    .session-row:first-of-type { border-top: none; }
    .session-row ha-icon { --mdc-icon-size: 18px; color: var(--shs-primary); }
    .session-name { flex: 1; color: var(--primary-text-color); text-transform: capitalize; }
    .session-meta { color: var(--secondary-text-color); font-size: 12.5px; }
    .detail-grid { display: grid; gap: 16px; grid-template-columns: 1fr; }
    @media (min-width: 900px) { .detail-grid { grid-template-columns: 1fr 1fr; } }
    .not-configured { border: 1px dashed var(--divider-color); border-radius: var(--ha-card-border-radius, 12px); padding: 16px; font-size: 13.5px; color: var(--secondary-text-color); margin-bottom: 16px; }
    .not-configured-row { display: flex; align-items: center; gap: 16px; flex-wrap: wrap; }
    .not-configured .designer-btn:disabled { opacity: 0.6; cursor: default; }
    .link-required {
      display: grid;
      grid-template-columns: auto minmax(0, 1fr) auto;
      align-items: center;
      gap: 16px;
      margin-bottom: 16px;
      padding: 16px;
      border: 1px solid color-mix(in srgb, var(--shs-primary, #4361ee) 28%, var(--divider-color));
      border-radius: var(--ha-card-border-radius, 12px);
      background: color-mix(in srgb, var(--shs-primary, #4361ee) 5%, var(--card-background-color));
    }
    .link-required-icon {
      display: grid;
      place-items: center;
      width: 40px;
      height: 40px;
      border-radius: 10px;
      background: color-mix(in srgb, var(--shs-primary, #4361ee) 12%, var(--card-background-color));
      color: var(--shs-primary, #4361ee);
    }
    .link-required-icon ha-icon { --mdc-icon-size: 21px; }
    .link-required-copy { min-width: 0; }
    .link-required-title { color: var(--primary-text-color); font-size: 14.5px; font-weight: 650; line-height: 1.35; }
    .link-required-text { margin-top: 3px; color: var(--secondary-text-color); font-size: 12.5px; line-height: 1.5; }
    .link-statuses { display: flex; flex-wrap: wrap; gap: 6px; margin-top: 9px; }
    .link-status {
      display: inline-flex;
      align-items: center;
      gap: 5px;
      padding: 3px 8px;
      border-radius: 999px;
      background: var(--secondary-background-color);
      color: var(--secondary-text-color);
      font-size: 11px;
      font-weight: 600;
    }
    .link-status.connected { background: color-mix(in srgb, #22c55e 11%, var(--card-background-color)); color: #15803d; }
    .link-status ha-icon { --mdc-icon-size: 13px; }
    .link-required .designer-btn { flex-shrink: 0; background: var(--shs-primary, #4361ee); color: white; }
    .link-required .designer-btn:hover { background: color-mix(in srgb, var(--shs-primary, #4361ee) 88%, black); }
    .link-required .designer-btn:disabled { opacity: 0.6; cursor: default; }
    .link-error { color: var(--error-color, #ef4444); font-size: 12.5px; margin-top: 10px; }
    .status-badge { font-size: 11px; font-weight: 600; padding: 2px 10px; border-radius: 999px; background: var(--secondary-background-color); color: var(--secondary-text-color); text-transform: capitalize; }
    .status-badge.ok { background: rgba(34, 197, 94, 0.12); color: #22c55e; }
    .status-badge.warn { background: rgba(245, 158, 11, 0.12); color: #f59e0b; }
    .status-badge.alert { background: rgba(239, 68, 68, 0.12); color: #ef4444; }
    .metric-row { display: flex; align-items: center; gap: 12px; padding: 9px 0; border-top: 1px solid var(--divider-color); font-size: 13px; }
    .metric-row:first-of-type { border-top: none; }
    .metric-label { flex: 1; color: var(--primary-text-color); }
    .metric-value { font-weight: 600; color: var(--primary-text-color); }
    .reco-row { display: flex; align-items: center; gap: 10px; padding: 8px 12px; border-radius: 8px; background: rgba(245, 158, 11, 0.08); color: #b45309; font-size: 13px; margin-bottom: 6px; }
    .reco-row ha-icon { --mdc-icon-size: 16px; color: #f59e0b; }
    .room-score-big { display: flex; align-items: baseline; gap: 10px; margin-bottom: 12px; }
    .room-score-num { font-size: 38px; font-weight: 700; line-height: 1; }
    .designer-btn { display: inline-flex; align-items: center; gap: 8px; padding: 10px 16px; border: 1px solid var(--shs-primary); border-radius: 10px; background: transparent; color: var(--shs-primary); font-size: 13px; font-weight: 600; font-family: inherit; cursor: pointer; }
    .designer-btn:hover { background: rgba(67, 97, 238, 0.08); }
    .detail-tabs { display: flex; gap: 4px; border-bottom: 1px solid var(--divider-color); margin-bottom: 16px; }
    .detail-tab { display: inline-flex; align-items: center; gap: 6px; padding: 10px 16px; border: none; border-bottom: 2px solid transparent; background: none; color: var(--secondary-text-color); font-size: 13.5px; font-weight: 500; font-family: inherit; cursor: pointer; margin-bottom: -1px; }
    .detail-tab ha-icon { --mdc-icon-size: 16px; }
    .detail-tab:hover { color: var(--primary-text-color); }
    .detail-tab.active { color: var(--shs-primary); border-bottom-color: var(--shs-primary); }
    .offline-detail-card { display: flex; align-items: center; gap: 14px; }
    .offline-detail-card ha-icon { --mdc-icon-size: 28px; color: var(--secondary-text-color); opacity: 0.6; flex-shrink: 0; margin-top: 2px; }
    .offline-detail-title { font-size: 14.5px; font-weight: 600; color: var(--primary-text-color); margin-bottom: 4px; }
    .offline-detail-sub { font-size: 13px; color: var(--secondary-text-color); line-height: 1.5; }

    /* Device removal: destructive choices stay explicit and isolated. */
    .removal-notice {
      display: flex;
      align-items: flex-start;
      gap: 10px;
      margin: 0 0 14px;
      padding: 11px 13px;
      border: 1px solid color-mix(in srgb, #22c55e 24%, var(--divider-color));
      border-radius: 10px;
      background: color-mix(in srgb, #22c55e 7%, var(--card-background-color));
      color: var(--primary-text-color);
      font-size: 13px;
      line-height: 1.45;
    }
    .removal-notice ha-icon { --mdc-icon-size: 18px; color: #16a06b; flex: 0 0 auto; margin-top: 1px; }
    .notice-copy { flex: 1; min-width: 0; overflow-wrap: anywhere; }
    .notice-close { display: grid; place-items: center; padding: 1px; border: 0; background: transparent; color: var(--secondary-text-color); cursor: pointer; }
    .notice-close ha-icon { --mdc-icon-size: 17px; color: inherit; }

    .hidden-devices {
      margin: -12px 0 32px;
      border: 1px solid var(--divider-color);
      border-radius: var(--ha-card-border-radius, 12px);
      background: var(--card-background-color);
      overflow: hidden;
    }
    .hidden-devices summary {
      display: flex;
      align-items: center;
      gap: 9px;
      padding: 12px 14px;
      color: var(--secondary-text-color);
      font-size: 13px;
      font-weight: 600;
      cursor: pointer;
      list-style: none;
    }
    .hidden-devices summary::-webkit-details-marker { display: none; }
    .hidden-devices summary ha-icon { --mdc-icon-size: 18px; }
    .hidden-device-row {
      display: flex;
      align-items: center;
      gap: 12px;
      padding: 12px 14px;
      border-top: 1px solid var(--divider-color);
    }
    .hidden-device-copy { flex: 1; min-width: 0; }
    .hidden-device-name { color: var(--primary-text-color); font-size: 13.5px; font-weight: 600; }
    .hidden-device-detail { margin-top: 2px; color: var(--secondary-text-color); font-size: 11.5px; }
    .restore-device {
      display: inline-flex;
      align-items: center;
      gap: 6px;
      padding: 7px 10px;
      border: 1px solid var(--divider-color);
      border-radius: 8px;
      background: transparent;
      color: var(--primary-text-color);
      font: inherit;
      font-size: 12px;
      font-weight: 600;
      cursor: pointer;
    }
    .restore-device:hover, .restore-device:focus-visible { border-color: var(--shs-primary); outline: none; }
    .restore-device ha-icon { --mdc-icon-size: 16px; }

    .remove-backdrop {
      position: fixed;
      inset: 0;
      z-index: 1200;
      display: grid;
      place-items: center;
      padding: 20px;
      background: rgba(15, 23, 42, 0.56);
    }
    .remove-dialog {
      width: min(100%, 560px);
      max-height: min(720px, 92vh);
      overflow-y: auto;
      border: 1px solid var(--divider-color);
      border-radius: 16px;
      background: var(--card-background-color);
      color: var(--primary-text-color);
      box-shadow: 0 22px 64px rgba(0, 0, 0, 0.34);
    }
    .remove-head {
      display: flex;
      align-items: flex-start;
      gap: 12px;
      padding: 18px 20px 15px;
      border-bottom: 1px solid var(--divider-color);
    }
    .remove-head-icon {
      width: 36px;
      height: 36px;
      flex: 0 0 36px;
      display: grid;
      place-items: center;
      border-radius: 10px;
      background: color-mix(in srgb, var(--error-color, #ef4444) 10%, transparent);
      color: var(--error-color, #ef4444);
    }
    .remove-head-icon ha-icon { --mdc-icon-size: 20px; }
    .remove-head-copy { flex: 1; min-width: 0; }
    .remove-title { margin: 0; font-size: 16px; font-weight: 700; line-height: 1.3; overflow-wrap: anywhere; }
    .remove-subtitle { margin-top: 3px; color: var(--secondary-text-color); font-size: 12.5px; line-height: 1.4; }
    .remove-close {
      display: grid;
      place-items: center;
      padding: 4px;
      border: 0;
      background: transparent;
      color: var(--secondary-text-color);
      cursor: pointer;
    }
    .remove-close:focus-visible { outline: 2px solid var(--shs-primary); outline-offset: 2px; border-radius: 6px; }
    .remove-close ha-icon { --mdc-icon-size: 20px; }
    .remove-body { padding: 18px 20px; }
    .remove-intro { margin: 0 0 14px; color: var(--secondary-text-color); font-size: 13px; line-height: 1.5; }
    .remove-options { display: grid; gap: 10px; }
    .remove-option {
      display: grid;
      grid-template-columns: auto 34px minmax(0, 1fr);
      align-items: start;
      gap: 11px;
      padding: 13px;
      border: 1px solid var(--divider-color);
      border-radius: 11px;
      cursor: pointer;
    }
    .remove-option:hover { border-color: color-mix(in srgb, var(--shs-primary) 45%, var(--divider-color)); }
    .remove-option.selected { border-color: var(--shs-primary); background: color-mix(in srgb, var(--shs-primary) 6%, transparent); }
    .remove-option.danger.selected { border-color: var(--error-color, #ef4444); background: color-mix(in srgb, var(--error-color, #ef4444) 6%, transparent); }
    .remove-option.disabled { opacity: 0.5; cursor: not-allowed; }
    .remove-option input { margin: 4px 0 0; accent-color: var(--shs-primary); }
    .remove-option.danger input { accent-color: var(--error-color, #ef4444); }
    .remove-option-icon {
      width: 34px;
      height: 34px;
      display: grid;
      place-items: center;
      border-radius: 9px;
      background: var(--secondary-background-color);
      color: var(--secondary-text-color);
    }
    .remove-option.danger .remove-option-icon { background: color-mix(in srgb, var(--error-color, #ef4444) 9%, transparent); color: var(--error-color, #ef4444); }
    .remove-option-icon ha-icon { --mdc-icon-size: 19px; }
    .remove-option-copy { min-width: 0; }
    .remove-option-title { display: block; font-size: 13.5px; font-weight: 650; line-height: 1.35; }
    .remove-option-desc { display: block; margin-top: 3px; color: var(--secondary-text-color); font-size: 12px; line-height: 1.45; overflow-wrap: anywhere; }
    .remove-warning {
      display: flex;
      align-items: flex-start;
      gap: 9px;
      margin-top: 14px;
      padding: 11px 12px;
      border-radius: 10px;
      background: color-mix(in srgb, #f59e0b 10%, var(--card-background-color));
      color: var(--secondary-text-color);
      font-size: 12px;
      line-height: 1.5;
    }
    .remove-warning.danger { background: color-mix(in srgb, var(--error-color, #ef4444) 9%, var(--card-background-color)); }
    .remove-warning ha-icon { --mdc-icon-size: 18px; flex: 0 0 auto; margin-top: 1px; color: #d97706; }
    .remove-warning.danger ha-icon { color: var(--error-color, #ef4444); }
    .remove-confirm { margin-top: 15px; }
    .remove-confirm label { display: block; margin-bottom: 6px; font-size: 12px; font-weight: 600; line-height: 1.45; }
    .remove-confirm code { padding: 1px 5px; border-radius: 4px; background: var(--secondary-background-color); font-family: inherit; overflow-wrap: anywhere; }
    .remove-confirm input {
      width: 100%;
      box-sizing: border-box;
      padding: 10px 11px;
      border: 1px solid var(--divider-color);
      border-radius: 9px;
      background: var(--secondary-background-color);
      color: var(--primary-text-color);
      font: inherit;
    }
    .remove-confirm input:focus { outline: none; border-color: var(--error-color, #ef4444); box-shadow: 0 0 0 2px color-mix(in srgb, var(--error-color, #ef4444) 16%, transparent); }
    .remove-error { margin-top: 12px; color: var(--error-color, #ef4444); font-size: 12.5px; line-height: 1.45; }
    .remove-foot {
      display: flex;
      justify-content: flex-end;
      gap: 10px;
      padding: 15px 20px;
      border-top: 1px solid var(--divider-color);
    }
    .remove-btn { padding: 9px 15px; border-radius: 9px; font: inherit; font-size: 13px; font-weight: 600; cursor: pointer; }
    .remove-btn.cancel { border: 1px solid var(--divider-color); background: transparent; color: var(--primary-text-color); }
    .remove-btn.confirm { border: 0; background: var(--shs-primary); color: white; }
    .remove-btn.confirm.danger { background: var(--error-color, #ef4444); }
    .remove-btn:disabled { opacity: 0.46; cursor: default; }
    .remove-btn:focus-visible { outline: 2px solid var(--shs-primary); outline-offset: 2px; }

    /* Loading */
    .loading {
      display: flex;
      flex-direction: column;
      align-items: center;
      justify-content: center;
      padding: 80px;
      gap: 20px;
    }

    .loading-text {
      color: var(--secondary-text-color);
      font-size: 14px;
    }

    /* Responsive */
    @media (max-width: 900px) {
      .devices-grid {
        grid-template-columns: 1fr;
      }
    }

    @media (max-width: 600px) {
      .device-toolbar { grid-template-columns: 1fr; padding: 10px; }
      .refresh-devices { width: 100%; }
      .device-filter-row { gap: 6px; }
      .device-filter { flex: 1 1 calc(50% - 6px); justify-content: space-between; min-height: 44px; }
      .filter-result { width: 100%; margin: 4px 0 0; }
      .load-warning { align-items: flex-start; flex-wrap: wrap; }
      .load-warning button { width: 100%; min-height: 44px; }

      .sensor-grid {
        grid-template-columns: repeat(2, 1fr);
      }

      .sensor-grid.combined {
        grid-template-columns: repeat(2, minmax(0, 1fr));
      }

      .remove-backdrop { align-items: end; padding: 0; }
      .remove-dialog { max-height: 94vh; border-radius: 16px 16px 0 0; border-bottom: 0; }
      .remove-head, .remove-body, .remove-foot { padding-inline: 16px; }
      .remove-foot { flex-wrap: wrap; }
      .remove-btn { flex: 1 1 150px; }
      .link-required { grid-template-columns: auto minmax(0, 1fr); align-items: start; }
      .link-required .designer-btn { grid-column: 1 / -1; justify-content: center; width: 100%; box-sizing: border-box; }
    }

    @media (prefers-reduced-motion: reduce) {
      .device-card, .device-remove, .refresh-devices { transition: none; }
    }
  `;

  connectedCallback(): void {
    super.connectedCallback();
    this._loadDevices();
  }

  private async _loadDevices(): Promise<void> {
    if (this._deviceLoadInFlight) return;
    this._deviceLoadInFlight = true;
    const firstLoad = this._devices.length === 0;
    if (firstLoad) this._loading = true;
    else this._refreshing = true;
    this._loadError = '';
    try {
      const result = await this.hass.callWS<{
        devices: SmartHomeShopDevice[];
        hidden_devices?: SmartHomeShopDevice[];
      }>({ type: 'smarthomeshop/devices' });

      // Load entities for each device
      const devicesWithEntities: DeviceWithEntities[] = await Promise.all(
        result.devices.map(async (device) => {
          try {
            const entityResult = await this.hass.callWS<{ entities: DeviceEntity[] }>({
              type: 'smarthomeshop/device/entities',
              device_id: device.id,
            });
            return { ...device, entities: entityResult.entities };
          } catch {
            return { ...device, entities: [] };
          }
        })
      );

      this._devices = devicesWithEntities;
      this._hiddenDevices = result.hidden_devices || [];
      if (this._deviceFilter === null) {
        this._deviceFilter = chooseInitialDeviceFilter(devicesWithEntities);
      }
    } catch (err) {
      console.error('Failed to load devices:', err);
      this._loadError = panelText(
        this.hass,
        firstLoad ? 'Could not load devices' : 'Could not refresh devices',
      );
    } finally {
      this._loading = false;
      this._refreshing = false;
      this._deviceLoadInFlight = false;
    }
  }

  private _setDeviceFilter(filter: DeviceFilter): void {
    this._deviceFilter = filter;
  }

  private _clearDeviceFilters(): void {
    this._deviceQuery = '';
    this._deviceFilter = 'all';
  }

  private _selectDevice(device: SmartHomeShopDevice): void {
    this.dispatchEvent(new CustomEvent('device-select', { detail: { deviceId: device.id } }));
  }

  private _navigateTo(page: string): void {
    this.dispatchEvent(new CustomEvent('navigate', { detail: { page } }));
  }

  private _openDetail(device: DeviceWithEntities): void {
    this._insightsRequestGeneration += 1;
    if (this._insightsTimer) clearInterval(this._insightsTimer);
    this._detailDevice = device;
    this._insights = null;
    this._insightsUnavailable = false;
    this._detailTab = 'overview';
    this._linking = false;
    this._linkError = '';
    this._fetchInsights();
    this._insightsTimer = window.setInterval(() => this._fetchInsights(), 5000);
  }

  private _closeDetail(): void {
    this._insightsRequestGeneration += 1;
    this._detailDevice = null;
    this._insights = null;
    this._insightsUnavailable = false;
    this._showMeterForm = false;
    this._meterInput = '';
    if (this._insightsTimer) {
      clearInterval(this._insightsTimer);
      this._insightsTimer = undefined;
    }
  }

  disconnectedCallback(): void {
    super.disconnectedCallback();
    if (this._insightsTimer) clearInterval(this._insightsTimer);
  }

  private async _fetchInsights(): Promise<void> {
    if (!this._detailDevice) return;
    const deviceId = this._detailDevice.id;
    if (this._insightsRequest?.deviceId === deviceId) return;
    const generation = this._insightsRequestGeneration;
    const request = { deviceId, token: Symbol(deviceId) };
    this._insightsRequest = request;
    try {
      const insights = await this.hass.callWS<any>({
        type: 'smarthomeshop/device/insights',
        device_id: deviceId,
      });
      if (generation !== this._insightsRequestGeneration || this._detailDevice?.id !== deviceId) return;
      this._insights = insights;
      this._insightsUnavailable = false;
    } catch (err) {
      console.error('Failed to load insights:', err);
      if (generation !== this._insightsRequestGeneration || this._detailDevice?.id !== deviceId) return;
      this._insightsUnavailable = true;
    } finally {
      if (this._insightsRequest === request) this._insightsRequest = undefined;
    }
  }

  private async _linkDevice(): Promise<void> {
    const device = this._detailDevice;
    if (!device || this._linking) return;
    const deviceId = device.id;
    this._linking = true;
    this._linkError = '';
    try {
      await this.hass.callWS({
        type: 'smarthomeshop/device/link',
        device_id: deviceId,
      });
      if (this._detailDevice?.id === deviceId) await this._fetchInsights();
    } catch (err: any) {
      // The call can settle after the user navigated to another device;
      // never paint that device's banner with this one's outcome.
      if (this._detailDevice?.id === deviceId) {
        this._linkError = err?.message || 'Could not link this device. Check the Home Assistant logs.';
      }
    } finally {
      if (this._detailDevice?.id === deviceId) this._linking = false;
    }
  }

  private async _openRemoveDialog(event: Event, device: DeviceWithEntities): Promise<void> {
    event.stopPropagation();
    if (!this.hass.user?.is_admin) return;
    this._removeDevice = device;
    this._removeMode = 'hide';
    this._removeConfirm = '';
    this._removeError = '';
    this._removeBusy = false;
    await this.updateComplete;
    this.renderRoot.querySelector<HTMLInputElement>('input[name="device-removal-mode"]:checked')?.focus();
  }

  private _closeRemoveDialog(): void {
    if (this._removeBusy) return;
    this._removeDevice = null;
    this._removeConfirm = '';
    this._removeError = '';
  }

  private _handleRemoveDialogKeydown(event: KeyboardEvent): void {
    if (event.key === 'Escape') {
      event.preventDefault();
      this._closeRemoveDialog();
    }
  }

  private _setRemoveMode(mode: DeviceRemovalMode): void {
    const device = this._removeDevice;
    if (!device || this._removeBusy) return;
    if (mode === 'hide' && device.esphome_configured === false) return;
    if (mode === 'unlink' && device.integration_linked === false) return;
    if (mode === 'full' && device.esphome_configured === false) return;
    this._removeMode = mode;
    this._removeConfirm = '';
    this._removeError = '';
  }

  private _canConfirmRemoval(): boolean {
    const device = this._removeDevice;
    if (!device || this._removeBusy) return false;
    if (this._removeMode === 'hide') return device.esphome_configured !== false;
    if (this._removeMode === 'unlink') return device.integration_linked !== false;
    return device.esphome_configured !== false
      && this._removeConfirm.trim() === device.name;
  }

  private async _confirmDeviceRemoval(): Promise<void> {
    const device = this._removeDevice;
    if (!device || !this._canConfirmRemoval()) return;
    const deviceId = device.id;
    const deviceName = device.name;
    const mode = this._removeMode;
    this._removeBusy = true;
    this._removeError = '';
    try {
      const result = await this.hass.callWS<DeviceRemovalResult>({
        type: 'smarthomeshop/device/remove',
        device_id: deviceId,
        mode,
      });
      if (!result.ok) throw new Error('Home Assistant did not confirm the removal.');

      if (this._detailDevice?.id === deviceId) this._closeDetail();
      this._removeBusy = false;
      this._removeDevice = null;
      this._removeConfirm = '';
      await this._loadDevices();
      this._removalNotice = mode === 'hide'
        ? `${deviceName} is now hidden from SmartHomeShop. ESPHome and all original Home Assistant entities are unchanged.`
        : mode === 'full'
          ? `${deviceName} was removed from SmartHomeShop and ESPHome in Home Assistant.${result.require_restart ? ' Restart Home Assistant to finish unloading it.' : ''}`
          : `${deviceName} was unlinked from SmartHomeShop. Its ESPHome device and original entities are still available in Home Assistant.`;
    } catch (err: any) {
      if (this._removeDevice?.id === deviceId) {
        this._removeError = err?.message || 'Could not remove this device. Check the Home Assistant logs and try again.';
      }
    } finally {
      if (this._removeDevice?.id === deviceId) this._removeBusy = false;
    }
  }

  private async _restoreHiddenDevice(device: SmartHomeShopDevice): Promise<void> {
    if (!this.hass.user?.is_admin) return;
    try {
      await this.hass.callWS({
        type: 'smarthomeshop/device/unhide',
        device_id: device.id,
      });
      await this._loadDevices();
      this._removalNotice = panelText(this.hass, '{name} is visible in SmartHomeShop again.', { name: device.name });
    } catch (err: any) {
      this._removalNotice = err?.message
        || panelText(this.hass, 'Could not restore {name}.', { name: device.name });
    }
  }

  private _toggleMeterForm = (): void => {
    this._showMeterForm = !this._showMeterForm;
    if (this._showMeterForm) {
      const total = this._insights?.water?.meter_total;
      this._meterInput = total > 0 ? total.toFixed(3) : '';
    }
  };

  private _meterInputValid(): boolean {
    const value = parseFloat(this._meterInput.replace(',', '.'));
    return !isNaN(value) && value >= 0;
  }

  private async _saveMeterReading(entityId?: string): Promise<void> {
    if (!entityId || !this._meterInputValid()) return;
    const value = parseFloat(this._meterInput.replace(',', '.'));
    await this.hass.callService('number', 'set_value', {
      entity_id: entityId,
      value,
    });
    this._showMeterForm = false;
    this._meterInput = '';
    this._fetchInsights();
  }

  private _fmtTime(iso?: string): string {
    if (!iso) return '';
    try {
      return new Date(iso).toLocaleTimeString([], { hour: '2-digit', minute: '2-digit' });
    } catch {
      return '';
    }
  }

  private _relativeTime(iso?: string | null): string {
    if (!iso) return '';
    const diffMs = Date.now() - new Date(iso).getTime();
    const mins = Math.floor(diffMs / 60000);
    if (mins < 1) return panelText(this.hass, 'just now');
    if (mins < 60) return panelText(this.hass, '{count} min ago', { count: mins });
    const hours = Math.floor(mins / 60);
    if (hours < 24) return panelText(
      this.hass,
      hours === 1 ? '{count} hour ago' : '{count} hours ago',
      { count: hours },
    );
    const days = Math.floor(hours / 24);
    return panelText(
      this.hass,
      days === 1 ? '{count} day ago' : '{count} days ago',
      { count: days },
    );
  }

  private _statusClass(status?: string): string {
    if (!status) return '';
    const good = ['excellent', 'good', 'ideal'];
    const warn = ['moderate', 'fair', 'elevated', 'cool', 'warm', 'fairly dry', 'fairly humid'];
    if (good.includes(status)) return 'ok';
    if (warn.includes(status)) return 'warn';
    if (status === 'unknown') return '';
    return 'alert';
  }

  private _scoreClass(score: number): string {
    if (score >= 60) return 'bad';
    if (score >= 30) return 'warn';
    return '';
  }

  private _niceCeil(v: number): number {
    if (v <= 0) return 1;
    const pow = Math.pow(10, Math.floor(Math.log10(v)));
    const n = v / pow;
    const nice = n <= 1 ? 1 : n <= 2 ? 2 : n <= 5 ? 5 : 10;
    return nice * pow;
  }

  private _fmtChartValue(v: number, unit: string, decimals: number): string {
    if (unit === 'W' && v >= 1000) return `${(v / 1000).toFixed(1)} kW`;
    return `${v.toFixed(decimals)} ${unit}`;
  }

  private _renderLineChart(
    history: Array<[number, number]>,
    current: number,
    color: string,
    unit: string,
    decimals = 1,
  ) {
    const now = Date.now() / 1000;
    const points = [...(history || []), [now, current] as [number, number]]
      .filter(pt => now - pt[0] <= 1200);
    if (points.length < 2) {
      return html`<div class="spark-empty">Collecting data...</div>`;
    }
    const W = 600, H = 110, PADT = 6, PADB = 6;
    const innerH = H - PADT - PADB;
    const maxV = this._niceCeil(Math.max(...points.map(pt => pt[1])));
    const x = (ts: number) => ((ts - (now - 1200)) / 1200) * W;
    const y = (v: number) => PADT + innerH - (v / maxV) * innerH;

    // Smooth curve through midpoints
    let d = `M ${x(points[0][0]).toFixed(1)} ${y(points[0][1]).toFixed(1)}`;
    for (let i = 1; i < points.length; i++) {
      const x0 = x(points[i - 1][0]), y0 = y(points[i - 1][1]);
      const x1 = x(points[i][0]), y1 = y(points[i][1]);
      const mx = ((x0 + x1) / 2).toFixed(1);
      d += ` C ${mx} ${y0.toFixed(1)}, ${mx} ${y1.toFixed(1)}, ${x1.toFixed(1)} ${y1.toFixed(1)}`;
    }
    const last = points[points.length - 1];
    const areaD = `${d} L ${x(last[0]).toFixed(1)} ${(PADT + innerH).toFixed(1)} L 0 ${(PADT + innerH).toFixed(1)} Z`;
    const gid = `chart-grad-${color.replace('#', '')}`;
    const gridY = [y(maxV), y(maxV / 2)];

    return html`
      <div class="chart-wrap">
        <svg class="chart-svg" viewBox="0 0 ${W} ${H}" preserveAspectRatio="none">
          <defs>
            <linearGradient id="${gid}" x1="0" y1="0" x2="0" y2="1">
              <stop offset="0%" stop-color="${color}" stop-opacity="0.25"/>
              <stop offset="100%" stop-color="${color}" stop-opacity="0.02"/>
            </linearGradient>
          </defs>
          <line x1="0" y1="${gridY[0]}" x2="${W}" y2="${gridY[0]}" stroke="rgba(148, 163, 184, 0.12)" stroke-width="1"/>
          <line x1="0" y1="${gridY[1]}" x2="${W}" y2="${gridY[1]}" stroke="rgba(148, 163, 184, 0.12)" stroke-width="1"/>
          <path d="${areaD}" fill="url(#${gid})"/>
          <path d="${d}" fill="none" stroke="${color}" stroke-width="2" stroke-linejoin="round" stroke-linecap="round"/>
          <circle cx="${x(last[0])}" cy="${y(last[1])}" r="7" fill="${color}" opacity="0.18"/>
          <circle cx="${x(last[0])}" cy="${y(last[1])}" r="3.5" fill="${color}"/>
        </svg>
        <span class="chart-ylabel" style="top: 0;">${this._fmtChartValue(maxV, unit, decimals)}</span>
        <span class="chart-ylabel" style="top: calc(50% - 8px);">${this._fmtChartValue(maxV / 2, unit, decimals)}</span>
        <div class="chart-axis">
          <span>20 min ago</span>
          <span>10 min ago</span>
          <span>now</span>
        </div>
      </div>
    `;
  }

  private _renderDetail() {
    const device = this._detailDevice!;
    const config = this._getProductConfig(device.product_type);
    const ins = this._insights;
    const water = ins?.water;
    const energy = ins?.energy;
    const leak = water?.leak_score;
    const baseline = water?.baseline;
    const isP1EnergyDevice = ['waterp1meterkit', 'p1meterkit'].includes(device.product_type || '');
    // Insights carry live connectivity (5s polling); fall back to the
    // devices-list snapshot until the first insights response arrives.
    const offline = ins ? ins.online === false : device.online === false;
    const lastSeen = (ins ? ins.last_seen : device.last_seen) || null;

    return html`
      <div class="detail-header">
        <button class="back-btn" @click=${this._closeDetail}>
          <ha-icon icon="mdi:arrow-left" style="--mdc-icon-size: 16px;"></ha-icon>
          Back
        </button>
        <div class="detail-title">
          <div class="detail-name">
            <span data-i18n-ignore>${device.name}</span>
            ${offline ? html`<span class="offline-badge" style="vertical-align: 2px; margin-left: 6px;">Offline</span>` : nothing}
          </div>
          <div class="detail-sub">
            ${device.product_name}${offline && lastSeen
              ? html` · Last seen ${this._relativeTime(lastSeen)}`
              : nothing}
          </div>
        </div>
        <a class="shop-link" href="/config/devices/device/${device.id}">
          Open in Home Assistant
          <ha-icon icon="mdi:open-in-new"></ha-icon>
        </a>
      </div>

      ${this._insightsUnavailable && !ins ? html`
        <div class="load-warning" role="alert">
          <ha-icon icon="mdi:cloud-alert-outline"></ha-icon>
          <div class="load-warning-copy">
            <strong>${panelText(this.hass, 'Live device data is temporarily unavailable.')}</strong>
            <span>${panelText(this.hass, 'The device page will retry automatically. You can also try again now.')}</span>
          </div>
          <button type="button" @click=${() => this._fetchInsights()}>${panelText(this.hass, 'Try again')}</button>
        </div>
      ` : nothing}

      ${ins && ins.configured === false ? (ins.entry_exists ? html`
        <div class="not-configured">
          ${ins.entry_disabled ? html`
            This device is linked, but its SmartHomeShop entry is disabled.
            Enable it via <a href="/config/integrations/integration/smarthomeshop">Settings, Devices &amp; Services</a> to bring back ${this._integrationFeatures(device.product_type)}.
          ` : html`
            This device is linked, but the SmartHomeShop entry is not loaded yet.
            It is usually still starting; if this does not resolve, check the Home Assistant logs.
          `}
        </div>
      ` : html`
        <div class="link-required" role="status">
          <div class="link-required-icon" aria-hidden="true">
            <ha-icon icon="mdi:link-variant-off"></ha-icon>
          </div>
          <div class="link-required-copy">
            <div class="link-required-title">Connected to Home Assistant, not yet to SmartHomeShop</div>
            <div class="link-required-text">
              ESPHome already provides this device and its entities. Link it to SmartHomeShop to fill this Overview with ${this._integrationFeatures(device.product_type)}.
              ${this.hass.user?.is_admin ? 'Your sensors are detected automatically.' : 'Ask a Home Assistant administrator to complete this step.'}
            </div>
            <div class="link-statuses" aria-label="Connection status">
              <span class="link-status connected"><ha-icon icon="mdi:check-circle"></ha-icon>ESPHome connected</span>
              <span class="link-status"><ha-icon icon="mdi:link-variant-off"></ha-icon>SmartHomeShop not linked</span>
            </div>
            ${this._linkError ? html`<div class="link-error">${this._linkError}</div>` : nothing}
          </div>
          ${this.hass.user?.is_admin ? html`
            <button class="designer-btn" ?disabled=${this._linking} @click=${this._linkDevice}>
              <ha-icon icon="mdi:link-variant" style="--mdc-icon-size: 16px;"></ha-icon>
              ${this._linking ? 'Linking to SmartHomeShop...' : 'Link to SmartHomeShop'}
            </button>
          ` : nothing}
        </div>
      `) : nothing}

      <div class="detail-tabs">
        <button class="detail-tab ${this._detailTab === 'overview' ? 'active' : ''}" @click=${() => { this._detailTab = 'overview'; }}>
          <ha-icon icon="mdi:view-dashboard-outline"></ha-icon>
          Overview
        </button>
        <button class="detail-tab ${this._detailTab === 'automations' ? 'active' : ''}" @click=${() => { this._detailTab = 'automations'; }}>
          <ha-icon icon="mdi:robot-outline"></ha-icon>
          Automations
        </button>
        <button class="detail-tab ${this._detailTab === 'settings' ? 'active' : ''}" @click=${() => { this._detailTab = 'settings'; }}>
          <ha-icon icon="mdi:tune"></ha-icon>
          Settings
        </button>
      </div>

      ${this._detailTab === 'overview' && isP1EnergyDevice ? html`
        <shs-ha-energy-sync
          .hass=${this.hass}
          .deviceId=${device.id}
          .deviceName=${device.name}
          .deviceEntities=${device.entities || []}
          compact>
        </shs-ha-energy-sync>
        <div style="height: 16px;"></div>
      ` : nothing}

      ${this._detailTab === 'automations' ? html`
        <shs-automations-page
          .hass=${this.hass}
          .deviceId=${device.id}
          .deviceName=${device.name}
          .productType=${device.product_type || ''}
          @open-device-settings=${() => { this._detailTab = 'settings'; }}
        ></shs-automations-page>
      ` : this._detailTab === 'settings' ? html`
        <shs-settings-page .hass=${this.hass} .selectedDeviceId=${device.id} embedded></shs-settings-page>
      ` : offline ? html`
        <div class="insight-card offline-detail-card">
          <ha-icon icon="mdi:lan-disconnect"></ha-icon>
          <div style="flex: 1; min-width: 0;">
            <div class="offline-detail-title">Device is offline</div>
            <div class="offline-detail-sub">
              Live insights resume automatically when it reconnects.
              ${lastSeen ? html`Last seen ${this._relativeTime(lastSeen)}. ` : nothing}
              Check the power supply and Wi-Fi connection.
            </div>
          </div>
          <a class="designer-btn" style="text-decoration: none; flex-shrink: 0;" href="/config/devices/device/${device.id}">
            <ha-icon icon="mdi:open-in-new" style="--mdc-icon-size: 16px;"></ha-icon>
            Open device
          </a>
        </div>
        ${config.category === 'sensor' ? html`
          <div class="insight-card" style="display: flex; align-items: center; justify-content: space-between; gap: 12px;">
            <div>
              <div style="font-size: 14px; font-weight: 600; color: var(--primary-text-color);">${this.hass.language?.startsWith('nl') ? 'Plattegrond' : 'Floorplan Designer'}</div>
              <div style="font-size: 12.5px; color: var(--secondary-text-color); margin-top: 2px;">Draw the room, place sensors and configure zones and entry lines for this device.</div>
            </div>
            <button class="designer-btn" @click=${() => this.dispatchEvent(new CustomEvent('navigate', { detail: { page: 'zones' } }))}>
              <ha-icon icon="mdi:floor-plan" style="--mdc-icon-size: 16px;"></ha-icon>
              Open
            </button>
          </div>
        ` : nothing}
      ` : html`

      ${water ? html`
        <div class="section-heading"><ha-icon icon="mdi:water" style="color: #0096c7;"></ha-icon>Water</div>
        <div class="chips-row">
          <div class="chip-card">
            <div class="chip-label">Flow now</div>
            <div class="chip-value ${water.flow_rate > 0.2 ? 'good' : ''}">${(water.flow_rate ?? 0).toFixed(1)} <span class="unit">L/min</span></div>
          </div>
          <div class="chip-card">
            <div class="chip-label">Today</div>
            <div class="chip-value">${Math.round(water.today_usage ?? 0)} <span class="unit">L</span></div>
          </div>
          ${water.water_cost_today != null ? html`
            <div class="chip-card">
              <div class="chip-label">Cost today</div>
              <div class="chip-value">€ ${water.water_cost_today.toFixed(2)}</div>
            </div>
          ` : nothing}
          ${water.usage_vs_average != null ? html`
            <div class="chip-card">
              <div class="chip-label">vs 7-day average</div>
              <div class="chip-value ${water.usage_vs_average > 25 ? 'warn' : water.usage_vs_average < 0 ? 'good' : ''}">${water.usage_vs_average > 0 ? '+' : ''}${water.usage_vs_average} <span class="unit">%</span></div>
            </div>
          ` : nothing}
        </div>

        <div class="insight-card">
          <div class="insight-title">
            Live flow <span style="font-weight: 400; font-size: 12px; color: var(--secondary-text-color);">last 20 min</span>
          </div>
          ${this._renderLineChart(water.flow_history, water.flow_rate ?? 0, '#0096c7', 'L/min', 1)}
        </div>

        <div class="detail-grid">
          <div class="insight-card">
            <div class="insight-title">
              Leak detection
              ${leak?.is_leak_likely
                ? html`<span class="insight-badge alert">Possible leak</span>`
                : html`<span class="insight-badge ok">No leak</span>`}
            </div>
            ${leak ? html`
              ${[
                ['Continuous flow', leak.continuous_flow_score],
                ['Night usage', leak.night_usage_score],
                ['Micro leak', leak.micro_leak_score],
                ['Pattern anomaly', leak.pattern_anomaly_score],
                ['Historical deviation', leak.historical_deviation_score],
              ].map(([label, score]) => html`
                <div class="score-row">
                  <span class="score-label">${label}</span>
                  <div class="score-track"><div class="score-fill ${this._scoreClass(Number(score))}" style="width: ${Math.min(100, Number(score))}%"></div></div>
                  <span class="score-value">${Math.round(Number(score))}</span>
                </div>
              `)}
              <div class="score-row" style="margin-top: 10px;">
                <span class="score-label" style="font-weight: 600; color: var(--primary-text-color);">Total score</span>
                <div class="score-track"><div class="score-fill ${this._scoreClass(leak.total_score)}" style="width: ${Math.min(100, leak.total_score)}%"></div></div>
                <span class="score-value">${Math.round(leak.total_score)}/100</span>
              </div>
              <div class="leak-footnote">
                Each signal scores 0-100: how strongly the current water usage matches that
                leak pattern, and the total is their weighted average. Occasional spikes are
                normal - the alarm only triggers when the total score stays above the
                <b>Leak alarm sensitivity</b> set in the Settings tab.
              </div>
            ` : html`<div class="spark-empty">No leak data yet</div>`}
          </div>

          <div class="insight-card">
            <div class="insight-title">
              Baseline learning
              ${baseline?.is_ready
                ? html`<span class="insight-badge ok">Ready</span>`
                : html`<span class="insight-badge" style="background: rgba(67, 97, 238, 0.12); color: #4361ee;">Learning</span>`}
            </div>
            ${baseline ? html`
              <div class="score-row">
                <span class="score-label">Days learned</span>
                <div class="score-track"><div class="score-fill" style="width: ${Math.min(100, (baseline.learning_days / Math.max(1, baseline.min_days_required)) * 100)}%"></div></div>
                <span class="score-value">${baseline.learning_days}/${baseline.min_days_required}</span>
              </div>
              <div class="session-row"><ha-icon icon="mdi:water"></ha-icon><span class="session-name">Average daily usage</span><span class="session-meta">${Math.round(baseline.avg_daily_usage_liters ?? 0)} L</span></div>
            ` : html`<div class="spark-empty">No baseline data yet</div>`}
          </div>
        </div>

        <div class="insight-card">
          <div class="insight-title">
            Meter reading
            ${water.meter_initial_entity ? html`
              <button class="meter-set-btn" @click=${this._toggleMeterForm}>
                <ha-icon icon="mdi:pencil" style="--mdc-icon-size: 14px;"></ha-icon>
                ${this._showMeterForm ? 'Cancel' : 'Set reading'}
              </button>
            ` : nothing}
          </div>
          <div class="meter-reading-value">
            ${(water.meter_total ?? 0).toFixed(3)} <span class="unit">m³</span>
          </div>
          ${!water.meter_initial_entity ? html`
            <div class="meter-form-help" style="margin-top: 8px;">
              Setting the meter reading is done on the device itself and requires
              the latest firmware. Update the firmware of your kit (via
              <b>Settings → Devices &amp; Services → ESPHome</b> or the update entity),
              then the <b>Set reading</b> button appears here.
            </div>
          ` : nothing}
          ${this._showMeterForm ? html`
            <div class="meter-form">
              <div class="meter-form-help">
                Enter the reading shown on your physical water meter (in m³, e.g. 123.456).
                It is stored on the device itself and the meter keeps counting from there -
                you only need to do this once, or when the values drift apart.
              </div>
              <div class="meter-form-row">
                <input
                  type="number"
                  inputmode="decimal"
                  step="0.001"
                  min="0"
                  placeholder="123.456"
                  .value=${this._meterInput}
                  @input=${(e: Event) => { this._meterInput = (e.target as HTMLInputElement).value; }}
                />
                <span class="meter-form-unit">m³</span>
                <button class="meter-form-save" ?disabled=${!this._meterInputValid()} @click=${() => this._saveMeterReading(water.meter_initial_entity)}>
                  Save
                </button>
              </div>
            </div>
          ` : nothing}
        </div>

        ${(water.recent_sessions || []).length > 0 ? html`
          <div class="insight-card">
            <div class="insight-title">Recent water sessions</div>
            ${water.recent_sessions.map((session: any) => html`
              <div class="session-row">
                <ha-icon icon="mdi:water"></ha-icon>
                <span class="session-name">${this._fmtTime(session.ended)}</span>
                <span class="session-meta">${session.liters} L · ${session.duration_min} min</span>
              </div>
            `)}
          </div>
        ` : nothing}
      ` : nothing}

      ${energy ? html`
        <div class="section-heading"><ha-icon icon="mdi:flash" style="color: #f59e0b;"></ha-icon>Energy</div>
        <div class="chips-row">
          ${energy.power_w != null ? html`
            <div class="chip-card">
              <div class="chip-label">Power now</div>
              <div class="chip-value">${Math.round(energy.power_w)} <span class="unit">W</span></div>
            </div>
          ` : nothing}
          ${energy.cost_today != null ? html`
            <div class="chip-card">
              <div class="chip-label">Energy cost today</div>
              <div class="chip-value">€ ${energy.cost_today.toFixed(2)}</div>
            </div>
          ` : nothing}
          ${energy.cost_month != null ? html`
            <div class="chip-card">
              <div class="chip-label">This month</div>
              <div class="chip-value">€ ${energy.cost_month.toFixed(2)}</div>
            </div>
          ` : nothing}
          ${energy.month_peak_kw != null ? html`
            <div class="chip-card">
              <div class="chip-label">Month peak</div>
              <div class="chip-value">${energy.month_peak_kw.toFixed(2)} <span class="unit">kW</span></div>
            </div>
          ` : nothing}
        </div>

        <div class="insight-card">
          <div class="insight-title">
            Live power <span style="font-weight: 400; font-size: 12px; color: var(--secondary-text-color);">last 20 min</span>
          </div>
          ${this._renderLineChart(energy.power_history, energy.power_w ?? 0, '#f59e0b', 'W', 0)}
        </div>

        <div class="detail-grid">
          <div class="insight-card">
            <div class="insight-title">Standby power</div>
            ${energy.standby_w != null ? html`
              <div class="session-row"><ha-icon icon="mdi:power-sleep"></ha-icon><span class="session-name">Always-on usage</span><span class="session-meta">${energy.standby_w} W</span></div>
              ${energy.standby_cost_year != null ? html`
                <div class="session-row"><ha-icon icon="mdi:currency-eur"></ha-icon><span class="session-name">Estimated cost per year</span><span class="session-meta">€ ${Math.round(energy.standby_cost_year)}</span></div>
              ` : nothing}
            ` : html`<div class="spark-empty">Measured tonight between 02:00 and 05:00</div>`}
          </div>

          <div class="insight-card">
            <div class="insight-title">Phase load</div>
            ${energy.phase_currents && Object.keys(energy.phase_currents).length > 0 ? html`
              ${Object.entries(energy.phase_currents).map(([phase, amps]) => html`
                <div class="score-row">
                  <span class="score-label">${phase}</span>
                  <div class="score-track"><div class="score-fill ${Number(amps) > 20 ? 'warn' : ''}" style="width: ${Math.min(100, (Number(amps) / 25) * 100)}%"></div></div>
                  <span class="score-value">${Number(amps).toFixed(1)}A</span>
                </div>
              `)}
              ${energy.phase_max_load_pct != null ? html`
                <div class="session-row" style="margin-top: 8px;"><ha-icon icon="mdi:speedometer"></ha-icon><span class="session-name">Highest load vs main fuse</span><span class="session-meta">${energy.phase_max_load_pct}%</span></div>
              ` : nothing}
            ` : html`<div class="spark-empty">No phase data available</div>`}
          </div>
        </div>
      ` : nothing}

      ${ins?.flows ? Object.entries(ins.flows).map(([line, vals]: [string, any], i: number) => {
        const lineLeak = vals.leak_score;
        return html`
          <div class="section-heading"><ha-icon icon="mdi:water" style="color: #0096c7;"></ha-icon>Water line ${i + 1}</div>
          <div class="chips-row">
            <div class="chip-card">
              <div class="chip-label">Flow now</div>
              <div class="chip-value ${Number(vals.flow_rate) > 0.2 ? 'good' : ''}">${vals.flow_rate != null ? Number(vals.flow_rate).toFixed(1) : '-'} <span class="unit">L/min</span></div>
            </div>
            ${vals.today_usage != null ? html`
              <div class="chip-card">
                <div class="chip-label">Today</div>
                <div class="chip-value">${Math.round(vals.today_usage)} <span class="unit">L</span></div>
              </div>
            ` : nothing}
            <div class="chip-card">
              <div class="chip-label">Total</div>
              <div class="chip-value">${vals.total != null ? Number(vals.total).toFixed(2) : '-'} <span class="unit">m³</span></div>
            </div>
          </div>

          <div class="insight-card">
            <div class="insight-title">
              Live flow <span style="font-weight: 400; font-size: 12px; color: var(--secondary-text-color);">last 20 min</span>
            </div>
            ${this._renderLineChart(vals.flow_history, vals.flow_rate ?? 0, '#0096c7', 'L/min', 1)}
          </div>

          <div class="detail-grid">
            <div class="insight-card">
              <div class="insight-title">
                Leak detection
                ${lineLeak?.is_leak_likely
                  ? html`<span class="insight-badge alert">Possible leak</span>`
                  : html`<span class="insight-badge ok">No leak</span>`}
              </div>
              ${lineLeak ? html`
                <div class="score-row">
                  <span class="score-label" style="font-weight: 600; color: var(--primary-text-color);">Total score</span>
                  <div class="score-track"><div class="score-fill ${this._scoreClass(lineLeak.total_score)}" style="width: ${Math.min(100, lineLeak.total_score)}%"></div></div>
                  <span class="score-value">${Math.round(lineLeak.total_score)}/100</span>
                </div>
                <div class="leak-footnote">
                  How strongly this line's usage matches a leak pattern right now - the alarm
                  only triggers above the <b>Leak alarm sensitivity</b> set in the Settings tab.
                </div>
              ` : html`<div class="spark-empty">No leak data yet</div>`}
            </div>

            <div class="insight-card">
              <div class="insight-title">
                Baseline learning
                ${vals.baseline?.is_ready
                  ? html`<span class="insight-badge ok">Ready</span>`
                  : html`<span class="insight-badge" style="background: rgba(67, 97, 238, 0.12); color: #4361ee;">Learning</span>`}
              </div>
              ${vals.baseline ? html`
                <div class="score-row">
                  <span class="score-label">Days learned</span>
                  <div class="score-track"><div class="score-fill" style="width: ${Math.min(100, (vals.baseline.learning_days / Math.max(1, vals.baseline.min_days_required)) * 100)}%"></div></div>
                  <span class="score-value">${vals.baseline.learning_days}/${vals.baseline.min_days_required}</span>
                </div>
                ${vals.last_session ? html`
                  <div class="session-row"><ha-icon icon="mdi:water"></ha-icon><span class="session-name">Last session ${this._fmtTime(vals.last_session.ended)}</span><span class="session-meta">${vals.last_session.liters} L · ${vals.last_session.duration_min} min</span></div>
                ` : nothing}
              ` : html`<div class="spark-empty">No baseline data yet</div>`}
            </div>
          </div>
        `;
      }) : nothing}

      ${ins?.room && this._hasRoomReadings(ins.room) ? html`
        <div class="detail-grid">
          <div class="insight-card">
            <div class="insight-title">
              Room quality
              ${ins.room.score != null ? html`
                <span class="status-badge" style="background: ${ins.room.color}22; color: ${ins.room.color};">${ins.room.label}</span>
              ` : nothing}
            </div>
            ${ins.room.score != null ? html`
              <div class="room-score-big">
                <span class="room-score-num" style="color: ${ins.room.color};">${Number(ins.room.score).toFixed(1)}</span>
                <span class="session-meta">/ 10 · ${ins.room.score_percentage}%</span>
              </div>
            ` : html`
              <div class="session-meta" style="margin: 8px 0;">
                ${(ins.room.sensors_present || []).length
                  ? 'No readings right now, so there is no score. It returns when the sensors report again.'
                  : 'This model has no air-quality sensors, so there is no score to show.'}
              </div>
            `}
            ${ins.room.score == null ? nothing : (ins.room.recommendations || []).length > 0
              ? ins.room.recommendations.map((reco: string) => html`
                  <div class="reco-row"><ha-icon icon="mdi:lightbulb-on-outline"></ha-icon>${reco}</div>
                `)
              : html`
                  <div class="reco-row" style="background: rgba(34, 197, 94, 0.08); color: #15803d;">
                    <ha-icon icon="mdi:check-circle" style="color: #22c55e;"></ha-icon>All values optimal
                  </div>
                `}
          </div>

          <div class="insight-card">
            <div class="insight-title">Climate breakdown</div>
            ${(ins.room.metrics || []).filter((metric: any) => metric.value != null).map((metric: any) => html`
              <div class="metric-row">
                <span class="metric-label">${metric.label}</span>
                <span class="metric-value">${Number(metric.value).toFixed(metric.key === 'temperature' ? 1 : 0)} ${metric.unit}</span>
                <span class="status-badge ${this._statusClass(metric.status)}">${metric.status}</span>
              </div>
            `)}
            ${ins.room.illuminance != null ? html`
              <div class="metric-row">
                <span class="metric-label">Illuminance</span>
                <span class="metric-value">${Math.round(ins.room.illuminance)} lx</span>
                <span class="status-badge"></span>
              </div>
            ` : nothing}
          </div>
        </div>
      ` : nothing}

      ${ins?.radar ? html`
        ${ins.radar.live_view?.supported ? html`
          <shs-device-radar-view
            .hass=${this.hass}
            .radar=${ins.radar.live_view}
            .unavailable=${this._insightsUnavailable}>
          </shs-device-radar-view>
        ` : nothing}

        ${!this._insightsUnavailable ? html`<div class="chips-row">
          ${ins.radar.presence !== undefined ? html`
            <div class="chip-card">
              <div class="chip-label">Presence</div>
              <div class="chip-value ${ins.radar.presence ? 'good' : ''}">${ins.radar.presence ? 'Detected' : 'Clear'}</div>
            </div>
          ` : nothing}
          ${ins.radar.target_count != null ? html`
            <div class="chip-card">
              <div class="chip-label">Targets</div>
              <div class="chip-value">${Math.round(ins.radar.target_count)}</div>
            </div>
          ` : nothing}
          ${ins.radar.people_count != null ? html`
            <div class="chip-card">
              <div class="chip-label">People count</div>
              <div class="chip-value">${Math.round(ins.radar.people_count)}</div>
            </div>
          ` : nothing}
          ${ins.radar.last_crossing && ins.radar.last_crossing !== 'none' ? html`
            <div class="chip-card">
              <div class="chip-label">Last crossing</div>
              <div class="chip-value ${ins.radar.last_crossing === 'in' ? 'good' : ''}">${ins.radar.last_crossing === 'in' ? 'In' : 'Out'}</div>
            </div>
          ` : nothing}
        </div>` : nothing}

        ${(ins.radar.zones || []).length > 0 ? html`
          <div class="insight-card">
            <div class="insight-title">LD2450 zones</div>
            ${ins.radar.zones.map((zone: any) => {
              const counts = [
                zone.target_count != null ? `${Math.round(zone.target_count)} total` : '',
                zone.still_target_count != null ? `${Math.round(zone.still_target_count)} still` : '',
                zone.moving_target_count != null ? `${Math.round(zone.moving_target_count)} moving` : '',
              ].filter(Boolean).join(' / ');
              return html`
                <div class="metric-row">
                  <span class="metric-label">Zone ${zone.zone}</span>
                  <span class="metric-value">${counts}</span>
                  <span class="status-badge ${zone.occupied ? 'ok' : ''}">${zone.occupied ? 'Occupied' : 'Empty'}</span>
                </div>
              `;
            })}
          </div>
        ` : nothing}

        <div class="insight-card" style="display: flex; align-items: center; justify-content: space-between; gap: 12px;">
          <div>
            <div style="font-size: 14px; font-weight: 600; color: var(--primary-text-color);">${this.hass.language?.startsWith('nl') ? 'Plattegrond' : 'Floorplan Designer'}</div>
            <div style="font-size: 12.5px; color: var(--secondary-text-color); margin-top: 2px;">Draw the room, place sensors and configure zones and entry lines for this device.</div>
          </div>
          <button class="designer-btn" @click=${() => this.dispatchEvent(new CustomEvent('navigate', { detail: { page: 'zones' } }))}>
            <ha-icon icon="mdi:floor-plan" style="--mdc-icon-size: 16px;"></ha-icon>
            Open
          </button>
        </div>
      ` : nothing}

      ${!water && !energy && !ins?.room && !ins?.radar && !(ins?.flows && Object.keys(ins.flows).length > 0) && ins && ins.configured !== false ? html`
        <div class="insight-card">
          <div class="insight-title">Live values</div>
          ${this._renderDeviceSensors(device)}
        </div>
      ` : nothing}
      `}
    `;
  }

  private _getProductConfig(productType?: string) {
    return PRODUCT_CONFIG[productType || ''] || {
      icon: 'mdi:devices',
      category: 'other',
      color: '#4361ee'
    };
  }

  private _renderProductIcon(config: ProductConfig) {
    return config.asset
      ? html`<span class="product-icon" style="--product-icon: url('${config.asset}')" aria-hidden="true"></span>`
      : html`<ha-icon icon="${config.icon}"></ha-icon>`;
  }

  private _integrationFeatures(productType?: string): string {
    switch (productType) {
      case 'waterp1meterkit':
        return 'water monitoring, leak detection, energy costs and insights';
      case 'watermeterkit':
      case 'waterflowkit':
        return 'water monitoring, leak detection and usage insights';
      case 'p1meterkit':
        return 'energy monitoring, dynamic tariffs, costs and smart schedules';
      case 'ultimatesensor':
      case 'ultimatesensor_mini':
      case 'ceilsense':
      case 'wallsense':
        return 'device insights and automations';
      default:
        return 'product insights and automations';
    }
  }

  // Entities that share a word with a measurement but do not measure the
  // room: configuration numbers (offsets, calibration) and the board's own
  // diagnostics, where "CPU temperature" would be read as room temperature.
  // "bmp" is the pressure sensor whose temperature is a die reading for
  // compensation, not room climate.
  private static readonly NON_MEASUREMENT_WORDS = [
    'offset', 'calibrat', 'cpu', 'esp32', 'chip_temp', 'internal_temp', 'board_temp', 'bmp',
  ];

  // A model without climate sensors (CeilSense Basic) has nothing to score,
  // so the whole block is hidden rather than showing an empty 0.0 / 10.
  private _hasRoomReadings(room: any): boolean {
    return room.score != null
      || room.illuminance != null
      || (room.metrics || []).some((metric: any) => metric.value != null);
  }

  private _getSensorEntity(entities: DeviceEntity[] | undefined, patterns: string[]): DeviceEntity | undefined {
    if (!entities) return undefined;
    const candidates = entities
      .filter(e =>
        (e.entity_id.startsWith('sensor.') || e.entity_id.startsWith('binary_sensor.')) &&
        !DashboardPage.NON_MEASUREMENT_WORDS.some(word => e.entity_id.toLowerCase().includes(word))
      )
      // Sorted so the choice never depends on entity-registry order, with
      // numeric sensors ahead of binary ones: a value tile must not fall
      // back to an on/off entity while a measurement exists.
      .sort((a, b) => {
        const rank = (id: string) => (id.startsWith('sensor.') ? 0 : 1);
        return rank(a.entity_id) - rank(b.entity_id) || a.entity_id.localeCompare(b.entity_id);
      });
    // Patterns are tried in order, so callers put the specific sensor chip
    // (scd41_temperature) before the generic name (temperature).
    for (const pattern of patterns) {
      const pat = pattern.toLowerCase();
      const exact = candidates.find(e => e.entity_id.toLowerCase().endsWith(`_${pat}`));
      if (exact) return exact;
    }
    // Partial matches must start on a word boundary, so a pattern cannot
    // match halfway through an unrelated word.
    for (const pattern of patterns) {
      const pat = pattern.toLowerCase();
      const partial = candidates.find(e => e.entity_id.toLowerCase().includes(`_${pat}`));
      if (partial) return partial;
    }
    return undefined;
  }

  private _getSensorValue(entities: DeviceEntity[] | undefined, pattern: string | string[]): string | null {
    const entity = this._getSensorEntity(entities, Array.isArray(pattern) ? pattern : [pattern]);
    if (!entity || !entity.state || entity.state === 'unavailable' || entity.state === 'unknown') return null;
    return entity.state;
  }

  private _getSensorNumber(entities: DeviceEntity[] | undefined, patterns: string[]): number | null {
    const entity = this._getSensorEntity(entities, patterns);
    if (!entity || !entity.state || entity.state === 'unavailable' || entity.state === 'unknown') return null;
    const value = Number(entity.state);
    return Number.isFinite(value) ? value : null;
  }

  private _getPowerWatts(entities: DeviceEntity[] | undefined, patterns: string[]): number | null {
    const entity = this._getSensorEntity(entities, patterns);
    if (!entity || !entity.state || entity.state === 'unavailable' || entity.state === 'unknown') return null;
    const value = Number(entity.state);
    if (!Number.isFinite(value)) return null;
    const unit = String(entity.attributes?.unit_of_measurement || '').toLowerCase();
    if (unit === 'mw') return value * 1000000;
    if (unit === 'kw') return value * 1000;
    return value;
  }

  private _getWaterLiters(entities: DeviceEntity[] | undefined, patterns: string[]): number | null {
    const entity = this._getSensorEntity(entities, patterns);
    if (!entity || !entity.state || entity.state === 'unavailable' || entity.state === 'unknown') return null;
    const value = Number(entity.state);
    if (!Number.isFinite(value)) return null;
    // Water sensors report the display unit the user picked for them.
    const unit = entity.attributes?.unit_of_measurement;
    return volumeToLiters(value, typeof unit === 'string' ? unit : undefined);
  }

  private _formatPowerMetric(watts: number | null): string {
    if (watts === null) return '-';
    const value = Math.abs(watts);
    if (value >= 1000) return `${(value / 1000).toFixed(value >= 10000 ? 1 : 2)} kW`;
    return `${Math.round(value)} W`;
  }

  private _formatEnergyMetric(kwh: number | null): string {
    if (kwh === null) return '-';
    const decimals = Math.abs(kwh) >= 100 ? 0 : Math.abs(kwh) >= 10 ? 1 : 2;
    return `${kwh.toFixed(decimals)} kWh`;
  }

  private _formatWaterMetric(liters: number | null): string {
    if (liters === null) return '-';
    return `${liters.toFixed(0)} L`;
  }

  private _sumAvailable(values: Array<number | null>): number | null {
    const available = values.filter((value): value is number => value !== null);
    return available.length ? available.reduce((total, value) => total + value, 0) : null;
  }

  private _formatValue(value: string | null, unit: string, decimals = 1): string {
    if (value === null) return '-';
    const num = parseFloat(value);
    if (isNaN(num)) return value;
    return `${num.toFixed(decimals)}${unit}`;
  }

  private _renderDeviceSensors(device: DeviceWithEntities) {
    const config = this._getProductConfig(device.product_type);
    const entities = device.entities || [];

    if (device.product_type === 'waterp1meterkit') {
      const flow = this._getSensorValue(entities, [
        'current_water_usage_cc', 'water_current_usage', 'current_flow_rate', 'flow_rate',
      ]);
      const waterToday = this._getWaterLiters(entities, [
        'usage_today_cc', 'water_daily_cc', 'today_usage', 'water_daily',
      ]);
      const netGrid = this._getPowerWatts(entities, ['net_grid_power_cc', 'net_grid_power']);
      const importedPower = this._getPowerWatts(entities, ['power_consumed']);
      const exportedPower = this._getPowerWatts(entities, ['power_produced']);
      const gridPower = netGrid ?? (importedPower === null && exportedPower === null
        ? null
        : (importedPower || 0) - (exportedPower || 0));
      const energyToday = this._sumAvailable([
        this._getSensorNumber(entities, ['energy_daily_t1_cc']),
        this._getSensorNumber(entities, ['energy_daily_t2_cc']),
      ]);
      const energyTotal = this._sumAvailable([
        this._getSensorNumber(entities, ['energy_consumed_tariff_1']),
        this._getSensorNumber(entities, ['energy_consumed_tariff_2']),
      ]);
      const shownEnergy = energyToday ?? energyTotal;

      return html`
        <div class="sensor-grid combined">
          <div class="sensor-item water-metric">
            <ha-icon class="sensor-icon" icon="mdi:water"></ha-icon>
            <span class="sensor-value">${this._formatValue(flow, ' L/m')}</span>
            <div class="sensor-label">${panelText(this.hass, 'Flow')}</div>
          </div>
          <div class="sensor-item water-metric">
            <ha-icon class="sensor-icon" icon="mdi:calendar-today"></ha-icon>
            <span class="sensor-value">${this._formatWaterMetric(waterToday)}</span>
            <div class="sensor-label">Water today</div>
          </div>
          <div class="sensor-item energy-metric">
            <ha-icon class="sensor-icon" icon=${gridPower !== null && gridPower < 0 ? 'mdi:transmission-tower-export' : 'mdi:transmission-tower-import'}></ha-icon>
            <span class="sensor-value">${this._formatPowerMetric(gridPower)}</span>
            <div class="sensor-label">${gridPower !== null && gridPower < 0 ? 'Export now' : 'Import now'}</div>
          </div>
          <div class="sensor-item energy-metric">
            <ha-icon class="sensor-icon" icon="mdi:lightning-bolt"></ha-icon>
            <span class="sensor-value">${this._formatEnergyMetric(shownEnergy)}</span>
            <div class="sensor-label">${energyToday !== null ? 'Energy today' : 'Energy total'}</div>
          </div>
        </div>
      `;
    }

    if (config.category === 'water') {
      // Our own live-flow sensor first, then the firmware one; the generic
      // "flow" fallback also matches leak and duration entities.
      const flow = this._getSensorValue(entities, ['current_water_usage_cc', 'water_current_usage', 'flow_rate', 'flow']);
      const total = this._getSensorValue(entities, ['water_meter_total', 'water_total_consumption', 'total_consumption', 'total']);
      const daily = this._getWaterLiters(entities, ['water_daily_cc', 'usage_today_cc', 'daily']);

      return html`
        <div class="sensor-grid">
          <div class="sensor-item water-metric">
            <ha-icon class="sensor-icon" icon="mdi:water"></ha-icon>
            <span class="sensor-value">${this._formatValue(flow, ' L/m')}</span>
            <div class="sensor-label">Flow</div>
          </div>
          <div class="sensor-item water-metric">
            <ha-icon class="sensor-icon" icon="mdi:counter"></ha-icon>
            <span class="sensor-value">${this._formatValue(total, ' L', 0)}</span>
            <div class="sensor-label">${panelText(this.hass, 'Total')}</div>
          </div>
          <div class="sensor-item water-metric">
            <ha-icon class="sensor-icon" icon="mdi:calendar-today"></ha-icon>
            <span class="sensor-value">${this._formatWaterMetric(daily)}</span>
            <div class="sensor-label">${panelText(this.hass, 'Today')}</div>
          </div>
        </div>
      `;
    }

    if (config.category === 'sensor') {
      // Climate sensor first: our devices also expose board diagnostics and
      // other chips whose entity ids end in the same word.
      const temp = this._getSensorValue(entities, [
        'scd41_temperature', 'scd4x_temperature', 'sht4x_temperature', 'bme280_temperature', 'temperature',
      ]);
      const humidity = this._getSensorValue(entities, [
        'scd41_humidity', 'scd4x_humidity', 'sht4x_humidity', 'bme280_humidity', 'humidity',
      ]);
      const co2 = this._getSensorValue(entities, ['scd41_co2', 'scd4x_co2', 'co2']);
      const illuminance = this._getSensorValue(entities, ['bh1750_illuminance', 'illuminance', 'lux']);
      const presence = this._getSensorValue(entities, 'presence') || this._getSensorValue(entities, 'occupancy');

      const sensors: { icon: string; value: string; label: string; metricClass: string }[] = [];
      if (temp) sensors.push({ icon: 'mdi:thermometer', value: this._formatValue(temp, '°C'), label: panelText(this.hass, 'Temp'), metricClass: 'temperature-metric' });
      if (humidity) sensors.push({ icon: 'mdi:water-percent', value: this._formatValue(humidity, '%', 0), label: panelText(this.hass, 'Humidity'), metricClass: 'humidity-metric' });
      if (co2) sensors.push({ icon: 'mdi:molecule-co2', value: this._formatValue(co2, ' ppm', 0), label: 'CO₂', metricClass: 'air-metric' });
      if (illuminance) sensors.push({ icon: 'mdi:brightness-6', value: this._formatValue(illuminance, ' lx', 0), label: panelText(this.hass, 'Light'), metricClass: 'light-metric' });
      if (presence) sensors.push({ icon: 'mdi:motion-sensor', value: panelText(this.hass, presence === 'on' ? 'Yes' : 'No'), label: panelText(this.hass, 'Motion'), metricClass: 'presence-metric' });

      const displaySensors = sensors.slice(0, 3);
      if (displaySensors.length === 0) {
        return html`
          <div class="sensor-grid">
            <div class="sensor-item" style="grid-column: span 3;">
              <span class="sensor-value">${device.entity_count}</span>
              <div class="sensor-label">${panelText(this.hass, 'Entities')}</div>
            </div>
          </div>
        `;
      }

      return html`
        <div class="sensor-grid">
          ${displaySensors.map(s => html`
            <div class="sensor-item ${s.metricClass}">
              <ha-icon class="sensor-icon" icon="${s.icon}"></ha-icon>
              <span class="sensor-value">${s.value}</span>
              <div class="sensor-label">${s.label}</div>
            </div>
          `)}
        </div>
      `;
    }

    if (config.category === 'energy') {
      // Named entities first: a meter exposes several ids containing "power"
      // (fuse headroom, standby, per phase) and "energy" (a Luxembourg-only
      // DSMR field), which must not win from the actual consumption.
      // The DSMR power sensors report kilowatts, so read them through the
      // unit-aware helper instead of printing the raw state as watts.
      const power = this._getPowerWatts(entities, ['power_consumed', 'net_grid_power_cc', 'power']);
      const energy = this._getSensorValue(entities, ['energy_consumed_tariff_1', 'energy_consumed', 'energy'])
        || this._getSensorValue(entities, ['water_total_consumption', 'total_consumption', 'total']);
      const voltage = this._getSensorValue(entities, ['voltage_phase_1', 'voltage']);

      return html`
        <div class="sensor-grid">
          <div class="sensor-item energy-metric">
            <ha-icon class="sensor-icon" icon="mdi:flash"></ha-icon>
            <span class="sensor-value">${this._formatPowerMetric(power)}</span>
            <div class="sensor-label">${panelText(this.hass, power !== null && power < 0 ? 'Export now' : 'Power')}</div>
          </div>
          <div class="sensor-item energy-metric">
            <ha-icon class="sensor-icon" icon="mdi:lightning-bolt"></ha-icon>
            <span class="sensor-value">${this._formatValue(energy, ' kWh')}</span>
            <div class="sensor-label">${panelText(this.hass, 'Energy')}</div>
          </div>
          <div class="sensor-item voltage-metric">
            <ha-icon class="sensor-icon" icon="mdi:sine-wave"></ha-icon>
            <span class="sensor-value">${this._formatValue(voltage, ' V', 0)}</span>
            <div class="sensor-label">${panelText(this.hass, 'Voltage')}</div>
          </div>
        </div>
      `;
    }

    return html`
      <div class="sensor-grid">
        <div class="sensor-item" style="grid-column: span 3;">
          <span class="sensor-value">${device.entity_count}</span>
          <div class="sensor-label">${panelText(this.hass, 'Entities')}</div>
        </div>
      </div>
    `;
  }

  private _renderRemoveDialog() {
    const device = this._removeDevice;
    if (!device) return nothing;
    const linked = device.integration_linked !== false;
    const hasEsphome = device.esphome_configured !== false;
    const hideRemoval = this._removeMode === 'hide';
    const fullRemoval = this._removeMode === 'full';

    return html`
      <div
        class="remove-backdrop"
        @click=${this._closeRemoveDialog}
        @keydown=${this._handleRemoveDialogKeydown}
      >
        <section
          class="remove-dialog"
          role="dialog"
          aria-modal="true"
          aria-labelledby="remove-dialog-title"
          aria-describedby="remove-dialog-description"
          @click=${(event: Event) => event.stopPropagation()}
        >
          <div class="remove-head">
            <span class="remove-head-icon"><ha-icon icon="mdi:delete-outline"></ha-icon></span>
            <div class="remove-head-copy">
              <h2 class="remove-title" id="remove-dialog-title">${panelText(this.hass, 'Remove {name}?', { name: device.name })}</h2>
              <div class="remove-subtitle">Choose whether to hide, unlink or fully remove this device.</div>
            </div>
            <button
              class="remove-close"
              type="button"
              aria-label="Close"
              ?disabled=${this._removeBusy}
              @click=${this._closeRemoveDialog}
            ><ha-icon icon="mdi:close"></ha-icon></button>
          </div>

          <div class="remove-body">
            <p class="remove-intro" id="remove-dialog-description">
              Hiding is the safest option: it only removes the device from this dashboard. Complete removal also deletes its ESPHome configuration from Home Assistant.
            </p>
            <div class="remove-options" role="radiogroup" aria-label="Removal scope">
              <label class="remove-option ${hideRemoval ? 'selected' : ''} ${!hasEsphome ? 'disabled' : ''}">
                <input
                  type="radio"
                  name="device-removal-mode"
                  value="hide"
                  .checked=${hideRemoval}
                  ?disabled=${!hasEsphome || this._removeBusy}
                  @change=${() => this._setRemoveMode('hide')}
                >
                <span class="remove-option-icon"><ha-icon icon="mdi:eye-off-outline"></ha-icon></span>
                <span class="remove-option-copy">
                  <span class="remove-option-title">Hide from SmartHomeShop</span>
                  <span class="remove-option-desc">
                    Remove the SmartHomeShop link and hide this card. ESPHome, original entities, automations and recorder history stay unchanged. You can restore it later.
                  </span>
                </span>
              </label>

              <label class="remove-option ${this._removeMode === 'unlink' ? 'selected' : ''} ${!linked ? 'disabled' : ''}">
                <input
                  type="radio"
                  name="device-removal-mode"
                  value="unlink"
                  .checked=${this._removeMode === 'unlink'}
                  ?disabled=${!linked || this._removeBusy}
                  @change=${() => this._setRemoveMode('unlink')}
                >
                <span class="remove-option-icon"><ha-icon icon="mdi:link-variant-off"></ha-icon></span>
                <span class="remove-option-copy">
                  <span class="remove-option-title">Only unlink SmartHomeShop</span>
                  <span class="remove-option-desc">
                    ${linked
                      ? 'Remove SmartHomeShop settings and derived entities. The ESPHome device and its original entities stay in Home Assistant.'
                      : 'This device is already not linked to the SmartHomeShop integration.'}
                  </span>
                </span>
              </label>

              <label class="remove-option danger ${this._removeMode === 'full' ? 'selected' : ''} ${!hasEsphome ? 'disabled' : ''}">
                <input
                  type="radio"
                  name="device-removal-mode"
                  value="full"
                  .checked=${this._removeMode === 'full'}
                  ?disabled=${!hasEsphome || this._removeBusy}
                  @change=${() => this._setRemoveMode('full')}
                >
                <span class="remove-option-icon"><ha-icon icon="mdi:delete-forever-outline"></ha-icon></span>
                <span class="remove-option-copy">
                  <span class="remove-option-title">Remove completely from Home Assistant</span>
                  <span class="remove-option-desc">
                    ${hasEsphome
                      ? 'Remove both the SmartHomeShop link and ESPHome configuration. This does not erase the firmware or delete the node from the ESPHome dashboard.'
                      : 'No ESPHome configuration is attached to this device, so complete removal is unavailable here.'}
                  </span>
                </span>
              </label>
            </div>

            ${fullRemoval ? html`
              <div class="remove-warning danger" role="alert">
                <ha-icon icon="mdi:alert-outline"></ha-icon>
                <span>
                  All live entities from this device disappear from Home Assistant. Cards and automations that reference them stop working. Recorder history may remain until Home Assistant purges it.
                </span>
              </div>
              <div class="remove-confirm">
                <label for="remove-device-confirm">
                  ${panelText(this.hass, 'Type')} <code>${device.name}</code> ${panelText(this.hass, 'to confirm permanent removal')}
                </label>
                <input
                  id="remove-device-confirm"
                  type="text"
                  autocomplete="off"
                  spellcheck="false"
                  .value=${this._removeConfirm}
                  ?disabled=${this._removeBusy}
                  @input=${(event: Event) => { this._removeConfirm = (event.target as HTMLInputElement).value; }}
                >
              </div>
            ` : hideRemoval ? html`
              <div class="remove-warning">
                <ha-icon icon="mdi:information-outline"></ha-icon>
                <span>
                  This is reversible. Use "Hidden devices" below the device list to show it again. Nothing is removed from ESPHome.
                </span>
              </div>
            ` : html`
              <div class="remove-warning">
                <ha-icon icon="mdi:information-outline"></ha-icon>
                <span>
                  The device stays visible here as "Not linked" because ESPHome still supplies it. You can link it to SmartHomeShop again later.
                </span>
              </div>
            `}

            ${this._removeError ? html`<div class="remove-error" role="alert">${this._removeError}</div>` : nothing}
          </div>

          <div class="remove-foot">
            <button class="remove-btn cancel" type="button" ?disabled=${this._removeBusy} @click=${this._closeRemoveDialog}>Cancel</button>
            <button
              class="remove-btn confirm ${fullRemoval ? 'danger' : ''}"
              type="button"
              ?disabled=${!this._canConfirmRemoval()}
              @click=${this._confirmDeviceRemoval}
            >
              ${this._removeBusy
                ? 'Removing...'
                : fullRemoval
                  ? 'Remove from Home Assistant'
                  : hideRemoval
                    ? 'Hide from SmartHomeShop'
                    : 'Unlink SmartHomeShop'}
            </button>
          </div>
        </section>
      </div>
    `;
  }

  protected render() {
    if (this._loading) {
      return html`
        <div class="loading" role="status" aria-live="polite">
          <ha-circular-progress active></ha-circular-progress>
          <span class="loading-text">${panelText(this.hass, 'Loading devices...')}</span>
        </div>
      `;
    }

    if (this._detailDevice) {
      return this._renderDetail();
    }

    if (this._loadError && this._devices.length === 0) {
      return html`
        <div class="empty-state error" role="alert">
          <ha-icon icon="mdi:cloud-alert-outline"></ha-icon>
          <h3>${this._loadError}</h3>
          <p>${panelText(this.hass, 'Check the Home Assistant connection and try again.')}</p>
          <button class="clear-filters" type="button" @click=${() => this._loadDevices()}>
            ${panelText(this.hass, 'Try again')}
          </button>
        </div>
      `;
    }

    const activeFilter = this._deviceFilter || 'all';
    const deviceSummary = summarizeDevices(this._devices);
    const visibleDevices = filterAndSortDevices(this._devices, this._deviceQuery, activeFilter);
    const filterOptions: Array<{ value: DeviceFilter; label: string; count: number }> = [
      { value: 'all', label: panelText(this.hass, 'All'), count: deviceSummary.total },
      { value: 'online', label: panelText(this.hass, 'Online'), count: deviceSummary.online },
      { value: 'offline', label: panelText(this.hass, 'Offline'), count: deviceSummary.offline },
      { value: 'unlinked', label: panelText(this.hass, 'Not linked'), count: deviceSummary.unlinked },
    ];

    return html`
      ${this._devices.length === 0 && this._hiddenDevices.length === 0 ? html`
        <div class="empty-state">
          <ha-icon icon="mdi:package-variant"></ha-icon>
          <h3>${panelText(this.hass, 'No SmartHomeShop devices found')}</h3>
          <p>${panelText(this.hass, 'Connect your SmartHomeShop.io devices via ESPHome, then add this integration via Settings → Devices & Services')}</p>
        </div>
      ` : html`
        <!-- Devices Section -->
        <div class="section-header">
          <h2 class="section-title">
            ${panelText(this.hass, 'Devices')}
            <span class="section-count">${this._devices.length}</span>
          </h2>
          <a href="https://smarthomeshop.io" target="_blank" rel="noopener" class="shop-link">
            smarthomeshop.io
            <ha-icon icon="mdi:open-in-new"></ha-icon>
          </a>
        </div>

        ${this._removalNotice ? html`
          <div class="removal-notice" role="status">
            <ha-icon icon="mdi:check-circle-outline"></ha-icon>
            <span class="notice-copy">${this._removalNotice}</span>
            <button class="notice-close" type="button" aria-label="Dismiss" @click=${() => { this._removalNotice = ''; }}>
              <ha-icon icon="mdi:close"></ha-icon>
            </button>
          </div>
        ` : nothing}

        ${this._loadError ? html`
          <div class="load-warning" role="alert">
            <ha-icon icon="mdi:cloud-alert-outline" aria-hidden="true"></ha-icon>
            <div class="load-warning-copy">
              <strong>${this._loadError}</strong>
              <span>${panelText(this.hass, 'Existing device data is still shown. Check the connection and try again.')}</span>
            </div>
            <button type="button" @click=${() => this._loadDevices()}>
              ${panelText(this.hass, 'Try again')}
            </button>
          </div>
        ` : nothing}

        <div class="device-toolbar" aria-label=${panelText(this.hass, 'Device filters')}>
          <label class="device-search">
            <ha-icon icon="mdi:magnify" aria-hidden="true"></ha-icon>
            <input
              type="search"
              autocomplete="off"
              .value=${this._deviceQuery}
              placeholder=${panelText(this.hass, 'Search devices')}
              aria-label=${panelText(this.hass, 'Search devices')}
              @input=${(event: Event) => { this._deviceQuery = (event.target as HTMLInputElement).value; }}
            >
          </label>
          <button
            class="refresh-devices"
            type="button"
            ?disabled=${this._refreshing}
            aria-label=${panelText(this.hass, 'Refresh devices')}
            @click=${() => this._loadDevices()}
          >
            ${this._refreshing
              ? html`<ha-circular-progress active size="small"></ha-circular-progress>${panelText(this.hass, 'Refreshing...')}`
              : html`<ha-icon icon="mdi:refresh"></ha-icon>${panelText(this.hass, 'Refresh')}`}
          </button>
          <div class="device-filter-row" role="group" aria-label=${panelText(this.hass, 'Filter devices by status')}>
            ${filterOptions.map(option => html`
              <button
                class="device-filter"
                type="button"
                aria-pressed=${activeFilter === option.value ? 'true' : 'false'}
                @click=${() => this._setDeviceFilter(option.value)}
              >
                <span>${option.label}</span>
                <span class="filter-count">${option.count}</span>
              </button>
            `)}
            <span class="filter-result" role="status" aria-live="polite">
              ${panelText(this.hass, 'Showing {shown} of {total} devices', {
                shown: visibleDevices.length,
                total: deviceSummary.total,
              })}
            </span>
          </div>
        </div>

        ${activeFilter === 'online' && !this._deviceQuery && deviceSummary.offline > 0 ? html`
          <div class="active-first-note" role="note">
            <ha-icon icon="mdi:information-outline" aria-hidden="true"></ha-icon>
            <span>${panelText(this.hass, 'Showing online devices first. {count} offline devices are hidden; choose All to view them.', { count: deviceSummary.offline })}</span>
          </div>
        ` : nothing}

        ${visibleDevices.length ? html`<div class="devices-grid">
          ${visibleDevices.map(device => {
            const config = this._getProductConfig(device.product_type);
            return html`
              <div
                class="device-card ${this.selectedDeviceId === device.id ? 'selected' : ''} ${device.online === false ? 'offline' : ''}"
              >
                <button
                  class="device-open"
                  type="button"
                  aria-label=${panelText(this.hass, 'Open {name}', { name: device.name })}
                  @click=${() => { this._selectDevice(device); this._openDetail(device); }}
                ></button>
                <div class="device-header">
                  <div class="device-icon" style="background: ${config.color}1f; color: ${config.color}">
                    ${this._renderProductIcon(config)}
                  </div>
                  <div class="device-info">
                    <h3 class="device-name" data-i18n-ignore>${device.name}</h3>
                    <div class="device-type">
                      <span class="device-type-badge ${config.category}">${panelText(this.hass, config.category)}</span>
                      ${device.product_type === 'waterp1meterkit' ? html`
                        <span class="device-type-badge energy">${panelText(this.hass, 'energy')}</span>
                      ` : nothing}
                      ${device.integration_linked === false ? html`
                        <span class="device-type-badge unlinked">${panelText(this.hass, 'not linked')}</span>
                      ` : nothing}
                      ${device.product_name || panelText(this.hass, 'Unknown')}
                    </div>
                  </div>
                  ${device.online === false ? html`
                    <div style="text-align: right;">
                      <span class="offline-badge">${panelText(this.hass, 'Offline')}</span>
                      ${device.last_seen ? html`
                        <div class="last-seen" title=${new Date(device.last_seen).toLocaleString()}>
                          ${this._relativeTime(device.last_seen)}
                        </div>
                      ` : nothing}
                    </div>
                  ` : html`<span class="online-dot" title=${panelText(this.hass, 'Online')}></span>`}
                </div>
                ${this._renderDeviceSensors(device)}
                ${this.hass.user?.is_admin ? html`
                  <button
                    class="device-remove"
                    type="button"
                    title="Remove device"
                    aria-label=${panelText(this.hass, 'Remove {name}', { name: device.name })}
                    @click=${(event: Event) => this._openRemoveDialog(event, device)}
                  ><ha-icon icon="mdi:delete-outline"></ha-icon></button>
                ` : nothing}
              </div>
            `;
          })}
        </div>` : html`
          <div class="empty-state compact">
            <ha-icon icon="mdi:filter-off-outline"></ha-icon>
            <h3>${panelText(this.hass, 'No devices match these filters')}</h3>
            <p>${panelText(this.hass, 'Try another search or show all devices.')}</p>
            <button class="clear-filters" type="button" @click=${this._clearDeviceFilters}>
              ${panelText(this.hass, 'Clear search and filters')}
            </button>
          </div>
        `}

        ${this.hass.user?.is_admin && this._hiddenDevices.length ? html`
          <details class="hidden-devices">
            <summary>
              <ha-icon icon="mdi:eye-off-outline"></ha-icon>
              ${panelText(this.hass, 'Hidden devices')} (${this._hiddenDevices.length})
            </summary>
            ${this._hiddenDevices.map(device => html`
              <div class="hidden-device-row">
                <div class="hidden-device-copy">
                  <div class="hidden-device-name" data-i18n-ignore>${device.name}</div>
                  <div class="hidden-device-detail"><span data-i18n-ignore>${device.product_name || device.model || 'SmartHomeShop device'}</span> · ESPHome remains connected</div>
                </div>
                <button
                  class="restore-device"
                  type="button"
                  aria-label=${panelText(this.hass, 'Show {name} in SmartHomeShop again', { name: device.name })}
                  @click=${() => this._restoreHiddenDevice(device)}
                >
                  <ha-icon icon="mdi:eye-outline"></ha-icon>
                  Show again
                </button>
              </div>
            `)}
          </details>
        ` : nothing}
      `}

      <shs-air-advice .hass=${this.hass}></shs-air-advice>

      <!-- Tools -->
      <div class="section-header">
        <h2 class="section-title">${panelText(this.hass, 'Tools')}</h2>
      </div>
      <div class="tools-list">
        <button class="tool-row" @click=${() => this._navigateTo('zones')}>
          <span class="tool-icon"><ha-icon icon="mdi:floor-plan"></ha-icon></span>
          <span class="tool-text">
            <span class="tool-title">${this.hass.language?.startsWith('nl') ? 'Plattegrond' : 'Floorplan Designer'}</span>
            <p class="tool-desc">${this.hass.language?.startsWith('nl') ? 'Teken je woning, plaats je sensoren en bekijk live detecties.' : 'Draw your home, place your sensors and see live detections.'}</p>
          </span>
          <ha-icon class="tool-chevron" icon="mdi:chevron-right"></ha-icon>
        </button>
        <button class="tool-row" @click=${() => this._navigateTo('energy')}>
          <span class="tool-icon energy"><ha-icon icon="mdi:lightning-bolt"></ha-icon></span>
          <span class="tool-text">
            <span class="tool-title">${panelText(this.hass, 'Energy')}</span>
            <p class="tool-desc">${panelText(this.hass, 'Monitor live energy, dynamic prices, solar, batteries and smart control')}</p>
          </span>
          <ha-icon class="tool-chevron" icon="mdi:chevron-right"></ha-icon>
        </button>
      </div>

      ${this._renderRemoveDialog()}
    `;
  }

}

if (!customElements.get('shs-dashboard-page')) {
  customElements.define('shs-dashboard-page', DashboardPage);
}
