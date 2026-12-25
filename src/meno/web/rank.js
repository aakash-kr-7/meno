// search.py and the evidence check from memory.py, for a page that has no Python.
// The word lists and weights are not repeated here: view.py hands them over as `settings`.
// tests/test_web.py runs both versions on every prompt in evals/ and fails if they differ.

function menoRank(settings) {
  const JOINED = "\u0e00-\u0eff\u3040-\u30ff\u3400-\u9fff\uac00-\ud7af";
  const VOWEL_SIGNS = "\u0300-\u036f\u0591-\u05c7\u064b-\u065f\u0900-\u0dff";
  const UNSPACED = new RegExp(`^[${JOINED}]`);
  const WORD = new RegExp(`[${JOINED}]+|(?:(?![${JOINED}])[\\p{L}\\p{N}]|[${VOWEL_SIGNS}])+`, "gu");
  const ENDINGS = ["ization", "isation", "ation", "ating", "ated", "ment", "ate", "ing", "ion", "ed", "er", "or", "ly"];
  const stop = new Set(settings.stop);
  const common = new Set(settings.common);
  const sum = (xs) => xs.reduce((a, b) => a + b, 0);

  function words(text, split = true) {
    const out = [];
    for (const raw of text.match(WORD) || []) {
      if (UNSPACED.test(raw)) {
        for (let i = 0; i < Math.max(raw.length - 1, 1); i++) out.push(raw.slice(i, i + 2));
        continue;
      }
      const spaced = split ? raw.replace(/([a-z0-9])([A-Z])|([A-Z])([A-Z][a-z])/g, "$1$3 $2$4") : raw;
      const parts = spaced.toLowerCase().split(" ");
      if (parts.length > 1) out.push(raw.toLowerCase());
      out.push(...parts);
    }
    return out.filter((w) => [...w].length > 1 && !stop.has(w));
  }

  function stem(word) {
    let w = Object.hasOwn(settings.aliases, word) ? settings.aliases[word] : word;
    if (w.length > 3 && w.endsWith("ies")) w = w.slice(0, -3) + "y";
    else if (w.length > 3 && w.endsWith("s") && !/(ss|us|is)$/.test(w)) w = w.slice(0, -1);
    for (const end of ENDINGS) {
      const root = w.slice(0, -end.length);
      if (w.endsWith(end) && root.length >= 3 && /[aeiouy]/.test(root)) {
        w = root;
        if (w.length > 3 && w.at(-1) === w.at(-2) && !"ls".includes(w.at(-1))) w = w.slice(0, -1);
        break;
      }
    }
    return w.length > 3 && "ey".includes(w.at(-1)) ? w.slice(0, -1) : w;
  }

  function terms(text) {
    const out = new Map();
    for (const w of words(text)) if (!out.has(stem(w))) out.set(stem(w), w);
    return out;
  }

  class Index {
    constructor(memories, subject = (m) => m.id) {
      const seen = new Map();
      this.docs = memories.map((m) => {
        const tf = new Map();
        const fields = {
          title: m.title, cues: m.cues.join(" "), body: m.body, path: m.evidence.map((e) => e.path).join(" "),
        };
        for (const [name, text] of Object.entries(fields)) {
          for (const w of words(text)) tf.set(stem(w), (tf.get(stem(w)) || 0) + settings.weights[name]);
        }
        for (const t of tf.keys()) seen.set(t, (seen.get(t) || new Set()).add(subject(m)));
        return { m, tf, length: sum([...tf.values()]) };
      });
      this.df = new Map([...seen].map(([t, who]) => [t, who.size]));
      this.subjects = new Set([...seen.values()].flatMap((who) => [...who])).size;
      this.mean = this.docs.length ? sum(this.docs.map((d) => d.length)) / this.docs.length : 1;
    }

    weight(term) {
      const n = Math.max(this.subjects, 30);
      const idf = (df) => Math.log(1 + (n - df + 0.5) / (df + 0.5));
      return ((3 * idf(this.df.get(term) || 0)) / idf(1)) * (common.has(term) ? 0.25 : 1);
    }

    askedWeight(term) {
      const everywhere = this.subjects >= 3 && (this.df.get(term) || 0) > this.subjects / 2 && !common.has(term);
      return this.weight(term) * (everywhere ? 0.25 : 1);
    }

    // Every memory that shares a word with the query, and what each word added.
    explain(query) {
      const { k1, b, coverage, long } = settings;
      const asked = terms(query);
      const whole = sum([...asked.keys()].map((t) => this.askedWeight(t))) || 1;
      const scale = Math.max(1, asked.size / long);
      const found = [];
      for (const { m, tf, length } of this.docs) {
        const norm = k1 * (1 - b + (b * length) / this.mean);
        const parts = [...asked.keys()]
          .filter((t) => tf.has(t))
          .map((t) => ({ term: t, word: asked.get(t), points: (this.askedWeight(t) * tf.get(t) * (k1 + 1)) / (tf.get(t) + norm) }));
        if (!parts.length) continue;
        const covered = sum(parts.map((p) => this.askedWeight(p.term))) / whole;
        const boost = 1 + coverage * covered ** 2;
        for (const p of parts) p.points *= boost;
        parts.sort((x, y) => y.points - x.points);
        found.push({ memory: m, score: sum(parts.map((p) => p.points)), parts });
      }
      return { scale, found: found.sort((x, y) => y.score - x.score) };
    }

    vector(m) {
      const tf = new Map();
      for (const [text, w] of [[m.title, 3], [m.cues.join(" "), 1], [m.body, 1]]) {
        for (const word of words(text, false)) tf.set(stem(word), (tf.get(stem(word)) || 0) + w);
      }
      return new Map([...tf].map(([t, n]) => [t, (1 + Math.log(n)) * this.weight(t)]));
    }

    closeness(a, b) {
      const [va, vb] = [this.vector(a), this.vector(b)];
      const dot = sum([...va].map(([t, v]) => v * (vb.get(t) || 0)));
      const square = (v) => sum([...v.values()].map((x) => x * x));
      const size = Math.sqrt(square(va) * square(vb));
      return size ? dot / size : 0;
    }

    similar(fresh) {
      return this.docs
        .map(({ m }) => ({ m, s: this.closeness(fresh, m) }))
        .filter(({ s }) => s >= settings.sameSubject)
        .sort((x, y) => y.s - x.s)
        .map(({ m }) => m);
    }
  }

  // What `Project` works out from `replaces`: which memories hold now.
  function lineage(memories) {
    const byId = new Map(memories.map((m) => [m.id, m]));
    const newer = new Map();
    for (const m of memories) for (const old of m.replaces) newer.set(old, [...(newer.get(old) || []), m.id]);
    const heads = (id) => {
      if (newer.has(id)) return [...new Map(newer.get(id).flatMap(heads).map((h) => [h.id, h])).values()];
      const m = byId.get(id);
      return m && !m.retired ? [m] : [];
    };
    const subject = (m) => heads(m.id).map((h) => h.id).sort()[0] || m.id;
    return { byId, newer, heads, subject, isCurrent: (m) => !m.retired && !newer.has(m.id) };
  }

  // `Project.recall`, plus the matches that were too weak to return.
  function recall(memories, query, { limit = 5, floor = settings.asked } = {}) {
    const line = lineage(memories);
    const { scale, found } = new Index(memories, line.subject).explain(query);
    const bar = floor * scale;
    const best = new Map();
    const below = new Map();
    for (const hit of found) {
      for (const head of line.heads(hit.memory.id)) {
        const via = head.id === hit.memory.id ? null : hit.memory;
        const inn = hit.score >= bar;
        const score = inn ? Math.max(hit.score * (via ? 0.9 : 1), floor) : hit.score;
        const into = inn ? best : below;
        if (!into.has(head.id) || score > into.get(head.id).score) {
          into.set(head.id, { memory: head, score, via, parts: hit.parts, weak: score < settings.unasked });
        }
      }
    }
    const ranked = [...best.values()].sort((x, y) => y.score - x.score).slice(0, limit);
    const hits = ranked.filter((h) => h.score >= settings.tail * ranked[0].score);
    const shown = new Set(hits.map((h) => h.memory.id));
    const missed = [...best.values(), ...below.values()]
      .filter((h) => !shown.has(h.memory.id) && shown.add(h.memory.id))
      .sort((x, y) => y.score - x.score);
    return { hits, missed, bar };
  }

  // The line where a quote stands in a file now, or null. Indentation and blank lines do not count.
  function findLines(text, quote) {
    const solid = (s) => s.split(/\r\n|\n|\r/).map((l, i) => [i + 1, l.trim()]).filter(([, l]) => l);
    const [have, want] = [solid(text), solid(quote)];
    for (let i = 0; want.length && i + want.length <= have.length; i++) {
      if (want.every(([, l], j) => have[i + j][1] === l)) return have[i][0];
    }
    return null;
  }

  return { words, stem, terms, Index, lineage, recall, findLines, settings };
}
