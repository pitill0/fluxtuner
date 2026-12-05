/*
 * SPDX-License-Identifier: LicenseRef-FluxTuner-Web-NC
 */

import { escapeHtml } from "./stations.js";

function renderSearchDebug(debug) {
  if (!debug) return "";

  const cacheState = debug.cache_bypassed ? "bypassed" : debug.cache_hit ? "hit" : "miss";
  const ranking = debug.ranking || {};
  const tiers = ranking.tiers || {};
  const selectedRanking = Array.isArray(ranking.selected) ? ranking.selected : [];
  const items = [
    ["cache", cacheState],
    ["name fetched", debug.name_results],
    ["tag fetched", debug.tag_results],
    ["name returned", debug.name_returned_results],
    ["tag returned", debug.tag_returned_results],
    ["raw", debug.raw_results],
    ["deduped", debug.deduped_results],
    ["country filtered", debug.country_filtered_results],
    ["bitrate filtered", debug.bitrate_filtered_results],
    ["returned", debug.returned_results],
    ["ranking applied", ranking.applied ? "yes" : "no"],
    ["exact name", tiers.exact_name],
    ["name prefix", tiers.name_prefix],
    ["name contains", tiers.name_contains],
    ["tag contains", tiers.tag_contains],
    ["other rank", tiers.other],
    ["api limit", debug.api_limit],
  ];

  return `
    <details class="search-debug-panel">
      <summary>Search debug</summary>
      <dl>
        ${items
          .map(
            ([label, value]) => `
              <div>
                <dt>${escapeHtml(String(label))}</dt>
                <dd>${escapeHtml(String(value ?? 0))}</dd>
              </div>
            `,
          )
          .join("")}
      </dl>
      ${
        selectedRanking.length
          ? `<ol>${selectedRanking
              .map(
                (item) =>
                  `<li>${escapeHtml(String(item.name || "Unknown station"))}: tier ${escapeHtml(
                    String(item.tier ?? ""),
                  )} (${escapeHtml(String(item.reason || "other"))})</li>`,
              )
              .join("")}</ol>`
          : ""
      }
    </details>
  `;
}

export function createSearchController({
  searchForm,
  resultsNode,
  resultCountNode,
  setResultsHeader,
  renderStation,
  bindResultActions,
  setSearchView,
  getCurrentView,
  getCurrentUser,
  isSearchVisible,
  subscribeViewChange,
  presentation,
}) {
  function presentCount(key, fallback, params = {}) {
    if (presentation) presentation.present(resultCountNode, key, fallback, "textContent", params);
    else if (resultCountNode) resultCountNode.textContent = fallback;
  }

  function presentNotice(selector, key, fallback) {
    if (presentation) presentation.present(resultsNode?.querySelector?.(selector), key, fallback);
  }

  let activeSearchController = null;
  let searchRequestId = 0;

  function invalidateSearch() {
    activeSearchController?.abort();
    activeSearchController = null;
    ++searchRequestId;
  }

  subscribeViewChange((view) => {
    if (view !== "search") invalidateSearch();
  });

  function isCurrentSearch(requestId, user) {
    return requestId === searchRequestId &&
      getCurrentView() === "search" &&
      getCurrentUser() === user &&
      isSearchVisible();
  }

  const sourceSelector = searchForm?.querySelector('[name="source"]');
  const sourceOptions = Array.from(sourceSelector?.options || []);
  const sourceLabels = Object.fromEntries(sourceOptions.map(option => [option.value, option.dataset.sourceLabel]));
  const sourceKeys = Object.fromEntries(sourceOptions.map(option => [option.value, option.dataset.i18n]));
  const runningKeys = Object.fromEntries(sourceOptions.map(option => [option.value, option.dataset.sourceRunning]));
  // Minimal fallback for non-DOM callers; browsers use the registry-generated options.
  sourceLabels["radio-browser"] ??= "Radio Browser";
  sourceKeys["radio-browser"] ??= "shell.radio";
  runningKeys["radio-browser"] ??= "search.running_radio";

  function selectedSource() {
    const value = sourceSelector?.value || "radio-browser";
    return Object.hasOwn(sourceLabels, value) ? value : "radio-browser";
  }

  sourceSelector?.addEventListener("change", () => {
    activeSearchController?.abort();
    activeSearchController = null;
    ++searchRequestId;

    setSearchView();
    setResultsHeader(sourceLabels[selectedSource()], "Search stations", sourceKeys[selectedSource()], "search.title");
    presentCount("search.empty", "No search yet.");
    if (resultsNode) {
      resultsNode.innerHTML =
        '<p class="empty" data-search-notice>Search with the selected source to see results.</p>';
      presentNotice("[data-search-notice]", "search.selected_help", "Search with the selected source to see results.");
    }
  });

  const providerWarningLabels = {
    error: {key: "search.provider_error", fallback: "unavailable"},
    partial_error: {key: "search.provider_partial", fallback: "partially unavailable"},
    stale: {key: "search.provider_stale", fallback: "cached catalog (update failed or pending)"},
  };

  function providerWarnings(payload) {
    return Object.entries(payload.provider_status || {}).flatMap(([source, status]) => {
      if (!Object.hasOwn(sourceLabels, source) || !Object.hasOwn(providerWarningLabels, status)) return [];
      return [{label: {key: sourceKeys[source], fallback: sourceLabels[source]}, warning: providerWarningLabels[status]}];
    });
  }

  function warningMarkup(warnings) {
    return warnings.map(({label, warning}, index) =>
      `<p class="empty" role="status" data-search-provider-warning="${index}">${escapeHtml(label.fallback)}: ${escapeHtml(warning.fallback)}</p>`
    ).join("");
  }

  function presentWarnings(warnings) {
    warnings.forEach(({label, warning}, index) => {
      presentation?.presentParts?.(resultsNode?.querySelector?.(`[data-search-provider-warning="${index}"]`), [label, ": ", warning]);
    });
  }

  function renderResults(payload) {
    if (!resultsNode || !resultCountNode) return;

    const stations = payload.stations || [];
    const status = payload.status || "ok";
    const debugPanel = renderSearchDebug(payload.debug);
    const warnings = providerWarnings(payload);
    const filtered = payload.filtered_by_provider || {"radio-browser": payload.filtered_count};
    for (const [source, count] of Object.entries(filtered)) {
      if (Number(count) > 0 && Object.hasOwn(sourceLabels, source)) {
        warnings.push({label: {key: sourceKeys[source], fallback: sourceLabels[source]}, warning: {key: "search.filtered", fallback: "Unsupported or invalid results filtered"}});
      }
    }
    const warningHtml = warningMarkup(warnings);

    if (status === "unavailable") {
      presentCount("search.unavailable", "Search unavailable.");
      resultsNode.innerHTML = `${debugPanel}${warningHtml}<p class="error" data-search-notice>The selected search sources are temporarily unavailable. Please try again.</p>`;
      presentNotice("[data-search-notice]", "search.unavailable_help", "The selected search sources are temporarily unavailable. Please try again.");
      presentWarnings(warnings);
      return;
    }

    const count = payload.count ?? stations.length;
    presentCount("search.result_count", `${count} result${count === 1 ? "" : "s"}`, { count: Number(count) });

    const partialKey = "search.partial";
    const partialMessage = "Some search sources were unavailable. Showing available results.";
    const partialNotice =
      status === "partial"
        ? `<p class="empty" role="status" data-search-partial>${partialMessage}</p>`
        : "";

    if (!stations.length) {
      const emptyMessage =
        status === "partial"
          ? "No stations found in the available search sources."
          : "No stations found.";
      resultsNode.innerHTML = `${debugPanel}${partialNotice}${warningHtml}<p class="empty" data-search-notice>${emptyMessage}</p>`;
      presentNotice("[data-search-notice]", status === "partial" ? "search.empty_partial" : "search.no_stations", emptyMessage);
      if (status === "partial") presentNotice("[data-search-partial]", partialKey, partialMessage);
      presentWarnings(warnings);
      return;
    }

    resultsNode.innerHTML = `${debugPanel}${partialNotice}${warningHtml}${stations
      .map(renderStation)
      .join("")}`;
    if (status === "partial") presentNotice("[data-search-partial]", partialKey, partialMessage);
    presentWarnings(warnings);
    bindResultActions();
  }

  function renderSearchError(error) {
    if (!resultsNode || !resultCountNode) return;

    presentCount("search.failed", "Search failed.");
    const message = error?.message || String(error);
    resultsNode.innerHTML = `<p class="error">${escapeHtml(message)}</p>`;
  }

  async function searchStations(event) {
    event.preventDefault();

    if (!searchForm || !resultsNode || !resultCountNode) return;

    activeSearchController?.abort();
    const requestId = ++searchRequestId;
    const controller = new AbortController();
    activeSearchController = controller;
    const requestUser = getCurrentUser();
    const stillCurrent = () => isCurrentSearch(requestId, requestUser);

    const formData = new FormData(searchForm);
    const params = new URLSearchParams();

    params.set("q", String(formData.get("q") || "").trim());
    params.set("source", selectedSource());
    params.set("country", String(formData.get("country") || "").trim());
    const minBitrate = String(formData.get("min_bitrate") || "0").trim();
    params.set("min_bitrate", minBitrate || "0");
    params.set("limit", String(formData.get("limit") || "25"));
    if (formData.get("debug") === "1") {
      params.set("debug", "1");
    }

    const hasMinBitrateFilter = Number(params.get("min_bitrate") || "0") > 0;
    if (!params.get("q") && !params.get("country") && !hasMinBitrateFilter) {
      renderSearchError("Search text, country, or minimum bitrate is required.");
      return;
    }

    const sourceLabel = sourceLabels[selectedSource()];
    setSearchView();
    setResultsHeader(sourceLabel, "Search stations", sourceKeys[selectedSource()], "search.title");
    presentCount("search.running", "Searching...");
    resultsNode.innerHTML = `<p class="empty" data-search-notice>Searching ${escapeHtml(sourceLabel)}...</p>`;
    presentNotice("[data-search-notice]", runningKeys[selectedSource()] || "search.running", `Searching ${sourceLabel}...`);

    try {
      const response = await fetch(`/api/search?${params.toString()}`, {
        headers: {
          Accept: "application/json",
        },
        signal: controller.signal,
      });

      if (!stillCurrent()) return;

      if (!response.ok) {
        if (response.status === 422 && params.get("source") === "independent") {
          const detail = await response.json().catch(() => null);
          if (!stillCurrent()) return;
          if (detail?.detail === "Unknown station discovery source.") {
            const message = "Independent radio is no longer available.";
            presentCount("public.featured_browse_unavailable", message);
            resultsNode.innerHTML = `<p class="error" data-search-notice>${message}</p>`;
            presentNotice("[data-search-notice]", "public.featured_browse_unavailable", message);
            return;
          }
        }
        throw new Error(`HTTP ${response.status}`);
      }

      const payload = await response.json();
      if (!stillCurrent()) return;
      renderResults(payload);
    } catch (error) {
      if (error?.name === "AbortError" || !stillCurrent()) return;
      renderSearchError(error);
    } finally {
      if (requestId === searchRequestId) {
        activeSearchController = null;
      }
    }
  }

  return {
    renderResults,
    renderSearchError,
    searchStations,
  };
}
