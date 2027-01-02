// ==UserScript==
// @name         subfeed: send the posts a subreddit shows you
// @namespace    batlab/subfeed
// @version      1.0.0
// @description  On a subreddit's page, sends the posts you see to subfeed, for a feed Reddit won't let subfeed read (shown only to people signed in). Nothing else leaves the page.
// @match        https://www.reddit.com/r/*
// @match        https://old.reddit.com/r/*
// @grant        GM_xmlhttpRequest
// @grant        GM_getValue
// @grant        GM_setValue
// @grant        GM_registerMenuCommand
// @connect      subfeed.homelab.lan
// @run-at       document-idle
// @noframes
// ==/UserScript==

(() => {
  "use strict";

  const base = () => GM_getValue("base", "http://subfeed.homelab.lan").replace(/\/+$/, "");
  const key = () => GM_getValue("key", "");

  GM_registerMenuCommand("Set subfeed's API key", () => {
    const value = prompt("subfeed API key (Settings, API keys; permission: Manage feeds). Empty removes it.", "");
    if (value !== null) { GM_setValue("key", value.trim()); location.reload(); }
  });
  GM_registerMenuCommand("Set subfeed's address", () => {
    const value = prompt("subfeed's address", base());
    if (value) { GM_setValue("base", value.trim()); location.reload(); }
  });

  // ---- a small message, bottom right, gone after a while --------------------------------
  let box;
  const say = (text, bad = false) => {
    if (!box) {
      box = document.createElement("div");
      box.style.cssText = "position:fixed;right:12px;bottom:12px;z-index:2147483647;max-width:340px;padding:8px 12px;"
        + "border-radius:8px;font:13px/1.4 system-ui,sans-serif;color:#fff;box-shadow:0 2px 8px rgba(0,0,0,.35)";
      document.body.append(box);
    }
    box.textContent = `subfeed: ${text}`;
    box.style.background = bad ? "#b3261e" : "#1f6f43";
    box.hidden = false;
    clearTimeout(say.timer);
    say.timer = setTimeout(() => { box.hidden = true; }, bad ? 12000 : 5000);
  };

  const call = (method, path, body) => new Promise((resolve, reject) => {
    GM_xmlhttpRequest({
      method, url: base() + path, timeout: 20000,
      headers: { "X-Api-Key": key(), "Content-Type": "application/json" },
      data: body ? JSON.stringify(body) : undefined,
      onload: (r) => {
        let data = null;
        try { data = JSON.parse(r.responseText); } catch { /* not JSON */ }
        if (r.status >= 200 && r.status < 300) resolve(data);
        else reject(new Error(r.status === 401 || r.status === 403
          ? "the API key is refused (Violentmonkey menu: Set subfeed's API key; it needs Manage feeds)"
          : (data && data.detail) || `answered ${r.status}`));
      },
      onerror: () => reject(new Error(`can't reach ${base()}`)),
      ontimeout: () => reject(new Error(`${base()} didn't answer in time`)),
    });
  });

  // ---- the posts the page shows -----------------------------------------------------------
  const absolute = (href) => (href && href.startsWith("/") ? `https://www.reddit.com${href}` : href || null);
  const seconds = (iso) => Date.parse(String(iso).replace(/([+-]\d\d)(\d\d)$/, "$1:$2")) / 1000;

  function postsOnPage() {
    const found = [];
    // The new design: one <shreddit-post> a post (ads are another element).
    for (const el of document.querySelectorAll("shreddit-post")) {
      const id = (el.getAttribute("id") || "").replace(/^t3_/, "");
      const permalink = el.getAttribute("permalink");
      const at = seconds(el.getAttribute("created-timestamp"));
      if (!id || !permalink || !at) continue;
      found.push({ id, title: (el.getAttribute("post-title") || "").slice(0, 400), url: absolute(permalink),
                   author: (el.getAttribute("author") || "").slice(0, 40) || null, posted_at: at,
                   link: absolute(el.getAttribute("content-href")) });
    }
    // old.reddit: one .thing a post; promoted ones are ads.
    for (const el of document.querySelectorAll(".thing.link[data-fullname^='t3_']:not(.promoted)")) {
      const at = Number(el.dataset.timestamp) / 1000;
      if (!el.dataset.permalink || !at) continue;
      found.push({ id: el.dataset.fullname.replace(/^t3_/, ""),
                   title: (el.querySelector("a.title")?.textContent || "").trim().slice(0, 400),
                   url: absolute(el.dataset.permalink), author: (el.dataset.author || "").slice(0, 40) || null,
                   posted_at: at, link: absolute(el.dataset.url) });
    }
    return found.filter((p) => /^[a-z0-9]{1,16}$/.test(p.id));
  }

  // ---- which feed, then send what is new on the page, as it grows ---------------------------
  const sub = (location.pathname.match(/^\/r\/([A-Za-z0-9_]+)/) || [])[1];
  if (!sub) return;
  const sent = new Set();
  let slug = null;
  let sending = false;

  async function send() {
    if (!slug || sending) return;
    const fresh = postsOnPage().filter((p) => !sent.has(p.id)).slice(0, 250);
    if (!fresh.length) return;
    sending = true;
    try {
      const said = await call("POST", `/api/v1/feeds/${encodeURIComponent(slug)}/posts`,
                              { posts: fresh, via: "a browser (userscript)" });
      fresh.forEach((p) => sent.add(p.id));
      say(said.added ? `${said.added} new of ${said.seen} posts sent to ${slug}` : `nothing new (${said.seen} seen)`);
    } catch (err) {
      say(err.message, true);
    } finally {
      sending = false;
    }
  }

  (async () => {
    if (!key()) return say("set the API key first (Violentmonkey menu: Set subfeed's API key)", true);
    try {
      const { feeds } = await call("GET", "/api/v1/feeds");
      const feed = feeds.find((f) => f.source === "reddit" && f.target.toLowerCase() === sub.toLowerCase());
      if (!feed) return; // subfeed doesn't follow this subreddit: stay quiet.
      slug = feed.slug;
    } catch (err) {
      return say(err.message, true);
    }
    await send();
    // Scrolling loads more posts: send those too, a moment after they stop coming.
    let timer;
    new MutationObserver(() => { clearTimeout(timer); timer = setTimeout(send, 2000); })
      .observe(document.body, { childList: true, subtree: true });
  })();
})();
