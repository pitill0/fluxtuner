/*
 * SPDX-License-Identifier: LicenseRef-FluxTuner-Web-NC
 */

export function createCustomStationController({
  presentation, apiFetch, dialog, form, messageNode, openButton, cancelButtons, toolsNode,
  knownApiErrorKey = () => undefined,
  getCurrentUser, getSessionKey, onSaved, beforeOpen,
}) {
  let opener = openButton;
  let generation = 0;
  let pending = false;
  let context = null;
  let view = "search";
  let bound = false;
  const submitButton = form?.querySelector('button[type="submit"]');
  const canonicalNote = dialog?.querySelector?.("[data-canonical-name-note]");
  const suggestionBox = dialog?.querySelector?.("[data-history-name-suggestion]");
  const suggestionValue = dialog?.querySelector?.("[data-history-name-value]");
  const suggestionButton = dialog?.querySelector?.("[data-use-history-name]");
  let suggestion = "";

  function clearSuggestion() {
    suggestion = "";
    if (suggestionBox) suggestionBox.hidden = true;
    if (suggestionValue) suggestionValue.textContent = "";
    if (canonicalNote) canonicalNote.hidden = true;
  }

  function sameSession(captured) {
    return Boolean(
      captured &&
      getCurrentUser()?.id === captured.userId &&
      getSessionKey() === captured.sessionKey
    );
  }

  function updateVisibility(nextView) {
    view = nextView;
    const authenticated = Boolean(getCurrentUser());
    if (toolsNode) toolsNode.hidden = !authenticated || view !== "favorites";
    if (openButton) openButton.disabled = !authenticated;
  }

  function closeDialog() {
    generation += 1;
    context = null;
    pending = false;
    if (submitButton) submitButton.disabled = false;
    if (dialog?.open) dialog.close();
    form?.reset();
    clearSuggestion();
    const urlField = form?.elements.namedItem("url");
    if (urlField) urlField.readOnly = false;
    presentation?.clear(messageNode);
    if (messageNode) messageNode.textContent = "";
    opener?.focus();
  }

  function closeIfOpen() {
    if (!dialog?.open) return false;
    closeDialog();
    return true;
  }

  function syncSession() {
    if (context && !sameSession(context)) closeDialog();
    updateVisibility(view);
  }

  function openDialog(event) {
    const user = getCurrentUser();
    if (!user || !dialog || !form || dialog.open) return;
    opener = event?.currentTarget || openButton;
    beforeOpen?.();
    generation += 1;
    context = { userId: user.id, sessionKey: getSessionKey(), editId: event?.editStation?.station_id };
    clearSuggestion();
    const editStation = event?.editStation;
    if (context.editId && canonicalNote) canonicalNote.hidden = !editStation?.catalog_name_fixed;
    if (context.editId && editStation?.description_missing && typeof editStation.unverified_history_name === "string") {
      suggestion = editStation.unverified_history_name;
      if (suggestionValue) suggestionValue.textContent = suggestion;
      if (suggestionBox) suggestionBox.hidden = !suggestion;
    }
    const homepageField = form.elements.namedItem("homepage");
    if (homepageField && homepageField !== form.elements.namedItem("url")) {
      const label = homepageField.closest?.("label");
      if (label) label.hidden = !context.editId;
      homepageField.value = event?.editStation?.description_missing ? "" : (event?.editStation?.owner_homepage || "");
    }
    if (context.editId) form.elements.namedItem("name").value = event.editStation.description_missing ? "" : (event.editStation.owner_name || "");
    pending = false;
    if (submitButton) submitButton.disabled = false;
    presentation?.clear(messageNode);
    if (messageNode) messageNode.textContent = "";
    if (toolsNode) toolsNode.open = false;
    const urlField = form.elements.namedItem("url");
    if (urlField && event?.restoreUrl) {
      urlField.value = String(event.restoreUrl);
      urlField.readOnly = true;
    }
    dialog.showModal();
    form.elements.namedItem("name")?.focus();
  }

  async function submit(event) {
    event.preventDefault();
    if (pending || !dialog?.open) return;
    if (!sameSession(context)) {
      closeDialog();
      return;
    }

    const requestGeneration = generation;
    const requestContext = context;
    const station = {
      name: String(form.elements.namedItem("name")?.value || "").trim(),
      url: String(form.elements.namedItem("url")?.value || "").trim(),
    };
    pending = true;
    if (submitButton) submitButton.disabled = true;
    if (presentation) presentation.present(messageNode, "custom.saving", "Saving station…");
    else if (messageNode) messageNode.textContent = "Saving station…";

    try {
      const editId = requestContext.editId;
      const response = await apiFetch(editId ? `/api/favorites/${encodeURIComponent(editId)}/description` : "/api/stations/custom", {
        method: editId ? "PUT" : "POST",
        headers: {
          Accept: "application/json",
          "Content-Type": "application/json",
        },
        body: JSON.stringify(editId ? {name: station.name, homepage: String(form.elements.namedItem("homepage")?.value || "").trim()} : station),
      });
      if (requestGeneration !== generation || !sameSession(requestContext)) return;
      const payload = await response.json();
      if (requestGeneration !== generation || !sameSession(requestContext)) return;
      if (!response.ok) {
        throw new Error(
          typeof payload?.detail === "string"
            ? payload.detail
            : "Could not save station. Please try again."
        );
      }
      closeDialog();
      await onSaved(Boolean(editId ? payload.changed : payload.added), Boolean(editId));
    } catch (error) {
      if (requestGeneration !== generation || !sameSession(requestContext)) return;
      if (messageNode) {
        const message = error?.message || "Could not save station. Please try again.";
        presentation?.clear(messageNode);
        const key = knownApiErrorKey(message) || (message === "Could not save station. Please try again." ? "custom.save_error" : undefined);
        if (presentation && key) presentation.present(messageNode, key, message);
        else messageNode.textContent = message;
      }
    } finally {
      if (requestGeneration === generation) {
        pending = false;
        if (submitButton) submitButton.disabled = false;
      }
    }
  }

  function bind({ skipOpenButton = false } = {}) {
    if (bound) return;
    bound = true;
    if (!skipOpenButton) openButton?.addEventListener("click", openDialog);
    form?.addEventListener("submit", submit);
    suggestionButton?.addEventListener("click", () => {
      if (!suggestion || pending || !dialog?.open || !sameSession(context)) return;
      form.elements.namedItem("name").value = suggestion;
      form.elements.namedItem("name")?.focus();
    });
    cancelButtons.forEach((button) => button.addEventListener("click", closeDialog));
    dialog?.addEventListener("cancel", (event) => {
      event.preventDefault();
      closeDialog();
    });
  }

  return {
    bind, closeDialog, closeIfOpen, openDialog, submit, syncSession, updateVisibility,
  };
}
