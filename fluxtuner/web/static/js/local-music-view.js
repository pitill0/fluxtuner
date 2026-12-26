/* SPDX-License-Identifier: LicenseRef-FluxTuner-Web-NC */

import { mountLocalLibrary } from "./local-library.js";

// Navigation owns the view; session generation owns all selected File references.
export function createLocalMusicView({ appState, searchPanel, root, presentation, onPlayLocal, getActiveTrack }) {
  let library = null;
  let feedback = null;
  let generation = null;
  function visible() {
    return appState.isAuthenticated() && appState.getCurrentSection() === "explore" &&
      appState.getCurrentView() === "local-music";
  }
  function dispose() {
    library?.dispose();
    library = null;
    feedback?.remove();
    feedback = null;
    generation = null;
  }
  function sync() {
    if (!root || !searchPanel) return;
    const session = appState.getSessionGeneration();
    if (!appState.isAuthenticated() || generation !== session) dispose();
    const active = visible();
    root.hidden = !active;
    searchPanel.toggleAttribute("data-local-music-active", active);
    searchPanel.setAttribute("aria-labelledby", active ? "local-music-title" : "search-title");
    if (!active || library) return;
    generation = session;
    feedback = root.ownerDocument.createElement("p");
    feedback.setAttribute("role", "status");
    const notice = feedback;
    const current = () => visible() && generation === session &&
      appState.getSessionGeneration() === session && feedback === notice;
    library = mountLocalLibrary(root, { presentation, getActiveTrack, onChange() {
      if (!current()) return;
      presentation?.clear(notice);
      notice.textContent = "";
    }, onSelect(tracks, index) {
      if (!current()) return;
      // Invoke the existing player synchronously inside the native click gesture.
      onPlayLocal?.(tracks, index);
      const fallback = `Selected track ${index + 1} of ${tracks.length}.`;
      if (presentation) presentation.present(notice, "local_music.selected", fallback, "textContent", { index: index + 1, total: tracks.length });
      else notice.textContent = fallback;
    } });
    root.append(notice);
  }
  function bind() {
    const unbindNavigation = appState.subscribeNavigationChange(sync);
    const unbindSession = appState.subscribeSessionChange(sync);
    sync();
    return () => {
      unbindNavigation();
      unbindSession();
      dispose();
      if (root) root.hidden = true;
      searchPanel?.removeAttribute("data-local-music-active");
      searchPanel?.setAttribute("aria-labelledby", "search-title");
    };
  }
  return { bind, updateActiveTrack: () => library?.updateActiveTrack() };
}
