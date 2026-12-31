"use strict";
// Self-service support: local filtering only; no model calls or user data collection.
function supportMatches(text, category, query, filter) {
  const words = query.toLocaleLowerCase().trim().split(/\s+/).filter(Boolean);
  const content = text.toLocaleLowerCase();
  return (filter === "all" || category === filter) && words.every(word => content.includes(word));
}
function initAthenaSupport() {
  const dialog = document.getElementById("athenaSupportDialog");
  if (!dialog) return;
  const search = document.getElementById("athenaSupportSearch");
  const filters = [...dialog.querySelectorAll("[data-support-filter]")];
  const topics = [...dialog.querySelectorAll("[data-support-category]")];
  const count = document.getElementById("athenaSupportCount");
  const empty = document.getElementById("athenaSupportEmpty");
  let active = "all", opener = null;
  function update() {
    let visible = 0;
    for (const topic of topics) {
      const match = supportMatches(topic.textContent, topic.dataset.supportCategory, search.value, active);
      topic.hidden = !match;
      if (match) visible++;
    }
    count.textContent = visible + (visible === 1 ? " topic" : " topics");
    empty.hidden = visible !== 0;
    filters.forEach(button => button.setAttribute("aria-pressed", String(button.dataset.supportFilter === active)));
  }
  function reset() { active = "all"; search.value = ""; update(); }
  for (const button of document.querySelectorAll("[data-athena-support]")) {
    button.setAttribute("aria-haspopup", "dialog");
    button.setAttribute("aria-controls", dialog.id);
    button.addEventListener("click", () => {
      if (dialog.open) return;
      opener = button;
      // Native modal stacking preserves the contextual guide underneath.
      reset();
      topics.forEach(topic => { topic.open = false; });
      dialog.showModal();
      document.getElementById("athenaSupportClose").focus();
    });
  }
  filters.forEach(button => button.addEventListener("click", () => { active = button.dataset.supportFilter; update(); }));
  search.addEventListener("input", update);
  document.getElementById("athenaSupportReset").addEventListener("click", () => { reset(); search.focus(); });
  document.getElementById("athenaSupportClose").addEventListener("click", () => dialog.close());
  dialog.addEventListener("click", event => {
    if (event.target !== dialog) return;
    const rect = dialog.getBoundingClientRect();
    if (event.clientX < rect.left || event.clientX > rect.right || event.clientY < rect.top || event.clientY > rect.bottom) dialog.close();
  });
  dialog.addEventListener("close", () => {
    if (opener?.isConnected && opener.getClientRects().length) opener.focus();
    opener = null;
  });
  update();
}
if (typeof document !== "undefined") {
  if (document.readyState === "loading") document.addEventListener("DOMContentLoaded", initAthenaSupport, {once:true});
  else initAthenaSupport();
}
