"use strict";
// Draws the map of the files. Without this file, the page has the same links in lists.
// Names and titles come from the memory: they enter the page only as text, never as HTML.
(() => {
  const ZOOM = [0.1, 6], STEPS = 300;
  let kept = null, laid = { key: null, at: null }; // survive the arrival of new data

  const make = (tag, text, name) => {
    const e = document.createElement(tag);
    if (text !== undefined) e.textContent = text;
    if (name) e.className = name;
    return e;
  };
  const fill = (text, values) => text.replace(/\{(\w+)\}/g, (all, k) => (k in values ? values[k] : all));
  const plain = (text) => text.normalize("NFKD").replace(/\p{M}/gu, "").toLowerCase();

  // The same files are always in the same places: each one starts where its own ID says, and the
  // rest is only sums, products, and square roots, which every browser makes in the same way.
  const start = (id) => {
    let a = 2166136261, b = 16777619;
    for (let i = 0; i < id.length; i++) {
      a = Math.imul(a ^ id.charCodeAt(i), 16777619);
      b = Math.imul(b ^ a, 2246822519);
    }
    a = Math.imul(a ^ (a >>> 15), 2246822519), b = Math.imul(b ^ (b >>> 13), 3266489917);
    return [((a ^ (a >>> 13)) >>> 0) / 4294967296 - 0.5, ((b ^ (b >>> 16)) >>> 0) / 4294967296 - 0.5];
  };
  const place = (nodes, links) => {
    const n = nodes.length, side = 60 * Math.sqrt(n);
    const x = new Float64Array(n), y = new Float64Array(n), vx = new Float64Array(n), vy = new Float64Array(n);
    nodes.forEach((p, i) => { const [a, b] = start(p.id); x[i] = a * side; y[i] = b * side; });
    const tied = links.filter((e) => !e.from.list && !e.to.list).map((e) => [e.from.i, e.to.i, e.how === 2 ? 0.008 : 0.05]);
    for (let k = 0; k < STEPS; k++) {
      const heat = 1 - k / STEPS;
      for (let i = 0; i < n; i++) {
        const xi = x[i], yi = y[i], ri = nodes[i].r + 9;
        let fx = 0, fy = 0;
        for (let j = i + 1; j < n; j++) {
          const dx = xi - x[j], dy = yi - y[j], q = dx * dx + dy * dy + 1;
          if (q > 160000) continue;
          const close = ri + nodes[j].r, f = (1500 * heat) / q + (q < close * close ? 0.12 : 0);
          fx += dx * f; fy += dy * f; vx[j] -= dx * f; vy[j] -= dy * f;
        }
        vx[i] += fx - xi * 0.012 * heat; vy[i] += fy - yi * 0.012 * heat;
      }
      for (const [a, b, pull] of tied) {
        const dx = x[b] - x[a], dy = y[b] - y[a], d = Math.sqrt(dx * dx + dy * dy) + 0.1, f = ((d - 70) / d) * pull * heat;
        vx[a] += dx * f; vy[a] += dy * f; vx[b] -= dx * f; vy[b] -= dy * f;
      }
      for (let i = 0; i < n; i++) {
        const v = Math.sqrt(vx[i] * vx[i] + vy[i] * vy[i]), cut = v > 60 ? 60 / v : 1; // nothing is thrown away
        x[i] += vx[i] * cut; y[i] += vy[i] * cut; vx[i] *= 0.55 * cut; vy[i] *= 0.55 * cut;
      }
    }
    for (let k = 0, touching = true; k < 60 && touching; k++) { // no point hides another
      touching = false;
      for (let i = 0; i < n; i++) for (let j = i + 1; j < n; j++) {
        const dx = x[i] - x[j], dy = y[i] - y[j], room = nodes[i].r + nodes[j].r + 7, q = dx * dx + dy * dy;
        if (q >= room * room || !q) continue;
        const d = Math.sqrt(q), f = (room - d) / d / 2;
        x[i] += dx * f; y[i] += dy * f; x[j] -= dx * f; y[j] -= dy * f;
        touching = true;
      }
    }
    return [x, y];
  };

  const begin = () => {
    const root = document.querySelector("[data-map]");
    if (!root) return;
    const $ = (s) => root.querySelector(s);
    const D = JSON.parse(root.dataset.map), W = D.words, chips = document.querySelector(".chips"), form = document.querySelector(".find.one");
    const nodes = D.points.map(([id, title, kind, meaning, status, href, count, list], i) =>
      ({ i, id, title, kind, meaning, status, href, count, list: !!list, r: Math.min(26, 5 + Math.sqrt(count) * 2.6), in: [], out: [], text: plain(id + " " + title) }));
    const byId = new Map(nodes.map((p) => [p.id, p]));
    const links = D.lines.map(([a, b, how]) => ({ from: nodes[a], to: nodes[b], how }));
    for (const e of links) { e.from.out.push(e); e.to.in.push(e); }
    const shapes = D.shapes.map((d) => new Path2D(d));
    if (laid.key !== root.dataset.map) laid = { key: root.dataset.map, at: place(nodes, links) };
    nodes.forEach((p, i) => { p.x = laid.at[0][i]; p.y = laid.at[1][i]; });

    const stage = $(".stage"), canvas = $("canvas"), g = canvas.getContext("2d"), tip = $(".tip"), card = $(".chosen"), side = $(".side");
    stage.hidden = chips.hidden = false;
    const buttons = [...chips.querySelectorAll("button")];
    const F = Object.fromEntries(buttons.map((b) => [b.dataset.f, b.getAttribute("aria-pressed") === "true"]));
    const memory = "map:" + location.pathname;
    const how = performance.getEntriesByType("navigation")[0]?.type;
    if (!kept && (how === "back_forward" || how === "reload")) try { kept = JSON.parse(sessionStorage.getItem(memory)); } catch { /* as in the first visit */ }
    let w = 0, h = 0, z = 1, ox = 0, oy = 0, pick = byId.get(kept && "pick" in kept ? kept.pick : D.at) || null;
    if (kept) for (const k in F) if (k in kept.filters) F[k] = !!kept.filters[k];

    const visible = (p) => F["k" + p.kind] && (p.meaning === "doc" || F[p.meaning]) && (!p.list || F.lists || p === pick);
    const drawn = (e) => visible(e.from) && visible(e.to) && (e.how !== 2 || F.text || e.from === pick || e.to === pick);
    const near = (p) => new Set([p, ...p.in.filter(drawn).map((e) => e.from), ...p.out.filter(drawn).map((e) => e.to)]);
    const remember = () => {
      kept = { filters: { ...F }, pick: pick && pick.id, view: [z, ox, oy, w, h] };
      try { sessionStorage.setItem(memory, JSON.stringify(kept)); } catch { /* private window */ }
    };
    const show = () => {
      for (const b of buttons) b.setAttribute("aria-pressed", F[b.dataset.f]);
    };

    // -- drawing
    const probe = make("i");
    probe.hidden = true;
    root.append(probe);
    let C = null, widths = new Map();
    const width = (text) => {
      if (!widths.has(text)) widths.set(text, g.measureText(text).width);
      return widths.get(text);
    };
    const colors = () => {
      const of = (name) => { probe.style.color = `var(--${name})`; return getComputedStyle(probe).color; };
      C = { ink: of("ink"), ground: of("soft"), line: of("mut"), link: of("link"), done: of("done"), active: of("active"), blocked: of("stop"), waiting: of("rest"), dropped: of("gone"), unknown: of("gone"), doc: of("bar") };
    };
    const paint = () => {
      const dpr = devicePixelRatio || 1, around = pick && visible(pick) ? near(pick) : null, scale = Math.sqrt(z);
      g.setTransform(dpr, 0, 0, dpr, 0, 0);
      g.clearRect(0, 0, w, h);
      const line = (e) => { g.moveTo(e.from.x * z + ox, e.from.y * z + oy); g.lineTo(e.to.x * z + ox, e.to.y * z + oy); };
      const some = links.filter(drawn), mine = (e) => around && (e.from === pick || e.to === pick);
      g.strokeStyle = C.line; g.lineWidth = 1;
      for (const text of [true, false]) { // all of one kind at once: many lines, one after the other, are slow
        g.globalAlpha = around ? 0.09 : text ? 0.25 : 0.5;
        g.setLineDash(text ? [4, 4] : []);
        g.beginPath();
        for (const e of some) if ((e.how === 2) === text && !mine(e)) line(e);
        g.stroke();
      }
      g.globalAlpha = 0.9; g.strokeStyle = g.fillStyle = C.link; g.lineWidth = 1.8;
      for (const e of some) {
        if (!mine(e)) continue;
        g.setLineDash(e.how === 2 ? [4, 4] : []);
        g.beginPath(); line(e); g.stroke();
        const bx = e.to.x * z + ox, by = e.to.y * z + oy, t = Math.atan2(by - e.from.y * z - oy, bx - e.from.x * z - ox), q = e.to.r * scale + 4;
        g.beginPath();
        g.moveTo(bx - q * Math.cos(t), by - q * Math.sin(t));
        for (const turn of [-0.4, 0.4]) g.lineTo(bx - (q + 10) * Math.cos(t + turn), by - (q + 10) * Math.sin(t + turn));
        g.fill();
      }
      g.setLineDash([]);
      const labels = [];
      for (const p of nodes) {
        if (!visible(p)) continue;
        const x = p.x * z + ox, y = p.y * z + oy, s = (p.r * scale) / 8;
        g.save();
        g.globalAlpha = around && !around.has(p) ? 0.15 : 1;
        g.translate(x, y); g.scale(s, s); g.translate(-10, -10);
        g.fillStyle = C[p.meaning]; g.strokeStyle = p === pick ? C.ink : C.ground; g.lineWidth = (p === pick ? 3 : 2) / s;
        g.fill(shapes[p.kind]); g.stroke(shapes[p.kind]);
        g.restore();
        if ((!around || around.has(p)) && x > 0 && x < w && y > 0 && y < h) labels.push([p, x, y + p.r * scale + 14]);
      }
      g.globalAlpha = 1; g.font = "500 12px Figtree,system-ui,sans-serif"; g.textAlign = "center"; g.lineJoin = "round";
      labels.sort((a, b) => (b[0] === pick) - (a[0] === pick) || b[0].r - a[0].r || a[0].i - b[0].i);
      const taken = [];
      for (const [p, x, y] of labels) {
        const whole = z > 1.5 || p === pick || (around && around.size < 14);
        const name = whole ? p.title : p.meaning === "doc" ? p.id.split("/").pop() : p.id;
        const text = name.length > 30 ? name.slice(0, 29) + "…" : name, half = width(text) / 2 + 4;
        if (taken.some((b) => Math.abs(b[0] - x) < b[2] + half && Math.abs(b[1] - y) < 15)) continue;
        taken.push([x, y, half]);
        g.lineWidth = 4; g.strokeStyle = C.ground; g.strokeText(text, x, y);
        g.fillStyle = C.ink; g.fillText(text, x, y);
      }
    };
    let waiting = false;
    const draw = () => {
      if (waiting) return;
      waiting = true;
      requestAnimationFrame(() => { waiting = false; if (canvas.isConnected && w) { paint(); remember(); } });
    };
    const fit = (found) => {
      const l = found.length ? found : nodes;
      let a = Infinity, b = -Infinity, c = Infinity, d = -Infinity;
      for (const p of l) { a = Math.min(a, p.x - p.r); b = Math.max(b, p.x + p.r); c = Math.min(c, p.y - p.r); d = Math.max(d, p.y + p.r); }
      const free = h - (card.offsetHeight ? card.offsetHeight + 8 : 0); // on a phone, a card covers the bottom
      z = Math.max(ZOOM[0], Math.min(2.2, (w - 60) / (b - a), (free - 70) / (d - c)));
      ox = w / 2 - ((a + b) / 2) * z; oy = free / 2 - ((c + d) / 2) * z;
    };
    const zoom = (by, x = w / 2, y = h / 2) => {
      const next = Math.min(ZOOM[1], Math.max(ZOOM[0], z * by));
      ox = x - ((x - ox) * next) / z; oy = y - ((y - oy) * next) / z; z = next;
      draw();
    };

    // -- the lists beside it
    const pager = (list, step = 10) => {
      const box = make("div");
      if (!list.length) { box.append(make("p", W.none, "s")); return box; }
      const ul = make("ul", undefined, "l pt"), more = make("button", undefined, "go wide");
      more.type = "button";
      let n = 0;
      const next = () => {
        const first = n;
        for (const p of list.slice(n, n + step)) {
          const li = make("li"), text = make("div"), a = make("a", p.title), icon = document.createElementNS("http://www.w3.org/2000/svg", "svg"), path = document.createElementNS("http://www.w3.org/2000/svg", "path");
          icon.setAttribute("class", "mk " + p.meaning); icon.setAttribute("viewBox", "0 0 20 20"); icon.setAttribute("aria-hidden", "true");
          path.setAttribute("d", D.shapes[p.kind]); icon.append(path);
          a.href = "?at=" + encodeURIComponent(p.id); a.dataset.n = p.i;
          text.append(a, make("div", `${p.status}, ${p.id}`, "s")); li.append(icon, text); ul.append(li);
        }
        n = Math.min(n + step, list.length);
        more.hidden = n === list.length;
        more.textContent = fill(W.more, { n: Math.min(step, list.length - n), left: list.length - n });
        if (first) ul.children[first].querySelector("a").focus();
      };
      more.onclick = next;
      next();
      box.append(ul, more);
      return box;
    };
    const heading = (tag, text, n, name) => {
      const e = make(tag, text + " ", name);
      if (n !== undefined) e.append(make("small", n));
      return e;
    };
    const byCount = (a, b) => b.count - a.count || a.i - b.i;
    const beside = (found) => {
      const p = pick && visible(pick) ? pick : null, out = [];
      card.hidden = !p;
      if (found) out.push(heading("h2", W.matches, found.length), pager(found));
      else if (p) {
        const open = make("a", W.open), line = make("p"), clear = make("button", W.clear, "go");
        open.href = p.href; line.append(open); clear.type = "button"; clear.onclick = () => choose(null, { focus: true });
        out.push(heading("h2", p.title), make("p", `${p.status}, ${p.id}`, "s"), line, clear);
        if (D.part && D.at !== p.id) {
          const all = make("a", W.around), row = make("p");
          all.href = "?at=" + encodeURIComponent(p.id); row.append(all); out.push(row);
        }
        for (const [name, list] of [[W.to, p.in.map((e) => e.from)], [W.of, p.out.map((e) => e.to)]]) {
          const l = list.filter(visible);
          out.push(heading("h3", name, l.length, "g"), pager(l));
        }
        const links = make("button", W.links, "go");
        links.type = "button"; links.onclick = () => side.scrollIntoView({ block: "start" });
        card.replaceChildren(make("b", p.title), links);
      } else {
        const l = nodes.filter(visible).sort(byCount);
        out.push(heading("h2", W.in_view, l.length));
        if (l.length) out.push(make("p", W.in_view_help, "s"), pager(l)); else out.push(make("p", W.hidden, "s"));
      }
      out[0].tabIndex = -1;
      side.replaceChildren(...out);
      side.scrollTop = 0;
    };
    const choose = (p, { go = false, focus = false } = {}) => {
      pick = p;
      if (p) { // what a person asks to see appears, whatever the filters say
        F["k" + p.kind] = true;
        if (p.meaning !== "doc") F[p.meaning] = true;
        show();
      }
      if (!D.part) history.replaceState(null, "", p ? "?at=" + encodeURIComponent(p.id) : location.pathname);
      beside();
      if (go && p) {
        fit([...near(p)]);
        const top = stage.getBoundingClientRect().top;
        if (top < 0 || top > innerHeight / 2) stage.scrollIntoView({ block: "start" });
      }
      if (focus) side.querySelector("h2").focus({ preventScroll: true });
      draw();
    };
    side.addEventListener("click", (e) => {
      const a = e.target.closest("a[data-n]");
      if (!a || e.ctrlKey || e.metaKey || e.shiftKey) return;
      e.preventDefault();
      choose(nodes[a.dataset.n], { go: true, focus: true });
    });

    // -- hands
    const at = (x, y, reach) => {
      let best = null, least = reach;
      for (const p of nodes) {
        if (!visible(p)) continue;
        const dx = p.x * z + ox - x, dy = p.y * z + oy - y, d = Math.sqrt(dx * dx + dy * dy) - p.r * Math.sqrt(z);
        if (d < least) { least = d; best = p; }
      }
      return best;
    };
    const hands = { in: () => zoom(1.4), out: () => zoom(1 / 1.4), all: () => { fit(nodes.filter(visible)); draw(); } };
    $(".zoom").addEventListener("click", (e) => { const b = e.target.closest("button"); if (b) hands[b.dataset.z](); });
    canvas.addEventListener("wheel", (e) => {
      e.preventDefault();
      const lines = e.deltaMode === 1 ? 30 : 1;
      zoom(Math.exp(-Math.max(-200, Math.min(200, e.deltaY * lines)) * (e.ctrlKey ? 0.008 : 0.0015)), e.offsetX, e.offsetY);
    }, { passive: false });
    const down = new Map();
    let moved = false;
    canvas.addEventListener("pointerdown", (e) => {
      canvas.setPointerCapture(e.pointerId);
      if (!down.size) moved = false;
      down.set(e.pointerId, [e.offsetX, e.offsetY]);
      tip.hidden = true;
    });
    canvas.addEventListener("pointermove", (e) => {
      const from = down.get(e.pointerId), x = e.offsetX, y = e.offsetY;
      if (from) {
        const dx = x - from[0], dy = y - from[1], other = [...down].find(([id]) => id !== e.pointerId)?.[1];
        if (!moved && dx * dx + dy * dy < 25) return; // a finger is never still
        moved = true;
        down.set(e.pointerId, [x, y]);
        if (other) {
          const far = (px, py) => Math.max(1, Math.hypot(px - other[0], py - other[1]));
          ox += dx / 2; oy += dy / 2;
          zoom(far(x, y) / far(...from), (x + other[0]) / 2, (y + other[1]) / 2);
        } else { ox += dx; oy += dy; draw(); }
        return;
      }
      if (e.pointerType === "touch") return;
      const p = at(x, y, 9);
      canvas.className = p ? "on" : "";
      tip.hidden = !p;
      if (!p) return;
      tip.textContent = fill(W.tip, { title: p.title, status: p.status, n: p.count });
      tip.style.left = Math.max(4, Math.min(x + 14, w - tip.offsetWidth - 4)) + "px";
      tip.style.top = Math.min(y + 16, h - tip.offsetHeight - 4) + "px";
    });
    canvas.addEventListener("pointerup", (e) => {
      if (down.delete(e.pointerId) && !moved && !down.size) choose(at(e.offsetX, e.offsetY, e.pointerType === "touch" ? 18 : 9));
    });
    canvas.addEventListener("pointercancel", (e) => down.delete(e.pointerId));
    canvas.addEventListener("pointerleave", () => { tip.hidden = true; });
    canvas.addEventListener("keydown", (e) => {
      const move = { ArrowLeft: [60, 0], ArrowRight: [-60, 0], ArrowUp: [0, 60], ArrowDown: [0, -60] }[e.key];
      if (e.ctrlKey || e.metaKey || e.altKey) return;
      if (move) { ox += move[0]; oy += move[1]; draw(); }
      else if (e.key === "+" || e.key === "=") hands.in();
      else if (e.key === "-") hands.out();
      else if (e.key === "0") hands.all();
      else if (e.key === "Escape") choose(null);
      else return;
      e.preventDefault();
    });

    // -- filters and search
    chips.addEventListener("click", (e) => {
      const b = e.target.closest("button");
      if (!b) return;
      F[b.dataset.f] = !F[b.dataset.f];
      show(); beside(); draw();
    });
    const field = form.elements.q, said = document.getElementById("map-said"), known = make("datalist");
    known.id = "map-files";
    for (const p of nodes) { const o = make("option"); o.value = `${p.id}: ${p.title}`; known.append(o); }
    form.append(known);
    field.setAttribute("list", known.id);
    const exact = (text) => nodes.find((p) => text === `${p.id}: ${p.title}` || text.toLowerCase() === p.id.toLowerCase());
    field.addEventListener("input", () => {
      const p = field.value.includes(": ") && exact(field.value); // chosen from the suggestions
      if (p) choose(p, { go: true });
    });
    form.addEventListener("submit", (e) => {
      const text = field.value.trim(), terms = plain(text).split(/\s+/).filter(Boolean);
      const one = exact(text), found = one ? [one] : terms.length ? nodes.filter((p) => terms.every((term) => p.text.includes(term))).sort(byCount) : [];
      if (terms.length && !one && (D.part || !found.length)) return; // the server knows every file, and the records inside them
      e.preventDefault();
      said.textContent = "";
      if (found.length === 1) choose(found[0], { go: true });
      else {
        choose(null);
        if (found.length) { beside(found); fit(found); }
      }
    });

    // -- size and colors
    let first = true;
    const size = new ResizeObserver(() => {
      if (!canvas.isConnected) return size.disconnect();
      if (!canvas.clientWidth) return;
      const cx = w / 2, cy = h / 2, dpr = devicePixelRatio || 1;
      w = canvas.clientWidth; h = canvas.clientHeight;
      canvas.width = Math.round(w * dpr); canvas.height = Math.round(h * dpr);
      if (first) {
        first = false;
        if (kept && kept.view && kept.view.every(Number.isFinite) && kept.view[0] > 0) {
          const [kz, kx, ky, kw, kh] = kept.view;
          z = Math.min(ZOOM[1], Math.max(ZOOM[0], kz)); ox = kx + (w - kw) / 2; oy = ky + (h - kh) / 2;
        } else fit(pick ? [...near(pick)] : nodes.filter(visible));
      } else { ox += w / 2 - cx; oy += h / 2 - cy; }
      paint();
      remember();
    });
    const again = () => { if (canvas.isConnected) { colors(); draw(); } };
    matchMedia("(prefers-color-scheme: dark)").addEventListener("change", again);
    document.fonts?.ready.then(() => { widths = new Map(); again(); });
    colors();
    if (pick) { F["k" + pick.kind] = true; if (pick.meaning !== "doc") F[pick.meaning] = true; }
    show();
    if (pick || !D.found) beside(); // what the server found for a search is already there
    size.observe(canvas);
  };
  begin();
  document.addEventListener("mdb:page", begin);
})();
