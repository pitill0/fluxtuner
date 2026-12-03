/*
 * SPDX-License-Identifier: LicenseRef-FluxTuner-Web-NC
 */

export function escapeHtml(value) {
  return String(value ?? "").replace(/[&<>"']/g, (char) => {
    const replacements = {
      "&": "&amp;",
      "<": "&lt;",
      ">": "&gt;",
      '"': "&quot;",
      "'": "&#039;",
    };

    return replacements[char];
  });
}

export function safeExternalUrl(value) {
  const rawUrl = String(value || "").trim();
  if (!rawUrl) return "";

  if (!/^https?:\/\//i.test(rawUrl)) return "";

  try {
    const parsed = new URL(rawUrl);
    if (!["http:", "https:"].includes(parsed.protocol)) return "";
    return parsed.href;
  } catch {
    return "";
  }
}

export function stationUrl(station) {
  return safeExternalUrl(station.url_resolved || station.url || "");
}

export function stationHomepage(station) {
  return safeExternalUrl(station.homepage || "");
}

export function stationTags(station) {
  const tags = String(station.tags || "").trim();
  if (!tags) return "";
  return tags.split(",").slice(0, 8).join(", ");
}

export function formatDisplayDateTime(value) {
  if (!value) return "unknown";

  const parsed = new Date(value);
  if (Number.isNaN(parsed.getTime())) return "unknown";

  return parsed.toLocaleString();
}

export function descriptionButtonPayload(station) {
  return escapeHtml(JSON.stringify({
    station_id: station.station_id,
    url: station.url,
    url_resolved: station.url_resolved,
    owner_name: station.owner_name,
    owner_homepage: station.owner_homepage,
    description_missing: station.description_missing,
    catalog_name_fixed: Boolean(station.catalog_memberships?.length),
    unverified_history_name: station.description_missing ? station.unverified_history_name : undefined,
  }));
}

export function stationButtonPayload(station) {
  const actionStation = { ...station };
  delete actionStation.artwork_ref;
  delete actionStation.discovery_sources;
  delete actionStation.catalog_memberships;
  delete actionStation.unverified_history_name;
  return escapeHtml(JSON.stringify(actionStation));
}
