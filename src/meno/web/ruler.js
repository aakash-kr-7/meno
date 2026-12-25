// One search result drawn against the two floors: how far it got, and which words carried it.
// Text goes in as text, never as HTML, because memories in a cloned repository are a stranger's.

function el(tag, attrs = {}, ...inside) {
  const node = document.createElement(tag);
  for (const [k, v] of Object.entries(attrs)) {
    if (k === "style") for (const [p, x] of Object.entries(v)) node.style.setProperty(p, x);
    else if (k.startsWith("on")) node.addEventListener(k.slice(2), v);
    else if (v !== false && v != null) node.setAttribute(k, v === true ? "" : v);
  }
  node.append(...inside.flat().filter((x) => x != null && x !== false));
  return node;
}

function ruler(hit, settings, scale) {
  const total = hit.parts.reduce((a, p) => a + p.points, 0);
  const at = (x) => `${Math.min(100, (100 * x) / scale)}%`;
  const names = hit.parts.map((p) => p.word).join(", ");
  return el(
    "div",
    { class: "ruler", role: "img", "aria-label": `Score ${hit.score.toFixed(1)}. Matched on ${names}.` },
    el(
      "div",
      { class: "track" },
      el(
        "div",
        { class: "bar", style: { width: at(hit.score) } },
        hit.parts.slice(0, 8).map((p) => el("i", { style: { "flex-grow": p.points / total }, title: `${p.word}: ${p.points.toFixed(1)}` })),
      ),
      el("span", { class: "floor", style: { left: at(settings.asked) } }),
      el("span", { class: "floor strong", style: { left: at(settings.unasked) } }),
    ),
    el(
      "div",
      { class: "words" },
      el("b", {}, hit.score.toFixed(1)),
      hit.parts.slice(0, 6).map((p) => el("span", {}, `${p.word} `, el("small", {}, p.points.toFixed(1)))),
      hit.via && el("span", { class: "via" }, `found through [${hit.via.id}], which it replaced, so counted at 90%`),
    ),
  );
}

function rulerScale(hits, settings) {
  return Math.max(settings.unasked * 1.6, ...hits.map((h) => h.score)) * 1.02;
}
