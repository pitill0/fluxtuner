/* SPDX-License-Identifier: LicenseRef-FluxTuner-Web-NC */
// One seek on change, not one HTTP command per pointer movement.
export function mountPodcastTransport(root, {presentation, controller}) {
  if (!root) return null;
  const doc = root.ownerDocument;
  const panel = doc.createElement("div"); panel.className = "local-transport"; panel.hidden = true;
  const timeline = doc.createElement("div"); timeline.className = "local-transport-timeline";
  const timing = doc.createElement("span"); timing.className = "local-transport-time";
  const slider = doc.createElement("input"); slider.className = "local-transport-seek"; slider.type = "range"; slider.min = "0"; slider.max = "1"; slider.step = "0.1"; slider.value = "0";
  if (presentation) presentation.present(slider,"local_music.seek","Playback position","aria-label"); else slider.setAttribute("aria-label","Playback position");
  let state = null, dragging = false, owner = null, pending = null;
  const format = n => Number.isFinite(n) ? `${Math.floor(n/60)}:${String(Math.floor(n%60)).padStart(2,"0")}` : "--:--";
  function render(next) {
    state = next; panel.hidden = !state;
    if (!state) { slider.disabled = true; slider.value = "0"; timing.textContent = ""; return; }
    const ready = state.ready && Number.isFinite(state.position) && Number.isFinite(state.duration) && state.duration > 0;
    slider.disabled = !ready || pending === state.episode || (dragging && owner !== state.episode);
    slider.max = String(ready ? state.duration : 1);
    if (!dragging && pending !== state.episode) slider.value = String(ready ? Math.min(state.duration,state.position) : 0);
    timing.textContent = `${format(state.position)} / ${format(state.duration)}`;
    slider.setAttribute("aria-valuetext",timing.textContent);
  }
  slider.addEventListener("pointerdown",() => { dragging = true; owner = state?.episode; });
  for(const name of ["pointercancel","blur"]) slider.addEventListener(name,() => { dragging = false; owner = null; render(state); });
  slider.addEventListener("change",() => {
    const selected = state; const valid = selected && !slider.disabled && (!dragging || owner === selected.episode);
    const target = Number(slider.value); dragging = false; owner = null;
    if (!valid) { render(state); return; }
    pending = selected.episode; render(state);
    Promise.resolve(controller.seekPodcast(selected.episode,target)).catch(()=>false).finally(()=>{ if(pending===selected.episode) pending=null; render(state); });
  });
  // Some browsers deliver change after pointerup; retain the captured owner
  // until change or cancellation. A fresh keyboard gesture captures current state.
  slider.addEventListener("keydown",()=>{ dragging=false;owner=null; });
  timeline.append(timing,slider); panel.append(timeline); root.append(panel); render(null);
  return {render};
}
