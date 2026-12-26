/* SPDX-License-Identifier: LicenseRef-FluxTuner-Web-NC */

// Presentation only: the existing controller owns the media element and queue.
export function mountLocalTransport(root, { presentation, controller }) {
  if (!root) return null;
  const doc = root.ownerDocument;
  const node = (tag, cls) => { const n = doc.createElement(tag); n.className = cls; return n; };
  const panel = node("div", "local-transport");
  panel.hidden = true;
  const timeline = node("div", "local-transport-timeline");
  const timing = node("span", "local-transport-time");
  const slider = node("input", "local-transport-seek");
  slider.type = "range"; slider.min = "0"; slider.max = "1"; slider.step = "0.1"; slider.value = "0";
  const controls = node("div", "local-transport-actions");
  let state = null;
  let pointerSession = null;
  let pointerActive = false;
  const label = (n, key, fallback, attr = "textContent") => {
    if (presentation) presentation.present(n, `local_music.${key}`, fallback, attr);
    else if (attr === "textContent") n.textContent = fallback;
    else n.setAttribute(attr, fallback);
  };
  function button(key, fallback, handler) {
    const b = node("button", "local-transport-button"); b.type = "button";
    label(b, key, fallback); b.addEventListener("click", () => { if (state && !b.disabled) handler(state); });
    controls.append(b); return b;
  }
  const prev = button("track_previous", "Previous", s => controller.navigateLocal(s.session, "previous"));
  const next = button("track_next", "Next", s => controller.navigateLocal(s.session, "next"));
  const shuffle = button("shuffle", "Shuffle", s => controller.setLocalModes(s.session, !s.shuffle, s.repeat));
  const repeat = button("repeat_off", "Repeat: off", s => controller.setLocalModes(s.session, s.shuffle, ({off:"all",all:"one",one:"off"})[s.repeat]));
  label(slider, "seek", "Playback position", "aria-label");
  slider.addEventListener("pointerdown", () => { pointerActive = true; pointerSession = state?.session; });
  for (const event of ["pointerup", "pointercancel", "blur", "keydown"]) slider.addEventListener(event, () => { pointerActive = false; pointerSession = null; });
  slider.addEventListener("input", () => {
    if (!state || slider.disabled || (pointerActive && state.session !== pointerSession)) return;
    controller.seekLocal(state.session, Number(slider.value));
  });
  timeline.append(timing, slider); panel.append(timeline, controls); root.append(panel);
  function format(seconds) {
    if (seconds === null) return "--:--";
    const whole = Math.floor(seconds);
    return `${Math.floor(whole / 60)}:${String(whole % 60).padStart(2, "0")}`;
  }
  function render(nextState) {
    const previous = state;
    state = nextState;
    if (pointerSession !== state?.session) pointerSession = null;
    panel.hidden = !state;
    if (!state) { slider.disabled = true; slider.value = "0"; timing.textContent = ""; return; }
    const seekable = state.ready && state.position !== null;
    slider.disabled = !seekable;
    slider.max = String(seekable ? state.duration : 1);
    if (!pointerActive || pointerSession !== state.session) slider.value = String(seekable ? state.position : 0);
    timing.textContent = `${format(state.position)} / ${format(state.duration)}`;
    slider.setAttribute("aria-valuetext", timing.textContent);
    prev.disabled = !state.ready;
    next.disabled = !state.ready || !state.canNext;
    shuffle.setAttribute("aria-pressed", String(state.shuffle));
    if (!previous || previous.repeat !== state.repeat) {
      label(repeat, `repeat_${state.repeat}`, `Repeat: ${state.repeat}`);
    }
  }
  render(null);
  return { render };
}
