// The playground. engine.js does the ranking and the checking; this file only keeps the story going.

const rank = menoRank(MENO_SETTINGS);
const $ = (id) => document.getElementById(id);
const PATH = "src/storage.py";
const START = Date.now();

const SQLITE = `import sqlite3


def connect():
    db = sqlite3.connect("todos.db", timeout=10)
    db.execute("PRAGMA journal_mode=WAL")
    return db
`;
const POSTGRES = `import os

import psycopg


def connect():
    return psycopg.connect(os.environ["DATABASE_URL"])
`;
const DRAFTS = [
  { title: "Keep todos in SQLite", why: "Two processes write at once, and a JSON file lost writes.", cues: ["which database do we use", "where is the data stored"] },
  { title: "Keep todos in Postgres", why: "Todos are shared between two laptops, which a local file cannot do.", cues: ["which database do we use", "sync todos between machines"] },
];
const TRIES = ["which database do we use?", "can two processes write todos at once?", "why sqlite?", "centre the login button"];

let memories, draft, draftAt, held;

function days() { return Number($("time").value); }
function on(day) { return new Date(START + day * 864e5); }
function since(day) {
  const n = days() - day;
  if (n < 1) return "today";
  if (n < 60) return `${n} day${n === 1 ? "" : "s"} ago`;
  return n < 730 ? `${Math.round(n / 30.4)} months ago` : `${(n / 365).toFixed(1).replace(".0", "")} years ago`;
}

// The lines a new memory would quote: the body of connect(), as an agent would point at it.
function anchor() {
  const lines = $("code").value.split("\n");
  const at = lines.findIndex((l) => /connect\(.+\)/.test(l) && !/^\s*def /.test(l));
  if (at < 0) return null;
  const end = /execute/.test(lines[at + 1] || "") ? at + 1 : at;
  return { from: at + 1, to: end + 1, quote: lines.slice(at, end + 1).join("\n") };
}
function broken(m) { return m.evidence.some((e) => rank.findLines($("code").value, e.quote) === null); }

// `Project._shares_lines`: two claims about the same lines are worth a question.
function sharesLines(old, fresh) {
  const span = (e) => {
    const from = rank.findLines($("code").value, e.quote);
    return from && [from, from + e.quote.split("\n").length - 1];
  };
  return old.evidence.some((a) => fresh.evidence.some((b) => {
    const [x, y] = [span(a), span(b)];
    return x && y && x[0] <= y[1] && y[0] <= x[1];
  }));
}

function save(replaces = [], separate = []) {
  const spot = anchor();
  const fresh = {
    id: "", kind: "decision", title: $("title").value.trim().replace(/\.$/, ""), body: $("why").value.trim(),
    cues: draft && $("title").value.trim() === draft.title ? draft.cues : [], replaces, retired: "", day: days(),
    evidence: spot ? [{ path: PATH, quote: spot.quote }] : [],
  };
  if (!fresh.title || !fresh.body) return;
  const line = rank.lineage(memories);
  const live = memories.filter(line.isCurrent);
  const close = live.filter((m) => sharesLines(m, fresh));
  close.push(...new rank.Index(live).similar(fresh).filter((m) => !close.includes(m)));
  const same = close.filter((m) => ![...replaces, ...separate].includes(m.id));
  if (same.length) {
    held = same;
    return draw();
  }
  do fresh.id = Array.from({ length: 6 }, () => "abcdefghjkmnpqrstuvwxyz23456789"[Math.floor(Math.random() * 31)]).join("");
  while (line.byId.has(fresh.id));
  memories.push(fresh);
  held = null;
  draftAt += 1;
  fill(DRAFTS[draftAt]);
  draw(fresh);
}
function fill(d) {
  draft = d;
  $("title").value = d ? d.title : "";
  $("why").value = d ? d.why : "";
}

function drawGutter() {
  const text = $("code").value;
  const marked = new Set();
  const { isCurrent } = rank.lineage(memories);
  for (const m of memories.filter(isCurrent)) {
    for (const e of m.evidence) {
      const at = rank.findLines(text, e.quote);
      if (at) e.quote.split("\n").forEach((_, i) => marked.add(at + i));
    }
  }
  $("gutter").replaceChildren(...text.split("\n").map((_, i) => el("span", { class: marked.has(i + 1) ? "held-line" : "" }, String(i + 1))));
  $("gutter").scrollTop = $("code").scrollTop;
}
function drawVerdict(saved) {
  if (held) {
    const ids = held.map((m) => m.id);
    $("verdict").replaceChildren(el("div", { class: "held" },
      el("p", { class: "warn" }, el("strong", {}, "Not saved yet. "), `This looks like the same subject as “${held[0].title}”${held.length > 1 ? ` and ${held.length - 1} more` : ""}. The agent has to say how they relate.`),
      el("div", { class: "row" },
        el("button", { type: "button", onclick: () => save(ids) }, "Mine replaces it"),
        el("button", { type: "button", onclick: () => save([], ids) }, "Both are true"))));
  } else if (saved) {
    $("verdict").replaceChildren(el("p", {}, el("strong", {}, "Saved "), el("span", { class: "id" }, saved.id), saved.evidence.length ? "." : ", with no evidence, so nothing can say when it goes stale."));
  } else $("verdict").replaceChildren();
}
function drawRests() {
  const spot = anchor();
  $("rests").textContent = spot ? `Rests on ${PATH}, line${spot.from === spot.to ? ` ${spot.from}` : `s ${spot.from} to ${spot.to}`}.` : "There is no connect() call in the file to point at, so this would be saved without evidence.";
}
function drawAnswer() {
  const query = $("q").value.trim();
  const { hits, missed } = rank.recall(memories, query);
  const scale = rulerScale([...hits, ...missed], MENO_SETTINGS);
  if (!query) return $("answer").replaceChildren(el("p", { class: "soft" }, "Ask something."));
  if (!hits.length) {
    return $("answer").replaceChildren(el("p", { class: "silence" }, "Nothing relevant is recorded."),
      el("p", { class: "soft" }, memories.length ? "It would rather say nothing than offer its nearest guess." : "Nothing has been saved yet. Save the decision and look here again."));
  }
  $("answer").replaceChildren(...hits.map((h) => el("article", { class: "hit" },
    el("h3", {}, h.memory.title),
    broken(h.memory) && el("p", { class: "warn" }, el("strong", {}, "Check first. "), `The lines it rests on are gone from ${PATH}. Look at the code before relying on this.`),
    el("p", {}, h.memory.body),
    el("p", { class: "soft" }, `Noted ${since(h.memory.day)}. ${h.weak ? "A weak match, and labelled as one." : ""}`),
    ruler(h, MENO_SETTINGS, scale))),
    el("p", { class: "soft" }, `The dotted line is the least score an agent gets an answer for. Past the solid one, MENO speaks up without being asked.`));
}
function drawGraph() {
  if (!memories.length) return $("graph").replaceChildren(el("p", { class: "soft" }, "Empty. Each memory will be one Markdown file here, committed with the code."));
  const line = rank.lineage(memories);
  const slug = (m) => m.title.normalize("NFKD").toLowerCase().replace(/[^a-z0-9]+/g, "-").replace(/^-|-$/g, "").slice(0, 48);
  const chain = (m) => [m, ...m.replaces.map((id) => line.byId.get(id)).flatMap(chain)];
  const node = (m) => {
    const now = line.isCurrent(m);
    const bad = now && broken(m);
    return el("li", { class: `node ${now ? (bad ? "check" : "now") : "past"}`, "data-id": m.id },
      el("strong", {}, m.title),
      el("span", { class: "says" }, now ? (bad ? "Check first: its lines are gone" : m.evidence.length ? "Current, and its lines still match" : "Current, nothing to check it against") : "Replaced. Asking for it finds the newer one"),
      el("code", { class: "file" }, `${slug(m)}-${m.id}.md`));
  };
  const old = new Set([...document.querySelectorAll(".node")].map((n) => n.dataset.id));
  $("graph").replaceChildren(...memories.filter(line.isCurrent).reverse().map((head) =>
    el("ol", { class: "chain" }, chain(head).flatMap((m, i) => [i > 0 && el("li", { class: "link" }, "replaces"), node(m)]))));
  for (const n of document.querySelectorAll(".node")) if (old.has(n.dataset.id)) n.style.animation = "none";
}
function drawClock() {
  const day = days();
  const date = on(day).toLocaleDateString(undefined, { year: "numeric", month: "long", day: "numeric" });
  const top = rank.recall(memories, $("q").value).hits[0];
  $("when").textContent = !day ? `${date}. Drag, and watch the score.`
    : top ? `${date}. The score is still ${top.score.toFixed(1)}. Age is shown and never scored: only a change in the code makes a memory suspect.`
    : `${date}. Nothing to rank for this question.`;
}
function draw(saved) {
  drawVerdict(saved);
  drawRests(); drawGutter(); drawAnswer(); drawGraph(); drawClock();
}
function reset() {
  memories = []; held = null; draftAt = 0;
  $("time").value = 0; $("code").value = SQLITE; $("q").value = TRIES[0];
  fill(DRAFTS[0]);
  draw();
}

$("composer").addEventListener("submit", (e) => { e.preventDefault(); save(); });
for (const id of ["title", "why"]) $(id).addEventListener("input", () => { if (held) { held = null; drawVerdict(); } });
$("q").addEventListener("input", () => { drawAnswer(); drawClock(); });
$("time").addEventListener("input", () => { drawAnswer(); drawClock(); });
$("code").addEventListener("input", () => { drawRests(); drawGutter(); drawAnswer(); drawGraph(); });
$("code").addEventListener("scroll", () => { $("gutter").scrollTop = $("code").scrollTop; });
$("move").addEventListener("click", () => { $("code").value = POSTGRES; draw(); });
$("back").addEventListener("click", () => { $("code").value = SQLITE; draw(); });
$("reset").addEventListener("click", reset);
$("tries").append(...TRIES.map((t) => el("button", { type: "button", onclick: () => { $("q").value = t; drawAnswer(); drawClock(); } }, t)));
reset();
