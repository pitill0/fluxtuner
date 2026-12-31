/*
 * SPDX-License-Identifier: LicenseRef-FluxTuner-Web-NC
 */

// User payloads can be refreshed without ending the authenticated session.
// A different identity or privilege level must invalidate pending work.
function sameUserIdentity(left, right) {
  return left === right || (left != null && right != null && left.id != null &&
    left.id === right.id && Boolean(left.is_admin) === Boolean(right.is_admin));
}

export function createAppState() {
  let currentView = "search";
  let currentSection = "explore";

  const libraryDestinations = Object.freeze({
    search: "explore",
    favorites: "favorites",
    playlists: "playlists",
    stations: "stations",
    catalogs: "catalogs",
    catalog: "catalogs",
    playlist: "playlists",
    "local-music": "local-music",
    podcasts: "podcasts",
    history: "history",
  });

  function currentDestination() {
    if (currentSection !== "explore") return currentSection;
    return libraryDestinations[currentView] || "explore";
  }
  const viewListeners = new Set();
  const navigationListeners = new Set();
  const sessionListeners = new Set();
  function notifySessionChange() {
    sessionGeneration += 1;
    for (const listener of sessionListeners) listener();
  }
  let navigationRevision = 0;

  function notifyNavigationChange() {
    navigationRevision += 1;
    for (const listener of navigationListeners) listener();
  }
  let currentPlaylistName = "";
  let currentCatalogId = 0;
  let currentUser = null;
  let csrfToken = "";
  let sessionGeneration = 0;

  return {
    getCsrfToken: () => csrfToken,
    getCurrentPlaylistName: () => currentPlaylistName,
    getCurrentCatalogId: () => currentCatalogId,
    setCurrentCatalogId: (id) => { currentCatalogId = id; },
    getCurrentUser: () => currentUser,
    getCurrentView: () => currentView,
    getCurrentSection: () => currentSection,
    getCurrentDestination: currentDestination,
    getNavigationRevision: () => navigationRevision,
    getSessionGeneration: () => sessionGeneration,
    isAuthenticated: () => Boolean(currentUser),
    setCsrfToken: (value) => {
      const changed = csrfToken !== value;
      csrfToken = value;
      if (changed) notifySessionChange();
    },
    setCurrentPlaylistName: (value) => {
      currentPlaylistName = value;
    },
    setCurrentUser: (value) => {
      const changed = !sameUserIdentity(currentUser, value);
      currentUser = value;
      if (changed) {
        notifySessionChange();
        notifyNavigationChange();
      }
    },
    setCurrentSection: (value) => {
      if (!["explore", "dashboard", "account", "admin"].includes(value)) {
        return false;
      }
      if (currentSection === value) return true;
      currentSection = value;
      notifyNavigationChange();
      return true;
    },
    setCurrentView: (value) => {
      currentView = value;
      for (const listener of viewListeners) listener(value);
      notifyNavigationChange();
    },
    subscribeSessionChange: (listener) => {
      sessionListeners.add(listener);
      return () => sessionListeners.delete(listener);
    },
    subscribeNavigationChange: (listener) => {
      navigationListeners.add(listener);
      return () => navigationListeners.delete(listener);
    },
    subscribeViewChange: (listener) => {
      viewListeners.add(listener);
      return () => viewListeners.delete(listener);
    },
  };
}
