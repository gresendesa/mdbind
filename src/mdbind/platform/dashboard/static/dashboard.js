"use strict";
// Every page works without this file. It shows moments in the local time, closes the contents
// on a phone, and brings new data when the memory changes.
(() => {
  const page = () => document.getElementById("page");
  const enhance = () => {
    for (const e of document.querySelectorAll("time[data-moment]"))
      e.textContent = new Date(e.dateTime).toLocaleString(document.documentElement.lang, { dateStyle: "long", timeStyle: "short" });
    if (innerWidth <= 860) for (const e of document.querySelectorAll("[data-phone-closed]")) e.open = false;
    // not scrollIntoView: it would move the start of the keyboard past the first links
    const tab = document.querySelector(".tabs [aria-current]");
    if (tab) tab.parentElement.scrollLeft = tab.offsetLeft - (innerWidth - tab.offsetWidth) / 2;
  };
  // an address such as #DEC-027 opens the record that it names
  const reveal = () => {
    const e = location.hash && document.getElementById(decodeURIComponent(location.hash.slice(1)));
    if (e && e.tagName === "DETAILS") { e.open = true; e.scrollIntoView(); }
  };
  enhance();
  let shown = page().querySelector("main").innerHTML; // before any other script draws on it
  reveal();
  addEventListener("hashchange", reveal);
  // a choice in a list is applied at once; the search waits for Enter or its button
  document.addEventListener("change", (e) => {
    if (e.target.matches(".find select")) e.target.form.requestSubmit();
  });
  let tag = null, busy = false;
  const look = async () => {
    if (busy || document.hidden) return;
    busy = true;
    try {
      const answer = await fetch(location.pathname + location.search, { headers: tag ? { "If-None-Match": tag } : {}, cache: "no-store" });
      if (answer.redirected) return location.reload(); // the session ended: go to the sign-in
      const fresh = answer.headers.get("ETag");
      if (answer.status !== 200 || !fresh || fresh === tag) return;
      const first = tag === null;
      const reading = page().querySelector("main").contains(document.activeElement) || String(getSelection());
      if (!first && reading) return; // not under the hands of the reader; the next look tries again
      tag = fresh;
      if (first) return;
      const next = new DOMParser().parseFromString(await answer.text(), "text/html").getElementById("page");
      if (!next) return;
      const open = [...page().querySelectorAll("details")].map((d) => [d.querySelector("summary").textContent, d.open]);
      const x = scrollX, y = scrollY;
      page().replaceWith(document.adoptNode(next));
      enhance();
      const main = page().querySelector("main").innerHTML, changed = main !== shown;
      shown = main;
      const now = [...page().querySelectorAll("details")];
      for (const [text, state] of open) {
        const found = now.find((d) => d.querySelector("summary").textContent === text);
        if (found) found.open = state;
      }
      scrollTo(x, y);
      const news = document.getElementById("news");
      document.dispatchEvent(new Event("mdb:page"));
      if (changed) news.textContent = news.dataset.text;
    } catch {
      // the server is away: keep what is on the screen
    } finally {
      busy = false;
    }
  };
  if (!document.querySelector(".enter")) {
    look();
    setInterval(look, 30000);
    document.addEventListener("visibilitychange", look);
  }
})();
