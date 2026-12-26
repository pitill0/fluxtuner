/* SPDX-License-Identifier: LicenseRef-FluxTuner-Web-NC */

// Browser-selected files only. No reads, network, URLs, persistence or audio.
export const LOCAL_ENTRY_LIMIT = 10000;
const PAGE_SIZE = 100;

export function literalLocalName(value) {
  // Render control and directional formatting characters visibly, not as controls.
  return value.replace(/[\u0000-\u001f\u007f-\u009f\u061c\u200e\u200f\u202a-\u202e\u2066-\u2069]/gu,
    (character) => `\\u${character.codePointAt(0).toString(16).padStart(4, "0")}`);
}

export function snapshotLocalFiles(files, limit = LOCAL_ENTRY_LIMIT) {
  if (!Number.isSafeInteger(limit) || limit < 1 || limit > LOCAL_ENTRY_LIMIT ||
      !Number.isSafeInteger(files?.length) || files.length < 0) {
    throw new TypeError("Invalid local file selection.");
  }
  const inspected = Math.min(files.length, limit);
  const tracks = [];
  for (let index = 0; index < inspected; index += 1) {
    const file = files[index];
    if (!file || typeof file.name !== "string" || !/\.mp3$/iu.test(file.name) ||
        !Number.isSafeInteger(file.size) || file.size <= 0) continue;
    const relative = typeof file.webkitRelativePath === "string" && file.webkitRelativePath
      ? file.webkitRelativePath : file.name;
    const parts = relative.split("/");
    if (parts.some((part) => !part || part.startsWith(".")) || parts.at(-1) !== file.name) continue;
    tracks.push(Object.freeze({ file, name: literalLocalName(file.name), path: literalLocalName(relative) }));
  }
  // Stable deterministic order; identical display names remain distinct entries.
  tracks.sort((a, b) => a.path < b.path ? -1 : a.path > b.path ? 1 : 0);
  return Object.freeze({ tracks: Object.freeze(tracks), inspected,
    excluded: inspected - tracks.length, truncated: files.length > inspected });
}

// The owner decides when to mount/dispose and what to do with a selection.
// A selected queue retains its own immutable membership if the library changes.
export function mountLocalLibrary(root, { onSelect, onChange = () => {}, labels = {}, presentation, getActiveTrack = () => null } = {}) {
  if (typeof onSelect !== "function") throw new TypeError("Local selection owner required.");
  const document = root.ownerDocument;
  const text = (key, fallback) => labels[key] ?? fallback;
  function element(tag, value) {
    const node = document.createElement(tag);
    if (value !== undefined) node.textContent = value;
    return node;
  }
  function translate(node, key, fallback, attribute = "textContent", params = {}) {
    const value = text(key, fallback);
    if (presentation) presentation.present(node, `local_music.${key}`, value, attribute, params);
    else if (attribute === "textContent") node.textContent = value;
    else node.setAttribute(attribute, value);
  }
  function button(value, handler) {
    const node = element("button", value);
    node.type = "button";
    node.addEventListener("click", handler);
    return node;
  }
  const panel = element("section");
  panel.className = "local-library";
  const controls = element("div");
  controls.className = "local-library-controls";
  translate(panel, "title", "Local music", "aria-label");
  const title = element("h2");
  title.id = "local-music-title";
  translate(title, "title", "Local music");
  const help = element("p");
  translate(help, "help", "Choose MP3 files or a folder. Files stay on this device. Choose again to replace the library.");
  const status = element("p");
  status.setAttribute("role", "status");
  const filesInput = element("input");
  filesInput.type = "file";
  filesInput.multiple = true;
  filesInput.accept = ".mp3,audio/mpeg";
  const folderInput = element("input");
  folderInput.type = "file";
  folderInput.multiple = true;
  const hasDirectory = "webkitdirectory" in folderInput;
  if (hasDirectory) folderInput.setAttribute("webkitdirectory", "");
  function labeled(input, key, fallback) {
    const node = element("label");
    const label = element("span");
    translate(label, key, fallback);
    node.append(label, input);
    return node;
  }
  function picker(input, key, fallback) {
    // Native button handles keyboard/touch activation; the real file input
    // is invoked synchronously, inside that user gesture.
    input.hidden = true;
    const trigger = button(text(key, fallback), () => {
      if (!disposed) input.click();
    });
    trigger.className = "local-library-picker";
    translate(trigger, key, fallback);
    controls.append(trigger, input);
  }
  const query = element("input");
  query.type = "search";
  query.autocomplete = "off";
  const list = element("ol");
  list.className = "local-library-tracks";
  const pages = element("div");
  pages.className = "local-library-controls";
  let snapshot = snapshotLocalFiles([]);
  let page = 0;
  let disposed = false;
  let renderedTracks = [];
  function updateActiveTrack() {
    const active = getActiveTrack();
    for (const { track, select } of renderedTracks) {
      select.setAttribute("aria-current", track === active ? "true" : "false");
    }
  }
  const previous = button(text("previous", "Previous page"), () => { page -= 1; render(); });
  const next = button(text("next", "Next page"), () => { page += 1; render(); });
  const clear = button(text("clear", "Clear library"), () => {
    if (disposed) return;
    snapshot = snapshotLocalFiles([]);
    onChange();
    query.value = "";
    page = 0;
    render();
  });
  translate(previous, "previous", "Previous page");
  translate(next, "next", "Next page");
  translate(clear, "clear", "Clear library");
  function render() {
    if (disposed) return;
    const search = query.value.toLowerCase();
    const filtered = [];
    snapshot.tracks.forEach((track, index) => {
      if (track.path.toLowerCase().includes(search)) filtered.push(index);
    });
    const pageCount = Math.max(1, Math.ceil(filtered.length / PAGE_SIZE));
    page = Math.max(0, Math.min(page, pageCount - 1));
    const count = text("count", "{count} MP3 tracks · {excluded} excluded · {matches} matching · Page {page}/{pages}");
    const values = { count: snapshot.tracks.length, excluded: snapshot.excluded,
      matches: filtered.length, page: page + 1, pages: pageCount };
    const fallback = count.replace(/\{(count|excluded|matches|page|pages)\}/gu, (_, key) => String(values[key]));
    const limitText = text("limit", "Selection limit reached; results incomplete.");
    if (presentation) {
      const parts = [{ key: "local_music.count", fallback, params: values }];
      if (snapshot.truncated) parts.push({ key: "local_music.limit", fallback: limitText });
      presentation.presentParts(status, parts, " ");
    } else status.textContent = fallback + (snapshot.truncated ? ` ${limitText}` : "");
    list.replaceChildren();
    renderedTracks = [];
    for (const index of filtered.slice(page * PAGE_SIZE, (page + 1) * PAGE_SIZE)) {
      const selection = snapshot;
      const track = selection.tracks[index];
      const row = element("li");
      const select = button(track.path, () => {
        if (!disposed && snapshot === selection) onSelect(selection.tracks, index);
      });
      select.className = "local-library-track";
      renderedTracks.push({ track, select });
      row.append(select);
      list.append(row);
    }
    updateActiveTrack();
    previous.disabled = page === 0;
    next.disabled = page + 1 >= pageCount;
    clear.disabled = snapshot.inspected === 0;
  }
  function change(event) {
    if (disposed) return;
    const input = event.currentTarget;
    try {
      // Cancel (including a browser's empty change event) retains old selection.
      if (input.files?.length) {
        snapshot = snapshotLocalFiles(input.files);
        onChange();
        page = 0;
        query.value = "";
        render();
      }
    } finally { input.value = ""; }
  }
  filesInput.addEventListener("change", change);
  folderInput.addEventListener("change", change);
  query.addEventListener("input", () => { page = 0; render(); });
  picker(filesInput, "files", "Choose MP3 files");
  if (hasDirectory) picker(folderInput, "folder", "Choose folder");
  controls.append(clear);
  pages.append(previous, next);
  panel.append(title, help, controls, labeled(query, "filter", "Filter tracks"), status, list, pages);
  root.append(panel);
  render();
  return Object.freeze({
    updateActiveTrack,
    dispose() {
      if (disposed) return;
      disposed = true;
      snapshot = snapshotLocalFiles([]);
      filesInput.value = "";
      folderInput.value = "";
      list.replaceChildren();
      renderedTracks = [];
      panel.remove();
    },
  });
}
