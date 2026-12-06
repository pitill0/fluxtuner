/*
 * SPDX-License-Identifier: LicenseRef-FluxTuner-Web-NC
 */

import {
  descriptionButtonPayload,
  escapeHtml,
  formatDisplayDateTime,
  stationButtonPayload,
  stationHomepage,
  stationTags,
  stationUrl,
} from "./stations.js";

export function discoveryMarkup(station, options) {
  const fields = [
    ["discovery_sources", "search.found_in", "Found in"],
    ["catalog_memberships", "search.catalog_membership", "Catalog membership"],
  ];
  return fields.map(([field, key, fallback]) => {
    if (!Array.isArray(station[field])) return "";
    const labels = Array.from(options).filter(option => station[field].includes(option.value));
    if (!labels.length) return "";
    const names = labels.map(option => `<span data-station-i18n="${escapeHtml(option.dataset.i18n)}">${escapeHtml(option.dataset.sourceLabel)}</span>`).join(", ");
    return `<p class="station-tags"><span data-station-i18n="${key}">${fallback}</span>: ${names}</p>`;
  }).join("");
}

export function createStationRenderer({
  renderState,
  presentation,
  onPlayStation,
  onAddFavorite,
  onRemoveFavorite,
  onRestoreDescription,
  onAddToPlaylist,
  onRemoveFromPlaylist,
  onShareStation,
  onExportStation,
  onTogglePublication,
  onStationActionError,
}) {
  function currentRenderState() {
    return renderState?.() || {};
  }

  function renderStation(station) {
    const { currentUser, currentView } = currentRenderState();
    const streamUrl = stationUrl(station);
    const homepage = stationHomepage(station);
    const tags = stationTags(station);
    const playCount = Number(station.play_count || 0);
    const lastPlayedAt = formatDisplayDateTime(station.last_played_at);
    const favoriteTags = Array.isArray(station.favorite_tags) ? station.favorite_tags : [];
    const historyLabel = currentUser && ["favorites", "playlist"].includes(currentView) &&
      !station.custom_name && (!station.name || station.name.toLowerCase() === "unknown station") &&
      typeof station.unverified_history_name === "string" && station.unverified_history_name.trim()
      ? station.unverified_history_name : "";
    const stationName = String(historyLabel || station.custom_name || station.name || "Unknown station");
    const publicationId = Number(station.station_id);
    const canManagePublication = currentUser && currentView === "favorites" &&
      Number.isSafeInteger(publicationId) && publicationId > 0;
    const publicationBlocked = canManagePublication && !station.published && !station.publication_eligible;
    const publicationReasonId = `publication-reason-${publicationId}`;
    const descriptionBlocked = publicationBlocked && station.description_missing;
    const urlBlocked = publicationBlocked && (station.url_publishable === false || !descriptionBlocked);
    const artworkRef = typeof station.artwork_ref === "string" ? station.artwork_ref : "";
    const artworkUrl = artworkRef.length <= 4096 && /^v1\.[0-9]+\.[A-Za-z0-9_-]+\.[a-f0-9]{64}$/.test(artworkRef)
      ? `/api/artwork/${encodeURIComponent(artworkRef)}`
      : "";

    return `
      <article class="station-card" data-station-card>
        <header>
          <div class="station-identity">
            <span class="station-artwork" aria-hidden="true">
              <span class="station-artwork-fallback">${escapeHtml(stationName.trim().charAt(0).toUpperCase() || "♫")}</span>
              ${artworkUrl ? `<img data-station-artwork src="${artworkUrl}" alt="" loading="lazy" decoding="async" referrerpolicy="no-referrer">` : ""}
            </span>
            <h3${historyLabel || station.custom_name || (station.name && station.name !== "Unknown station") ? "" : ' data-station-i18n="station.unknown_station"'}>${escapeHtml(stationName)}</h3>
          </div>
          <div class="station-meta">
            <span${(station.country && station.country !== "Unknown") ? "" : ' data-station-i18n="station.unknown"'}>${escapeHtml(station.country || "Unknown")}</span>
            <span${station.codec ? "" : ' data-station-i18n="station.unknown_codec"'}>${escapeHtml(station.codec || "Unknown codec")}</span>
            <span>${Number(station.bitrate || 0)} kbps</span>
            ${playCount ? `<span data-station-play-count="${playCount}">${playCount} play${playCount === 1 ? "" : "s"}</span>` : ""}
            ${favoriteTags.length ? `<span>${escapeHtml(favoriteTags.join(", "))}</span>` : ""}
          </div>
        </header>

        ${
          tags
            ? `<p class="station-tags">${escapeHtml(tags)}</p>`
            : '<p class="station-tags" data-station-i18n="station.no_tags">No tags available.</p>'
        }

        ${
          lastPlayedAt !== "unknown"
            ? `<p class="station-tags" data-station-last-played="${escapeHtml(station.last_played_at)}">Last played: ${escapeHtml(lastPlayedAt)}</p>`
            : ""
        }

        ${(station.discovery_sources || station.catalog_memberships) ? discoveryMarkup(station, document.querySelectorAll('select[name="source"] option')) : ""}

        ${historyLabel ? '<p class="station-tags" data-history-display-warning data-station-i18n="station.history_name_warning">Unverified name from your playback history. It may be incorrect or misleading. Review before saving.</p>' : ""}
        ${station.publication_revoked && currentView === "favorites" ? '<p role="status" data-station-i18n="station.publication_revoked">Publication withdrawn. Review the description before publishing again.</p>' : ""}
        ${publicationBlocked ? `<p class="station-tags" id="${publicationReasonId}" data-publication-reasons>${descriptionBlocked ? '<span data-station-i18n="station.publication_missing_description">A station description is required before publication.</span>' : ""}${descriptionBlocked && urlBlocked ? " " : ""}${urlBlocked ? '<span data-station-i18n="station.not_public">This stream URL cannot be made public.</span>' : ""}</p>` : ""}
        <div class="station-actions">
          ${
            streamUrl
              ? `<button type="button" data-play-station="${stationButtonPayload(
                  station,
                )}"${artworkUrl ? ` data-station-artwork-ref="${artworkRef}"` : ""} data-station-i18n="station.play">Play</button>`
              : ""
          }
          ${
            currentUser && currentView !== "favorites" && streamUrl
              ? `<button type="button" data-add-favorite="${stationButtonPayload(
                  station,
                )}" data-station-i18n="station.add_favorite">Add favorite</button>`
              : ""
          }
          ${
            currentUser && streamUrl
              ? `<button type="button" data-add-to-playlist="${stationButtonPayload(
                  station,
                )}" data-station-i18n="station.add_playlist">Add to playlist</button>`
              : ""
          }
          ${
            currentUser && currentView === "favorites" && streamUrl
              ? `<button type="button" data-remove-favorite="${stationButtonPayload(
                  station,
                )}" data-station-i18n="station.remove_favorite">Remove favorite</button>`
              : ""
          }
          ${
            currentUser && currentView === "favorites" && streamUrl && publicationId > 0
              ? `<button type="button" data-restore-description="${descriptionButtonPayload(station)}" data-station-i18n="${station.description_missing ? "station.restore_description" : "station.edit_description"}">${station.description_missing ? "Restore description" : "Edit description"}</button>`
              : ""
          }
          ${
            canManagePublication
              ? `<button type="button" data-toggle-publication="${stationButtonPayload(
                  station,
                )}"${publicationBlocked ? ` disabled aria-describedby="${publicationReasonId}"` : ""} data-station-i18n="${station.published ? "station.private" : "station.public"}">${station.published
                  ? "Make private" : "Make public"}</button>`
              : ""
          }
          ${
            currentUser && currentView === "playlist" && streamUrl
              ? `<button type="button" data-remove-from-playlist="${stationButtonPayload(
                  station,
                )}" data-station-i18n="station.remove_playlist">Remove from playlist</button>`
              : ""
          }
          ${
            currentUser && ["favorites", "playlist"].includes(currentView) && streamUrl
              ? `<button type="button" data-share-station="${stationButtonPayload(
                  station,
                )}" data-station-i18n="station.share">Share</button>`
              : ""
          }
          ${
            currentUser && currentView === "favorites" && Number.isSafeInteger(publicationId) && publicationId > 0
              ? `<button type="button" data-export-station="${stationButtonPayload(
                  station,
                )}" data-station-i18n="station.download">Download M3U</button>`
              : ""
          }
          ${
            streamUrl
              ? `<a class="station-external-link" href="${escapeHtml(streamUrl)}" target="_blank" rel="noopener noreferrer" data-station-i18n="station.stream">Stream URL</a>`
              : ""
          }
          ${
            homepage
              ? `<a class="station-external-link" href="${escapeHtml(homepage)}" target="_blank" rel="noopener noreferrer" data-station-i18n="station.homepage">Homepage</a>`
              : ""
          }
        </div>
      </article>
    `;
  }

  function parseStationButton(button) {
    const payload =
      button.getAttribute("data-play-station") ||
      button.getAttribute("data-add-favorite") ||
      button.getAttribute("data-remove-favorite") ||
      button.getAttribute("data-add-to-playlist") ||
      button.getAttribute("data-share-station") ||
      button.getAttribute("data-export-station") ||
      button.getAttribute("data-toggle-publication") ||
      button.getAttribute("data-restore-description") ||
      button.getAttribute("data-remove-from-playlist");

    if (!payload) return null;
    return JSON.parse(payload);
  }

  function bindStationAction(selector, callback) {
    document.querySelectorAll(selector).forEach((button) => {
      if (button.dataset.stationActionBound === "true") {
        return;
      }

      button.dataset.stationActionBound = "true";
      button.addEventListener("click", () => {
        try {
          const station = parseStationButton(button);
          if (station) callback(station, button.getAttribute("data-station-artwork-ref") || "");
        } catch (error) {
          onStationActionError?.(error);
        }
      });
    });
  }

  function bindTranslations() {
    if (!presentation) return;
    for (const [selector, key, attribute, parameters] of [
      ["[data-station-i18n]", null, "textContent", () => ({})],
      ["[data-station-play-count]", "station.plays", "textContent", node => ({ count: Number(node.dataset.stationPlayCount) })],
      ["[data-station-last-played]", "station.last_played", "textContent", node => ({ date: node.dataset.stationLastPlayed })],
    ]) {
      for (const node of document.querySelectorAll(selector)) {
        if (presentation.owns(node, attribute)) continue;
        const fallback = attribute === "textContent" ? node.textContent : node.getAttribute(attribute);
        presentation.present(node, key || node.dataset.stationI18n, fallback, attribute, parameters(node),
          key === "station.last_played" ? { date: "datetime" } : {});
      }
    }
  }

  function bindResultActions() {
    bindTranslations();
    document.querySelectorAll("img[data-station-artwork]").forEach((image) => {
      if (image.dataset.artworkBound === "true") return;
      image.dataset.artworkBound = "true";
      image.addEventListener("error", () => { image.hidden = true; }, { once: true });
      if (image.complete && image.naturalWidth === 0) image.hidden = true;
    });
    bindStationAction("[data-play-station]", onPlayStation);
    bindStationAction("[data-add-favorite]", onAddFavorite);
    bindStationAction("[data-remove-favorite]", onRemoveFavorite);
    bindStationAction("[data-add-to-playlist]", onAddToPlaylist);
    bindStationAction("[data-share-station]", onShareStation);
    bindStationAction("[data-export-station]", onExportStation);
    document.querySelectorAll("[data-restore-description]").forEach((button) => {
      if (button.dataset.stationActionBound === "true") return;
      button.dataset.stationActionBound = "true";
      button.addEventListener("click", () => {
        try {
          const station = parseStationButton(button);
          if (station) onRestoreDescription?.(station, button);
        } catch (error) {
          onStationActionError?.(error);
        }
      });
    });
    document.querySelectorAll("[data-toggle-publication]").forEach((button) => {
      if (button.dataset.stationActionBound === "true") return;
      button.dataset.stationActionBound = "true";
      button.addEventListener("click", () => {
        try {
          const station = parseStationButton(button);
          if (station) onTogglePublication?.(station, button);
        } catch (error) {
          onStationActionError?.(error);
        }
      });
    });
    bindStationAction("[data-remove-from-playlist]", onRemoveFromPlaylist);
  }

  return {
    bindResultActions,
    renderStation,
  };
}
