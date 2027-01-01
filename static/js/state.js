/* Shared UI state. */
export const state = {
  view: "activity",
  servers: [],
  selectedServerId: null,
  wsTab: "dashboard",
  selectedService: null,
  detail: null,
  services: null,
  history: null,
  database: null,
  owners: null,
  protocol: "awg",
  loading: false,
  currentConfig: null,
  refreshWorkspace: null,
};

export const $ = (id) => document.getElementById(id);
