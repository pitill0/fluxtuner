import { createBrowserNavigationController } from "./js/browser-navigation.js";
/*
 * SPDX-License-Identifier: LicenseRef-FluxTuner-Web-NC
 */

import { createAccountRequestsController } from "./js/account-requests.js";
import { createCommunityStatsController } from "./js/community-stats.js";
import { createLazyAdminController } from "./js/admin-lazy.js";
import { allowsActivityPulse, createActivityController } from "./js/activity.js";
import { createApiFetch, knownApiErrorKey } from "./js/api.js";
import { createAppElements } from "./js/app-elements.js";
import { bindApplicationEvents } from "./js/app-events.js";
import { bootstrapApplication } from "./js/app-bootstrap.js";
import { initializeLanguageUi } from "./js/i18n-ui.js";
import { createDynamicPresentation } from "./js/i18n-presentation.js";
import { createAppState } from "./js/app-state.js";
import { createNavigationAccordion } from "./js/navigation-accordion.js";
import { createSidebarToggle } from "./js/sidebar-toggle.js";
import { createMobileDrawer } from "./js/mobile-drawer.js";
import { createAuthController } from "./js/auth.js";
import { createSessionSynchronizer } from "./js/session-sync.js";
import { createLazyCustomStationController } from "./js/custom-stations-lazy.js";
import { createLazyStationImportController } from "./js/station-imports-lazy.js";
import { createLazyRemoteSubscriptionController } from "./js/remote-subscriptions-lazy.js";
import { createDashboardController } from "./js/dashboard.js";
import { createDiscoveryPendingController, discoverySessionStorage } from "./js/discovery-pending.js";
import { createFavoriteController } from "./js/favorites.js";
import { createHealthController } from "./js/health.js";
import { mountDescriptionRecovery } from "./js/description-recovery.js";
import { createLocalSourceState } from "./js/local-source.js";
import { createLocalMusicView } from "./js/local-music-view.js";
import { createLibraryViewsController } from "./js/library-views.js";
import { createUnifiedLibraryController } from "./js/unified-library.js";
import { createMediaSessionController } from "./js/media-session.js";
import { createMetadataController } from "./js/metadata.js";
import { createNavigationController } from "./js/navigation.js";
import { createNavigationPresentation } from "./js/navigation-presentation.js";
import { createPlayerDebugController } from "./js/player-debug.js";
import { createPlayerController } from "./js/player.js";
import { createPodcastView } from "./js/podcast-view.js";
import { mountPodcastTransport } from "./js/podcast-transport.js";
import { createPodcastApi, createPodcastEventChannel, createPodcastStartGate } from "./js/podcast-api.js";
import { mountLocalTransport } from "./js/local-transport.js";
import { createPlayerArtworkController } from "./js/player-artwork.js";
import { createPlayerRuntime } from "./js/player-runtime.js";
import { createPlaylistController } from "./js/playlists.js";
import { createPlaylistRenderer } from "./js/playlist-renderer.js";
import { createPublicStatsController } from "./js/public-stats.js";
import { createRecommendationsController } from "./js/recommendations.js";
import { createSearchController } from "./js/search.js";
import { createSessionUiController } from "./js/session-ui.js";
import { createSetupController } from "./js/setup.js";
import { createThemeController } from "./js/theme.js";
import { createUiShellController } from "./js/ui-shell.js";
import { createStationRenderer } from "./js/station-renderer.js";
import { createStationPublicationController } from "./js/station-publication.js";
import { stationUrl } from "./js/stations.js";

const {
  recommendationsDialog,
  recommendationsOpenButton,
  stationImportElements,
  subscriptionElements,
  customStationMenuButton,
  customStationDialog,
  customStationForm,
  customStationMessageNode,
  customStationOpenButton,
  customStationCancelButtons,
  customStationTools,
  adminCreateUserForm,
  adminLoadUsersButton,
  adminMessageNode,
  accountPanel,
  accountUsernameNode,
  adminPanel,
  adminPasswordForm,
  adminUsersNode,
  appContent,
  appContentNodes,
  appHeader,
  appShell,
  sidebarToggleButton,
  audioNode,
  authMessageNode,
  authPanel,
  authUserPanel,
  authUsernameNode,
  dashboardActionButtons,
  dashboardAdminActionButton,
  dashboardAdminMetricsNode,
  dashboardAdminPanel,
  dashboardFavoriteHighlightsNode,
  dashboardMessageNode,
  dashboardPanel,
  dashboardRecentHistoryNode,
  dashboardRefreshButton,
  dashboardUserMetricsNode,
  healthButton,
  healthStateNode,
  healthSummaryNode,
  loadFavoritesButton,
  loadHistoryButton,
  loadPlaylistsButton,
  loginForm,
  logoutButton,
  navAccountButton,
  navAdminButton,
  navDashboardButton,
  navFavoritesButton,
  navHistoryButton,
  navLocalMusicButton,
  localMusicPanel,
  navPodcastsButton,
  podcastsPanel,
  navPlaylistsButton,
  navStationsButton,
  navCatalogsButton,
  navSearchButton,
  navToggleButton,
  passwordChangeCancelButtons,
  passwordChangeDialog,
  passwordChangeForm,
  passwordChangeMessageNode,
  passwordChangeOpenButton,
  recoveryCodesCloseButtons,
  recoveryCodesDialog,
  recoveryCodesListNode,
  recoveryCodesRegenerateCancelButtons,
  recoveryCodesRegenerateDialog,
  recoveryCodesRegenerateForm,
  recoveryCodesRegenerateMessageNode,
  recoveryCodesRegenerateOpenButton,
  playerBar,
  playerArtworkImageNode,
  playerArtworkFallbackNode,
  playerDebugClearButton,
  playerDebugCopyButton,
  playerDebugDetailsNode,
  playerDebugDownloadButton,
  playerDebugEnableInput,
  playerDebugExportNode,
  playerDebugLogNode,
  playerDebugPanel,
  playerDebugSnapshotNode,
  playerDebugSummaryNode,
  playerDebugToggleButton,
  playerOpenLink,
  playerCopyButton,
  playerStationNode,
  playerStatusNode,
  playerStopButton,
  playerTitleNode,
  playerToggleButton,
  playlistCancelButtons,
  playlistDialog,
  playlistForm,
  playlistMessageNode,
  playlistSelect,
  playlistStationNameNode,
  privateActionNodes,
  publicEntrySection,
  publicStatsContentNode,
  publicStatsMessageNode,
  publicStatsSection,
  registerCancelButtons,
  registerDialog,
  registerForm,
  registerMessageNode,
  registerOpenButton,
  resultCountNode,
  resultsKickerNode,
  resultsNode,
  missingEntityNotice,
  resultsTitleNode,
  searchForm,
  searchPanel,
  setupForm,
  setupMessageNode,
  setupPanel,
  setupTokenField,
  statusNode,
  themeLabelNode,
  themeToggleButton,
} = createAppElements();

const appState = createAppState();
const presentation = createDynamicPresentation();
let browserNavigation = null;

createMobileDrawer({
  presentation,
  root: appShell,
  header: appHeader,
  toggleButton: navToggleButton,
  windowNode: window,
}).bind();

createNavigationAccordion({
  root: appShell,
}).bind();

createSidebarToggle({
  presentation,
  shell: appShell,
  button: sidebarToggleButton,
  windowNode: window,
}).bind();

const navigationPresentation = createNavigationPresentation({
  appState,
  root: document,
  accountPanel,
  adminPanel,
  dashboardPanel,
  searchPanel,
});
navigationPresentation.bind();
const playerRuntime = createPlayerRuntime();

const uiShellController = createUiShellController({
  presentation,
  accountPanel,
  adminPanel,
  appContentNodes,
  appHeader,
  dashboardPanel,
  navToggleButton,
  playerBar,
  resultCountNode,
  resultsKickerNode,
  resultsNode,
  resultsTitleNode,
  searchPanel,
  setCurrentPlaylistName: appState.setCurrentPlaylistName,
  setCurrentView: appState.setCurrentView,
  setCurrentSection: appState.setCurrentSection,
});

const {
  closeMobileMenu,
  resetRadioBrowserView,
  scrollToSection,
  setAppContentVisible,
  setMobileMenuOpen,
  setPlayerVisible,
  setResultsHeader,
  showAccountView,
  showAdminView,
  showDashboardView,
  showRadioBrowserView,
} = uiShellController;

const themeController = createThemeController({
  presentation,
  toggleButton: themeToggleButton,
  labelNode: themeLabelNode,
});

const toggleTheme = themeController.toggleTheme;

themeController.initializeTheme();
const healthController = createHealthController({
  presentation,
  fetch: window.fetch.bind(window),
  statusNode,
  healthStateNode,
  healthSummaryNode,
});
const { checkHealth } = healthController;


const discoveryPending = createDiscoveryPendingController({
  storage: discoverySessionStorage(),
  apiFetch: (...args) => apiFetch(...args),
});

// Navigation intent is tab-local and carries no station or account data.
let independentBrowseUntil = 0;
const publicStatsController = createPublicStatsController({
  presentation,
  contentNode: publicStatsContentNode,
  messageNode: publicStatsMessageNode,
  fetchImpl: window.fetch.bind(window),
  onBrowse: () => {
    discoveryPending.clear();
    independentBrowseUntil = Date.now() + 15 * 60 * 1000;
    presentation.present(publicStatsMessageNode, "public.featured_signin", "Sign in to explore Independent radio.");
    loginForm?.querySelector('input[name="username"]')?.focus();
  },
  onSelect: (reference) => {
    if (!discoveryPending.select(reference)) {
      if (publicStatsMessageNode) {
        presentation.present(publicStatsMessageNode, "public.selection_error", "Could not save this selection in your browser.");
      }
      return;
    }
    independentBrowseUntil = 0;
    if (publicStatsMessageNode) {
      presentation.present(publicStatsMessageNode, "public.selection_saved",
        "Selection saved for 15 minutes. Sign in to add the station to favorites.");
    }
    loginForm?.querySelector('input[name="username"]')?.focus();
  },
});

const playerDebugController = createPlayerDebugController({
  presentation,
  panel: playerDebugPanel,
  summaryNode: playerDebugSummaryNode,
  enableInput: playerDebugEnableInput,
  toggleButton: playerDebugToggleButton,
  copyButton: playerDebugCopyButton,
  clearButton: playerDebugClearButton,
  downloadButton: playerDebugDownloadButton,
  detailsNode: playerDebugDetailsNode,
  snapshotNode: playerDebugSnapshotNode,
  logNode: playerDebugLogNode,
  exportNode: playerDebugExportNode,
  getSnapshot: playerRuntime.debugSnapshot,
  isVisible: () =>
    Boolean(appState.getCurrentUser()?.is_admin) && !isSetupAvailable(),
});

const logPlayerEvent = playerDebugController.logEvent;

playerDebugController.initialize();

function isSetupAvailable() {
  return setupController.isSetupAvailable();
}

const activityController = createActivityController({
  apiFetch: (...args) => apiFetch(...args),
  getSessionGeneration: appState.getSessionGeneration,
  isAuthenticated: appState.isAuthenticated,
  canSend: () => !authController.isTransitionPending() && Boolean(appState.getCsrfToken()),
  canObserve: () => allowsActivityPulse(document, audioNode),
});

const apiFetch = createApiFetch({
  onActivity: activityController.noteActivity,
  getCsrfToken: appState.getCsrfToken,
  getCurrentUser: appState.getCurrentUser,
  getSessionGeneration: appState.getSessionGeneration,
  onUnauthorized: () => {
    // A current authenticated 401 and visibility revalidation must share the
    // same document invalidation, regardless of which response arrives first.
    if (appState.isAuthenticated()) {
      sessionSync.reloadSession();
      return;
    }
    if (playerRuntime.getCurrentStation() || playerRuntime.hasLocalPlayback() || playerRuntime.getPodcast()) {
      playerRuntime.stopPlayback();
    }
    appState.setCsrfToken("");
    appState.setCurrentUser(null);
    updateAuthUi();
    renderAuthRequired();
  },
});

const communityStatsController = createCommunityStatsController({
  form: accountPanel?.querySelector("[data-community-stats-form]"),
  apiFetch, appState, presentation,
});

const recommendationController = createRecommendationsController({
  presentation,
  knownApiErrorKey,
  apiFetch,
  dialog: recommendationsDialog,
  openButton: recommendationsOpenButton,
  getCurrentUser: appState.getCurrentUser,
  getSessionKey: appState.getCsrfToken,
  beforeOpen: () => {
    closeMobileMenu();
    closeOpenDialog();
  },
  onOpenAccepted: ({ kind, playlistName }) => {
    if (kind === "station") {
      return navigateToPrivateView(loadFavorites);
    }
    if (kind === "playlist") {
      return navigateToPrivateView(
        () => loadPlaylistStations(playlistName),
      );
    }
  },
});
recommendationController.bind();

const dashboardController = createDashboardController({
  presentation,
  apiFetch,
  getCurrentUser: appState.getCurrentUser,
  isDashboardVisible: () => dashboardPanel?.hidden === false,
  panelNode: dashboardPanel,
  messageNode: dashboardMessageNode,
  userMetricsNode: dashboardUserMetricsNode,
  recentHistoryNode: dashboardRecentHistoryNode,
  favoriteHighlightsNode: dashboardFavoriteHighlightsNode,
  adminPanelNode: dashboardAdminPanel,
  adminMetricsNode: dashboardAdminMetricsNode,
  adminActionButton: dashboardAdminActionButton,
  renderStation: (station) => renderStation(station),
  bindResultActions: () => bindResultActions(),
  showDashboardView,
  isAuthenticated: appState.isAuthenticated,
  setCurrentView: appState.setCurrentView,
  setCurrentPlaylistName: appState.setCurrentPlaylistName,
});
const { loadDashboard } = dashboardController;


const accountRequestsController = createAccountRequestsController({
  presentation,
  apiFetch,
  authMessageNode,
  passwordChangeDialog,
  passwordChangeForm,
  passwordChangeMessageNode,
  recoveryCodesRegenerateDialog,
  recoveryCodesRegenerateForm,
  recoveryCodesRegenerateMessageNode,
  recoveryCodesDialog,
  recoveryCodesListNode,
  registerDialog,
  registerForm,
  registerMessageNode,
});

const { showRecoveryCodes } = accountRequestsController;

const setupController = createSetupController({
  presentation,
  appContent,
  authPanel,
  getCurrentUser: appState.getCurrentUser,
  loadAuthState: () => loadAuthState(),
  resetRadioBrowserView,
  onAuthReady,
  configureActivity: activityController.configure,
  onSessionChanged: () => sessionSync.publish(),
  setAppContentVisible,
  setCsrfToken: appState.setCsrfToken,
  setCurrentUser: appState.setCurrentUser,
  showRecoveryCodes,
  setPlayerVisible,
  setupForm,
  setupMessageNode,
  setupPanel,
  setupTokenField,
  updateAuthUi: () => updateAuthUi(),
});

const { createFirstAdmin, loadSetupState, updateSetupUi } = setupController;

const adminController = createLazyAdminController({
  presentation,
  apiFetch,
  usersNode: adminUsersNode,
  messageNode: adminMessageNode,
  createUserForm: adminCreateUserForm,
  passwordForm: adminPasswordForm,
  getCurrentUser: appState.getCurrentUser,
  loadDashboard,
});
const {
  createUser: createAdminUser,
  loadUsers: loadAdminUsers,
  loadUsersIfNeeded: loadAdminUsersIfNeeded,
  mutateUser: mutateAdminUser,
  setUserPassword: setAdminUserPassword,
} = adminController;

const customStationController = createLazyCustomStationController({
  presentation,
  knownApiErrorKey,
  apiFetch,
  dialog: customStationDialog,
  form: customStationForm,
  messageNode: customStationMessageNode,
  openButton: customStationOpenButton,
  cancelButtons: customStationCancelButtons,
  toolsNode: customStationTools,
  getCurrentUser: appState.getCurrentUser,
  getSessionKey: appState.getCsrfToken,
  beforeOpen: () => closeOpenDialog(),
  onSaved: async (added, edited) => {
    showRadioBrowserView();
    await loadFavorites();
    if (authMessageNode && appState.isAuthenticated()) {
      authMessageNode.hidden = false;
      presentation.present(authMessageNode, edited ? (added ? "station.description_saved" : "station.description_unchanged") : (added ? "custom.saved" : "favorite.exists"),
        edited ? (added ? "Description saved." : "Description unchanged.") : (added ? "Station added to favorites." : "Station is already in favorites."));
    }
  },
});

const stationImportController = createLazyStationImportController({
  presentation,
  knownApiErrorKey,
  apiFetch,
  elements: stationImportElements,
  getCurrentUser: appState.getCurrentUser,
  getSessionKey: appState.getCsrfToken,
  beforeOpen: () => {
    closeMobileMenu();
    closeOpenDialog();
  },
  onSaved: async (payload) => {
    showRadioBrowserView();
    await loadPlaylistStations(payload.name);
    if (authMessageNode && appState.isAuthenticated()) {
      authMessageNode.hidden = false;
      presentation.present(authMessageNode, "imports.feedback.saved",
        `Imported ${payload.added_to_playlist} stations into ${payload.name}. ${payload.existing_favorites} already in favorites.`,
        "textContent", { added: payload.added_to_playlist, name: payload.name, existing: payload.existing_favorites });
    }
  },
});

const subscriptionController = createLazyRemoteSubscriptionController({
  presentation,
  knownApiErrorKey,
  apiFetch,
  onChanged: ({ type, sourceId }) => {
    if (!appState.isAuthenticated()) return;
    const view = appState.getCurrentView();
    if (searchPanel?.hidden !== false) return;

    if (view === "catalogs") {
      void loadCatalogs();
    } else if (view === "catalog") {
      const selected = appState.getCurrentCatalogId();
      if (type === "removed" && Number(sourceId) === selected) {
        void loadCatalogs();
      } else if (type === "updated" &&
                 Number(sourceId) === selected) {
        void loadCatalogStations(selected);
      }
    }
  },
  elements: subscriptionElements,
  getCurrentUser: appState.getCurrentUser,
  getSessionKey: appState.getCsrfToken,
  beforeOpen: () => {
    closeMobileMenu();
    closeOpenDialog();
  },
});

const sessionUiController = createSessionUiController({
  presentation,
  recommendationController,
  subscriptionController,
  stationImportController,
  customStationController,
  accountRequestsController,
  adminController,
  appState,
  authMessageNode,
  authPanel,
  authUserPanel,
  authUsernameNode,
  accountPanel,
  accountUsernameNode,
  dashboardPanel,
  isSetupAvailable,
  loginForm,
  navAdminButton,
  playerDebugController,
  privateActionNodes,
  publicEntrySection,
  publicStatsController,
  publicStatsSection,
  registerDialog,
  resultsNode,
  resultCountNode,
  searchPanel,
  setAppContentVisible,
  setPlayerVisible,
  showRadioBrowserView,
  adminPanel,
});
const { renderAuthRequired, updateAuthUi } = sessionUiController;

async function onAuthReady() {
  sessionSync.enableRevalidation();
  const requestSession = appState.getSessionGeneration();
  const restoration = browserNavigation?.onAuthReady();
  const revision = appState.getNavigationRevision();
  const sameSession = () => appState.isAuthenticated() && appState.getSessionGeneration() === requestSession;
  await restoration;
  if (!sameSession() || !appState.getCsrfToken()) return;
  const browseIndependent = independentBrowseUntil > Date.now();
  independentBrowseUntil = 0;
  if (browseIndependent && appState.getNavigationRevision() === revision) {
    let available = false;
    try {
      const response = await fetch("/api/public/featured", { cache: "no-store" });
      available = response.ok && (await response.json()).browse_independent === true;
    } catch (_error) {
      // Do not navigate using stale availability when the check fails.
    }
    if (!sameSession() || appState.getNavigationRevision() !== revision) return;
    const selector = searchForm?.querySelector('[name="source"]');
    if (available && selector && Array.from(selector.options).some(option => option.value === "independent")) {
      navigateToSearch();
      selector.value = "independent";
      selector.dispatchEvent(new Event("change", { bubbles: true }));
      return;
    }
    showDashboardView();
    if (dashboardMessageNode) presentation.present(dashboardMessageNode, "public.featured_browse_unavailable", "Independent radio is no longer available.");
    return;
  }
  const result = await discoveryPending.redeem();
  // A redemption may finish after the listener has chosen a different view.
  if (!result || !sameSession() || appState.getNavigationRevision() !== revision) return;
  if (result.ok) {
    showRadioBrowserView();
    const pending = loadFavorites();
    const favoritesRevision = appState.getNavigationRevision();
    await pending;
    if (resultCountNode && sameSession() &&
        appState.getNavigationRevision() === favoritesRevision) {
      presentation.present(resultCountNode, result.added ? "discovery.saved" : "discovery.exists",
        result.added ? "Discovered station saved to your favorites." : "Discovered station was already in your favorites.");
    }
  } else if (dashboardMessageNode) {
    showDashboardView();
    presentation.present(dashboardMessageNode, result.network ? "discovery.network" : result.limited ? "discovery.limited" : "discovery.expired",
      result.network ? "Discovery could not be completed. Sign in again soon to retry."
        : result.limited ? "Too many discovery attempts. Please try again later."
          : "Your discovery selection has changed or expired. Sign out and choose again.");
  }
}

const authController = createAuthController({
  presentation,
  onAuthReady,
  configureActivity: activityController.configure,
  beforeLogout: () => playerController.preparePodcastLogout(),
  onLogout: () => { independentBrowseUntil = 0; browserNavigation?.onLogout(); },
  onSessionChanged: () => sessionSync.publish(),
  apiFetch,
  authMessageNode,
  loginForm,
  publicStatsController,
  renderAuthRequired,
  resetRadioBrowserView,
  setCsrfToken: appState.setCsrfToken,
  setCurrentUser: appState.setCurrentUser,
  showRecoveryCodes,
  stopPlayback: playerRuntime.stopPlayback,
  updateAuthUi,
});
const { loadAuthState, login, logout } = authController;

const sessionSync = createSessionSynchronizer({
  browser: window,
  root: document,
  appState,
  canRevalidate: () => !authController.isTransitionPending() && !setupController.isSetupAvailable(),
  getOperationGeneration: authController.getOperationGeneration,
  onActivity: activityController.noteActivity,
  invalidate: () => {
    activityController.stop();
    authController.invalidate();
    if (appState.isAuthenticated()) browserNavigation?.onLogout();
    appState.setCsrfToken("");
    appState.setCurrentUser(null);
    if (playerRuntime.getCurrentStation() || playerRuntime.hasLocalPlayback() || playerRuntime.getPodcast()) playerRuntime.stopPlayback();
    resetRadioBrowserView();
    updateAuthUi();
    renderAuthRequired();
  },
});

const mediaSessionController = createMediaSessionController({
  translate: presentation.translate,
  getCurrentStation: playerRuntime.getCurrentStation,
  getLocalTrack: playerRuntime.getLocalTrack,
  getPodcast: playerRuntime.getPodcast,
  resumePodcastPlayback: playerRuntime.resumePodcastPlayback,
  resumeLocalPlayback: playerRuntime.resumeLocalPlayback,
  logPlayerEvent,
  pauseCurrentStationPlayback: playerRuntime.pauseCurrentStationPlayback,
  startCurrentStationPlayback: playerRuntime.startCurrentStationPlayback,
  stopPlayback: playerRuntime.stopPlayback,
  stationUrl,
});

const { setupMediaSessionHandlers } = mediaSessionController;

const metadataController = createMetadataController({
  presentation,
  apiFetch,
  titleNode: playerTitleNode,
  copyButton: playerCopyButton,
  stationNode: playerStationNode,
  statusNode: playerStatusNode,
  onMetadataChange: (metadata, fallbackTitle, streamUrl) => {
    mediaSessionController.updateNowPlayingMetadata(
      metadata,
      fallbackTitle,
      streamUrl,
      "metadata-controller",
    );
  },
  logPlayerEvent,
});

const artworkController = createPlayerArtworkController({
  imageNode: playerArtworkImageNode,
  fallbackNode: playerArtworkFallbackNode,
});

let localMusicView = null;
let localTransport = null;
let podcastTransport = null;
let podcastView = null;
let markedLocalTrack = null;
const playerController = createPlayerController({
  presentation,
  audioNode,
  playerBar,
  titleNode: playerTitleNode,
  statusNode: playerStatusNode,
  toggleButton: playerToggleButton,
  stopButton: playerStopButton,
  openLink: playerOpenLink,
  stationUrl,
  logPlayerEvent,
  mediaSessionController,
  metadataController,
  artworkController,
  recordHistory: (station) => recordHistory(station),
  resetRecordedHistory: () => favoriteController.resetRecordedHistory(),
  createLocalSourceState,
  createPodcastEventChannel,
  createPodcastStartGate,
  onPodcastTransportChange(state) { podcastTransport?.render(state); podcastView?.updateTransport(state); },
  onPodcastProgress(update) { podcastView?.updateProgress(update); },
  onLocalTransportChange(state) {
    localTransport?.render(state);
    const track = state?.track || null;
    if (track !== markedLocalTrack) {
      markedLocalTrack = track;
      localMusicView?.updateActiveTrack();
    }
  },
});

playerRuntime.attach(playerController);
localTransport = mountLocalTransport(playerBar, { presentation, controller: playerController });
podcastTransport = mountPodcastTransport(playerBar, { presentation, controller: playerController });
appState.subscribeSessionChange(() => {
  playerController.resetPodcastPlayback();
  playerController.resetLocalPlayback();
});

const stationPublicationController = createStationPublicationController({
  presentation,
  apiFetch,
  getCurrentUser: appState.getCurrentUser,
  getSessionKey: appState.getCsrfToken,
  getCurrentView: appState.getCurrentView,
  loadFavorites: () => loadFavorites(),
  setMessage: playerRuntime.setPlayerState,
});

const stationRenderer = createStationRenderer({
  presentation,
  renderState: () => ({
    currentUser: appState.getCurrentUser(),
    currentView: appState.getCurrentView(),
  }),
  onPlayStation: playerRuntime.playStation,
  onAddFavorite: (station) => addFavorite(station),
  onRemoveFavorite: (station) => removeFavorite(station),
  onRestoreDescription: (station, button) => customStationController.openDialog({
    currentTarget: button, restoreUrl: station.url_resolved || station.url, editStation: station,
  }),
  onAddToPlaylist: (station) => playlistController.addToPlaylist(station),
  onRemoveFromPlaylist: (station) => playlistController.removeFromPlaylist(station),
  onShareStation: (station) => recommendationController.shareStation(station),
  onExportStation: (station) => {
    const id = Number(station.station_id);
    if (Number.isSafeInteger(id) && id > 0) {
      exportFavoriteDownload(`/api/favorites/stations/${id}/export/m3u`, "station.m3u");
    }
  },
  onTogglePublication: stationPublicationController.toggle,
  onStationActionError: (error) => {
    playerRuntime.setPlayerState("error", `Could not read station data. ${error}`, undefined, "stations.read_failed", { error: String(error) });
  },
});

const { bindResultActions, renderStation } = stationRenderer;

const searchController = createSearchController({
  presentation,
  searchForm,
  getCurrentView: appState.getCurrentView,
  getCurrentUser: appState.getCurrentUser,
  isSearchVisible: () => searchPanel?.hidden === false,
  subscribeViewChange: appState.subscribeViewChange,
  resultsNode,
  resultCountNode,
  setResultsHeader,
  renderStation,
  bindResultActions,
  setSearchView: () => {
    showRadioBrowserView();
    appState.setCurrentView("search");
    customStationController.updateVisibility("search");
    appState.setCurrentPlaylistName("");
  },
});

const { renderResults, renderSearchError } = searchController;

async function exportPlaylistDownload(name, format) {
  if (!["m3u", "pls"].includes(format)) return;

  try {
    const response = await apiFetch(
      `/api/playlists/${encodeURIComponent(name)}/export/${format}`,
      { headers: { Accept: "application/octet-stream" } },
    );

    if (!response.ok) {
      throw new Error(`HTTP ${response.status}`);
    }

    const blob = await response.blob();
    const url = URL.createObjectURL(blob);

    try {
      const link = document.createElement("a");
      link.href = url;
      link.download = `fluxtuner-playlist.${format}`;
      link.rel = "noopener";
      document.body.appendChild(link);
      link.click();
      link.remove();
    } finally {
      window.setTimeout(() => URL.revokeObjectURL(url), 1000);
    }

    playerRuntime.setPlayerState(
      "idle",
      `${format.toUpperCase()} download started. Shared files may expose stream URL access tokens.`, undefined, "export.playlist", { format: format.toUpperCase() }
    );
  } catch (error) {
    playerRuntime.setPlayerState("error", `Could not export playlist. ${error}`, undefined, "export.playlist_failed", { error: String(error) });
  }
}

async function exportFavoriteDownload(endpoint, filename) {
  try {
    const response = await apiFetch(endpoint, {
      headers: { Accept: "application/octet-stream" },
    });
    if (!response.ok) throw new Error(`HTTP ${response.status}`);
    const url = URL.createObjectURL(await response.blob());
    try {
      const link = document.createElement("a");
      link.href = url;
      link.download = `fluxtuner-${filename}`;
      link.rel = "noopener";
      document.body.appendChild(link);
      link.click();
      link.remove();
    } finally {
      window.setTimeout(() => URL.revokeObjectURL(url), 1000);
    }
    playerRuntime.setPlayerState("idle", "Download started. Shared files may expose stream URL access tokens.", undefined, "export.favorites");
  } catch (error) {
    playerRuntime.setPlayerState("error", `Could not export favorites. ${error}`, undefined, "export.favorites_failed", { error: String(error) });
  }
}

const playlistRenderer = createPlaylistRenderer({
  presentation,
  resultsNode,
  resultCountNode,
  onCreatePlaylist: (name) => playlistController.createPlaylist(name),
  onOpenPlaylist: (name) => loadPlaylistStations(name),
  onDeletePlaylist: (name) => playlistController.deletePlaylist(name),
  onExportPlaylist: (name, format) => exportPlaylistDownload(name, format),
  onSharePlaylist: (name) => recommendationController.sharePlaylist(name),
});

const { bindPlaylistActions, renderPlaylists } = playlistRenderer;

let descriptionReviewState;
function recoveryState() {
  const generation = appState.getSessionGeneration();
  if (descriptionReviewState?.generation !== generation) {
    descriptionReviewState = {generation, drafts: new Map(), excluded: new Set(), profileId: null, summary: null, cursors: [0]};
  }
  return descriptionReviewState;
}
window.addEventListener("beforeunload", event => {
  if (recoveryState().drafts.size) { event.preventDefault(); event.returnValue = ""; }
});

function attachDescriptionReview(reload) {
  const session = appState.getSessionGeneration();
  const revision = appState.getNavigationRevision();
  mountDescriptionRecovery({
    resultsNode,
    apiFetch,
    presentation,
    reload,
    state: recoveryState(),
    checkPending: true,
    play: playerRuntime.previewStation,
    isCurrent: () => appState.isAuthenticated() && searchPanel?.hidden === false &&
      appState.getSessionGeneration() === session && appState.getNavigationRevision() === revision,
  });
}

const libraryViewsController = createLibraryViewsController({
  presentation,
  onDescriptionReview: attachDescriptionReview,
  apiFetch,
  onExportFavorites: (format) => {
    if (["m3u", "pls"].includes(format)) {
      exportFavoriteDownload(`/api/favorites/export/${format}`, `favorites.${format}`);
    }
  },
  getCurrentView: appState.getCurrentView,
  getCurrentUser: appState.getCurrentUser,
  isLibraryVisible: () => searchPanel?.hidden === false,
  resultsNode,
  resultCountNode,
  setResultsHeader,
  renderResults,
  renderPlaylists,
  renderSearchError,
  setLibraryView: (view, playlistName = "") => {
    appState.setCurrentPlaylistName(playlistName);
    appState.setCurrentView(view);
    customStationController.updateVisibility(view);
  },
});

const { loadFavorites, loadHistory, loadPlaylists, loadPlaylistStations } = libraryViewsController;

// Keep the browser-selected library separate from asynchronously rendered radio results.
localMusicView = createLocalMusicView({ appState, searchPanel, root: localMusicPanel, presentation, onPlayLocal: playerRuntime.playLocal, getActiveTrack: playerRuntime.getLocalTrack });
localMusicView.bind();
podcastView = createPodcastView({ appState, searchPanel, root: podcastsPanel, presentation,
  createApi: () => createPodcastApi({apiFetch, getSessionGeneration: appState.getSessionGeneration}),
  playPodcast: playerRuntime.playPodcast });
podcastView.bind();
function loadPodcasts() {
  appState.setCurrentPlaylistName("");
  appState.setCurrentCatalogId(0);
  appState.setCurrentView("podcasts");
  customStationController.updateVisibility("podcasts");
}
function loadLocalMusic() {
  appState.setCurrentPlaylistName("");
  appState.setCurrentCatalogId(0);
  appState.setCurrentView("local-music");
  customStationController.updateVisibility("local-music");
}


const unifiedLibraryController = createUnifiedLibraryController({
  presentation,
  apiFetch,
  getCurrentUser: appState.getCurrentUser,
  getCurrentView: appState.getCurrentView,
  isLibraryVisible: () => searchPanel?.hidden === false,
  resultsNode,
  resultCountNode,
  setResultsHeader,
  renderResults,
  renderSearchError,
  setLibraryView: (view) => {
    appState.setCurrentPlaylistName("");
    appState.setCurrentCatalogId(0);
    appState.setCurrentView(view);
    customStationController.updateVisibility(view);
  },
  onOpenCatalog: (id) => navigateToPrivateView(
    () => loadCatalogStations(id),
  ),
  onManageCatalogs: () => subscriptionController.openDialog(),
});

const {
  loadMyStations,
  loadCatalogs,
  loadCatalogStations: loadCatalogStationsRaw,
} = unifiedLibraryController;

function loadCatalogStations(id, options) {
  const pending = loadCatalogStationsRaw(id, options);
  appState.setCurrentCatalogId(Number(id));
  return pending;
}

const favoriteController = createFavoriteController({
  apiFetch,
  stationUrl,
  setPlayerState: playerRuntime.setPlayerState,
  isAuthenticated: appState.isAuthenticated,
  getCurrentView: appState.getCurrentView,
  loadFavorites,
});

const { addFavorite, recordHistory, removeFavorite } = favoriteController;

const playlistController = createPlaylistController({
  presentation,
  knownApiErrorKey,
  apiFetch,
  dialog: playlistDialog,
  form: playlistForm,
  selectNode: playlistSelect,
  messageNode: playlistMessageNode,
  stationNameNode: playlistStationNameNode,
  setPlayerState: playerRuntime.setPlayerState,
  getCurrentView: appState.getCurrentView,
  getCurrentPlaylistName: appState.getCurrentPlaylistName,
  loadPlaylists,
  loadPlaylistStations,
});

const navigationController = createNavigationController({
  recommendationController,
  subscriptionController,
  stationImportController,
  customStationController,
  accountRequestsController,
  accountPanel,
  adminPanel,
  appState,
  authPanel,
  checkHealth,
  closeMobileMenu,
  dashboardPanel,
  loadAdminUsersIfNeeded,
  loadDashboard,
  passwordChangeDialog,
  recoveryCodesRegenerateDialog,
  playlistController,
  playlistDialog,
  registerDialog,
  renderAuthRequired,
  resetRadioBrowserView,
  scrollToSection,
  searchPanel,
  showAccountView: () => { showAccountView(); void communityStatsController.load(); },
  showAdminView,
  showRadioBrowserView,
});
const {
  closeOpenDialog,
  navigateToAccount,
  navigateToAdmin,
  navigateToDashboard,
  navigateToPrivateView,
  navigateToSearch,
} = navigationController;

appState.subscribeNavigationChange(() => {
  recoveryState(); // discard data from a previous authenticated session
  resultsNode?.querySelector("[data-description-recovery]")?.remove();
  if (!missingEntityNotice) return;
  presentation.clear(missingEntityNotice);
  missingEntityNotice.textContent = "";
  missingEntityNotice.removeAttribute("data-missing-entity");
});

browserNavigation = createBrowserNavigationController({
  appState,
  browser: window,
  onMissingEntity: (view) => {
    const notice = missingEntityNotice;
    if (!notice) return;
    notice.setAttribute("data-missing-entity", view);
    if (view === "playlist") {
      presentation.present(notice, "api.playlist_unavailable", "Playlist is unavailable.");
    } else {
      presentation.present(notice, "unified.catalog_unavailable", "Catalog is unavailable.");
    }
  },
  navigation: {
    dashboard: (_name, options) => navigateToDashboard(options),
    explore: (_name, options) => navigateToSearch(options),
    favorites: (_name, options) => navigateToPrivateView(loadFavorites, options),
    playlists: (_name, options) => navigateToPrivateView(loadPlaylists, options),
    history: (_name, options) => navigateToPrivateView(loadHistory, options),
    podcasts: (_name, options) => navigateToPrivateView(loadPodcasts, options),
    "local-music": (_name, options) => navigateToPrivateView(loadLocalMusic, options),
    stations: (_name, options) => navigateToPrivateView(loadMyStations, options),
    catalogs: (_name, options) => navigateToPrivateView(loadCatalogs, options),
    catalog: (id, options) => navigateToPrivateView(() => loadCatalogStations(id, { recoverMissing: true }), options),
    playlist: (name, options) => navigateToPrivateView(() => loadPlaylistStations(name, { recoverMissing: true }), options),
    account: (_name, options) => navigateToAccount(options),
    admin: (_name, options) => navigateToAdmin(options),
  },
});
browserNavigation.bind();


customStationController.bind();
stationImportController.bind();
subscriptionController.bind();


bindApplicationEvents({
  customStationController,
  customStationMenuButton,
  accountRequestsController,
  adminCreateUserForm,
  adminLoadUsersButton,
  adminPasswordForm,
  adminUsersNode,
  appHeader,
  checkHealth,
  closeMobileMenu,
  closeOpenDialog,
  createAdminUser,
  createFirstAdmin,
  dashboardActionButtons,
  dashboardRefreshButton,
  documentNode: document,
  healthButton,
  loadAdminUsers,
  loadDashboard,
  loadFavorites,
  loadFavoritesButton,
  loadHistory,
  loadHistoryButton,
  loadLocalMusic,
  loadPodcasts,
  loadPlaylists,
  loadPlaylistsButton,
  loadMyStations,
  loadCatalogs,
  login,
  loginForm,
  logout,
  logoutButton,
  mutateAdminUser,
  navigateToAccount,
  navigateToAdmin,
  navigateToDashboard,
  navigateToPrivateView,
  navigateToSearch,
  navAccountButton,
  navAdminButton,
  navDashboardButton,
  navFavoritesButton,
  navHistoryButton,
  navLocalMusicButton,
  navPodcastsButton,
  navPlaylistsButton,
  navStationsButton,
  navCatalogsButton,
  navSearchButton,
  navToggleButton,
  nodeConstructor: Node,
  passwordChangeCancelButtons,
  passwordChangeForm,
  passwordChangeOpenButton,
  playerDebugClearButton,
  playerDebugController,
  playerDebugCopyButton,
  playerDebugDownloadButton,
  playerDebugEnableInput,
  playerDebugToggleButton,
  playlistCancelButtons,
  playlistController,
  playlistForm,
  recoveryCodesCloseButtons,
  recoveryCodesRegenerateCancelButtons,
  recoveryCodesRegenerateForm,
  recoveryCodesRegenerateOpenButton,
  registerCancelButtons,
  registerForm,
  registerOpenButton,
  searchController,
  searchForm,
  setAdminUserPassword,
  setMobileMenuOpen,
  setupForm,
  themeToggleButton,
  toggleTheme,
  logPlayerEvent,
});

initializeLanguageUi(document, window, presentation);
sessionSync.bind();

bootstrapApplication({
  loadSetupState,
  playerController,
  setupController,
  setupMediaSessionHandlers,
  updateAuthUi,
  updateSetupUi,
});
