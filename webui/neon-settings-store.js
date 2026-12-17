/**
 * Neon Intelligence settings store.
 *
 * Loads /api/plugins/neon_intelligence/models: the models this Surplus key offers
 * (Surplus filters /v1/models per key), their advertised effort levels, and the
 * surplus_intelligence dependency state. Holds no credentials.
 */
import { createStore } from "/js/AlpineStore.js";
import * as api from "/js/api.js";

const ENDPOINT = "plugins/neon_intelligence/models";

const model = {
  loading: false,
  loaded: false,
  state: "",
  message: "",
  note: "",
  models: [],
  preselect: [],
  dependency: "",
  dependencyMessage: "",

  async load(force = false) {
    this.loading = true;
    this.unsavedPreselect = false;
    try {
      const r = await api.callJsonApi(ENDPOINT, { force });
      this.state = r?.state || "unknown";
      this.message = r?.message || "";
      this.note = r?.note || "";
      this.models = Array.isArray(r?.models) ? r.models : [];
      this.preselect = Array.isArray(r?.preselect) ? r.preselect : [];
      this.dependency = r?.dependency || "unknown";
      this.dependencyMessage = r?.dependency_message || "";
    } catch (_e) {
      this.state = "unknown";
      this.message = "Model list unavailable.";
    } finally {
      this.loading = false;
      this.loaded = true;
    }
  },

  // True while a preselection exists only in the pane and has not been saved.
  // The framework snapshots settings before prepare() runs, so without a notice
  // the pane looks applied while config.json is still empty and the hook is idle.
  unsavedPreselect: false,

  // Prepare config fields and apply the gemini-4-neon preselection once, only
  // when the user has never chosen models and the key actually offers it.
  // Safe to call repeatedly (x-effect); waits until the model list has loaded.
  prepare(config) {
    if (!config || !this.loaded) return;
    if (!Array.isArray(config.compat_models)) config.compat_models = [];
    if (!config.efforts || typeof config.efforts !== "object") config.efforts = {};
    if (config.compat_models.length === 0 && !config._neon_preselected && this.preselect.length) {
      config.compat_models = [...this.preselect];
      // Persisted with config so an explicit empty selection is never re-filled.
      config._neon_preselected = true;
      this.unsavedPreselect = true;
    }
  },

  isSelected(config, id) {
    return Array.isArray(config?.compat_models) && config.compat_models.includes(id);
  },

  toggle(config, id) {
    const list = Array.isArray(config.compat_models) ? [...config.compat_models] : [];
    const i = list.indexOf(id);
    if (i >= 0) list.splice(i, 1);
    else list.push(id);
    config.compat_models = list;
    config._neon_preselected = true;
  },

  // Effort shown in the select: stored if still advertised, else the fallback the hook sends when no preset or composer level applies.
  effortFor(config, m) {
    const stored = config?.efforts?.[m.id];
    return m.supported_efforts.includes(stored) ? stored : m.resolved_effort || "";
  },

  setEffort(config, m, level) {
    config.efforts = { ...(config.efforts || {}), [m.id]: level };
  },

  hasEfforts(m) {
    return Array.isArray(m?.supported_efforts) && m.supported_efforts.length > 0;
  },

  // Mirrors visor_service.thresholds(): invalid values or red >= green make the
  // server fall back to $100 / $25, so warn before the user saves them.
  thresholdError(config) {
    if (!config) return "";
    const green = Number(config.threshold_green_usd);
    const red = Number(config.threshold_red_usd);
    const valid = (v, raw) => raw !== "" && raw !== null && raw !== undefined && Number.isFinite(v) && v >= 0;
    if (!valid(green, config.threshold_green_usd) || !valid(red, config.threshold_red_usd)) {
      return "Thresholds must be numbers of 0 or more. Until fixed, the visor uses $100 green / $25 red.";
    }
    if (red >= green) {
      return "The red threshold must be below the green threshold. Until fixed, the visor uses $100 green / $25 red.";
    }
    return "";
  },
};

export const store = createStore("neonSettings", model);
