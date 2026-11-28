/*
 * SPDX-License-Identifier: LicenseRef-FluxTuner-Web-NC
 */

export function createNavigationController({
  recommendationController,
  accountPanel,
  subscriptionController,
  stationImportController,
  accountRequestsController,
  adminPanel,
  appState,
  authPanel,
  checkHealth,
  closeMobileMenu,
  customStationController,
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
  showAccountView,
  showAdminView,
  showRadioBrowserView,
}) {
  function closeOpenDialog() {
    if (recommendationController?.closeIfOpen()) return true;
    if (subscriptionController?.closeIfOpen()) return true;
    if (stationImportController?.closeIfOpen()) return true;
    if (customStationController?.closeIfOpen()) return true;

    if (playlistDialog && !playlistDialog.hidden) {
      playlistController.closePlaylistDialog();
      return true;
    }

    if (registerDialog && !registerDialog.hidden) {
      accountRequestsController.closeRegisterDialog();
      return true;
    }

    if (passwordChangeDialog && !passwordChangeDialog.hidden) {
      accountRequestsController.closePasswordChangeDialog();
      return true;
    }

    if (recoveryCodesRegenerateDialog && !recoveryCodesRegenerateDialog.hidden) {
      accountRequestsController.closeRecoveryCodeRegenerationDialog();
      return true;
    }

    return false;
  }

  async function navigateToPrivateView(loader, { preserveMobileMenu = false } = {}) {
    if (!preserveMobileMenu) closeMobileMenu();
    showRadioBrowserView();

    if (!appState.isAuthenticated()) {
      renderAuthRequired();
      scrollToSection(authPanel);
      return;
    }

    const pending = loader();
    scrollToSection(searchPanel);
    return pending;
  }

  async function navigateToDashboard({ preserveMobileMenu = false } = {}) {
    if (!preserveMobileMenu) closeMobileMenu();

    if (!appState.isAuthenticated()) {
      renderAuthRequired();
      scrollToSection(authPanel);
      return;
    }

    const pending = loadDashboard();
    scrollToSection(dashboardPanel);
    return pending;
  }

  function navigateToSearch({ preserveMobileMenu = false } = {}) {
    if (!preserveMobileMenu) closeMobileMenu();
    resetRadioBrowserView();
    scrollToSection(searchPanel);
  }

  function navigateToAccount({ preserveMobileMenu = false } = {}) {
    if (!preserveMobileMenu) closeMobileMenu();
    if (!appState.isAuthenticated() || !accountPanel) {
      renderAuthRequired();
      scrollToSection(authPanel);
      return;
    }
    showAccountView();
    scrollToSection(accountPanel);
  }

  async function navigateToAdmin({ preserveMobileMenu = false } = {}) {
    if (!preserveMobileMenu) closeMobileMenu();

    const currentUser = appState.getCurrentUser();
    if (!currentUser || !currentUser.is_admin || !adminPanel) return;

    showAdminView();
    scrollToSection(adminPanel);
    const revision = appState.getNavigationRevision();
    await checkHealth();
    if (appState.getCurrentUser() !== currentUser ||
        appState.getNavigationRevision() !== revision) return;
    await loadAdminUsersIfNeeded();
  }

  return {
    closeOpenDialog,
    navigateToAccount,
    navigateToAdmin,
    navigateToDashboard,
    navigateToPrivateView,
    navigateToSearch,
  };
}
