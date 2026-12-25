(() => {
  "use strict";
  const form = document.getElementById("search-form");
  const qInput = document.getElementById("q");
  const results = document.getElementById("results");
  const facetsEl = document.getElementById("facets");
  const summary = document.getElementById("summary");
  if (!form || !results || !facetsEl) return;
  const params = new URLSearchParams(location.search);
  const state = { q: params.get("q") || "", unit: params.get("unit") || "", type: params.get("type") || "", ot: params.get("ot") || "", coll: params.get("coll") || "", page: Math.max(1, parseInt(params.get("page") || "1", 10) || 1) };
  qInput.value = state.q;
  const defs = [["unit", "Unit"], ["type", "Type"], ["ot", "Object type"]];
  let ctrl = null;
  function el(tag, cls, text) { const n = document.createElement(tag); if (cls) n.className = cls; if (text != null) n.textContent = String(text); return n; }
  function clear(n) { while (n.firstChild) n.removeChild(n.firstChild); }
  function setUrl() { const p = new URLSearchParams(); for (const k of ["q", "unit", "type", "ot", "coll", "page"]) { if (state[k] && !(k === "page" && state[k] === 1)) p.set(k, state[k]); } const s = p.toString(); history.replaceState(null, "", s ? "/search?" + s : "/search"); }
  function run() {
    if (ctrl) ctrl.abort(); ctrl = new AbortController();
    const p = new URLSearchParams();
    for (const k of ["q", "unit", "type", "ot", "coll"]) if (state[k]) p.set(k, state[k]);
    p.set("page", state.page); p.set("per_page", "20");
    clear(results); clear(facetsEl); if (summary) summary.textContent = "Searching…";
    fetch("/api/search?" + p.toString(), { signal: ctrl.signal, headers: { Accept: "application/json" } })
      .then(r => r.json().then(d => ({ ok: r.ok, d })))
      .then(({ ok, d }) => {
        if (!ok || !d.ok) { if (summary) summary.textContent = (d && d.error) || "Search unavailable."; return; }
        if (summary) summary.textContent = d.total.toLocaleString() + " record" + (d.total === 1 ? "" : "s");
        const active = defs.filter(([k]) => state[k]);
        for (const [k] of active) { const b = el("button", "", "Clear " + k); b.type = "button"; b.addEventListener("click", () => { state[k] = ""; state.page = 1; setUrl(); run(); }); facetsEl.appendChild(b); facetsEl.appendChild(document.createTextNode(" ")); }
        for (const [kind, label] of defs) {
          const vals = (d.facets && d.facets[kind]) || [];
          if (!vals.length) continue;
          facetsEl.appendChild(el("h3", "", label));
          const ul = el("ul");
          for (const f of vals.slice(0, 10)) {
            const li = el("li"); const a = el("a", state[kind] === f.value ? "active" : "");
            const qp = new URLSearchParams(); for (const k of ["q", "unit", "type", "ot", "coll"]) { if (state[k] && k !== kind) qp.set(k, state[k]); }
            if (state[kind] !== f.value) qp.set(kind, f.value);
            const qs = qp.toString(); a.href = qs ? "/search?" + qs : "/search";
            a.appendChild(el("span", "", f.value)); a.appendChild(el("strong", "", f.count));
            a.addEventListener("click", e => { e.preventDefault(); state[kind] = state[kind] === f.value ? "" : f.value; state.page = 1; setUrl(); run(); });
            li.appendChild(a); ul.appendChild(li);
          }
          facetsEl.appendChild(ul);
        }
        if (!d.results.length) { results.appendChild(el("p", "note", "No matching records.")); return; }
        for (const r of d.results) {
          const card = el("article", "result"); const h = el("h2"); const a = el("a", "", r.title || r.id); a.href = r.url; h.appendChild(a); card.appendChild(h);
          card.appendChild(el("p", "", [r.unit, r.unit_name, r.type].filter(Boolean).join(" · ")));
          if (r.sub) card.appendChild(el("p", "", r.sub));
          if (r.ot) card.appendChild(el("p", "", r.ot));
          results.appendChild(card);
        }
        const pages = Math.ceil(d.total / d.per_page);
        if (pages > 1) { const nav = el("nav", "pager"); nav.setAttribute("aria-label", "Results pages"); const prev = el("button", "", "Previous"); prev.disabled = state.page <= 1; prev.onclick = () => { state.page--; setUrl(); run(); }; const next = el("button", "", "Next"); next.disabled = state.page >= pages; next.onclick = () => { state.page++; setUrl(); run(); }; nav.append(prev, el("span", "", "Page " + state.page + " of " + pages), next); results.appendChild(nav); }
      })
      .catch(err => { if (err && err.name === "AbortError") return; if (summary) summary.textContent = "Search temporarily unavailable."; });
  }
  form.addEventListener("submit", e => { e.preventDefault(); state.q = qInput.value.trim(); state.page = 1; setUrl(); run(); });
  if (state.q || state.unit || state.type || state.ot || state.coll) run();
})();
