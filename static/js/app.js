// Small progressive enhancements; every page also works without JavaScript.
(function () {
  // Auto-submit selects (community / match pickers). The team search does NOT reload while
  // typing (that closed the phone keyboard); it suggests clubs instead, see the club search below.
  document.querySelectorAll("form[data-autosubmit]").forEach(function (form) {
    form.querySelectorAll("select").forEach(function (s) {
      s.addEventListener("change", function () { form.submit(); });
    });
  });

  // +/- steppers for score inputs
  document.querySelectorAll(".stepper").forEach(function (st) {
    var input = st.querySelector("input");
    st.querySelectorAll("button[data-step]").forEach(function (b) {
      b.addEventListener("click", function () {
        var v = parseInt(input.value || "0", 10) + parseInt(b.dataset.step, 10);
        input.value = Math.max(0, Math.min(20, isNaN(v) ? 0 : v));
      });
    });
  });

  // Sticky toolbar: league headers stick right below it; add a shadow once scrolled.
  var toolbar = document.querySelector("[data-toolbar]");
  if (toolbar) {
    var setH = function () { document.documentElement.style.setProperty("--toolbar-h", toolbar.offsetHeight + "px"); };
    setH(); window.addEventListener("resize", setH);
    window.addEventListener("scroll", function () {
      toolbar.classList.toggle("scrolled", toolbar.getBoundingClientRect().top <= 0 && window.scrollY > 40);
    }, { passive: true });
  }

  // Reactions (like / dislike) are sent in the background, so the page is not
  // reloaded and an unsaved tip in the form above is not lost.
  // delegated: also works for content loaded later (e.g. the Home panels in version A)
  document.addEventListener("submit", function (e) {
    var form = e.target.closest("form.reactions");
    if (!form) return;
      if (!window.fetch || !e.submitter) return;  // old browsers: normal form submit
      e.preventDefault();
      var data = new FormData(form);
      data.append("value", e.submitter.value);
      var buttons = form.querySelectorAll(".react-btn");
      buttons.forEach(function (b) { b.disabled = true; });
      fetch(form.action, { method: "POST", body: data, headers: { "X-Requested-With": "fetch" }, credentials: "same-origin" })
        .then(function (r) { if (!r.ok) throw new Error(r.status); return r.json(); })
        .then(function (res) {
          var like = form.querySelector(".like"), dislike = form.querySelector(".dislike");
          like.querySelector("[data-count]").textContent = res.likes;
          dislike.querySelector("[data-count]").textContent = res.dislikes;
          like.setAttribute("aria-pressed", res.mine === 1 ? "true" : "false");
          dislike.setAttribute("aria-pressed", res.mine === -1 ? "true" : "false");
          if (res.likers) {
            like.title = res.likers.length ? "Liked by " + res.likers.join(", ") : "Agree";
            dislike.title = res.dislikers.length ? "Disliked by " + res.dislikers.join(", ") : "Disagree";
            var wrap = form.closest(".bet-wrap");
            if (wrap) window.scRenderWho(wrap.querySelector(".thread"), res.likers, res.dislikers);
          }
          window.scChanged && window.scChanged(form);
        })
        .catch(function () { form.submit(); })
        .finally(function () { buttons.forEach(function (b) { b.disabled = false; }); });
  });

  // Unsaved tip survives page reloads (e.g. switching the community) until it is saved.
  document.querySelectorAll("form[data-draft]").forEach(function (form) {
    var key = "draft-" + form.dataset.draft;
    var fields = form.querySelectorAll("input[name=home_score], input[name=away_score], input[name=comment]");
    var store;
    try { store = window.sessionStorage; store.getItem("x"); } catch (err) { return; }
    try {
      var saved = JSON.parse(store.getItem(key) || "null");
      if (saved) fields.forEach(function (f) { if (saved[f.name] !== undefined && saved[f.name] !== "") f.value = saved[f.name]; });
    } catch (err) { /* ignore broken draft */ }
    var remember = function () {
      var d = {};
      fields.forEach(function (f) { d[f.name] = f.value; });
      try { store.setItem(key, JSON.stringify(d)); } catch (err) { /* storage full or blocked */ }
    };
    form.addEventListener("input", remember);
    form.addEventListener("click", function (e) { if (e.target.closest("[data-step]")) remember(); });
    form.addEventListener("submit", function () { try { store.removeItem(key); } catch (err) {} });
  });

  // Confirmation for destructive forms
  document.querySelectorAll("form[data-confirm]").forEach(function (f) {
    f.addEventListener("submit", function (e) { if (!window.confirm(f.dataset.confirm)) e.preventDefault(); });
  });
})();

// Comments under tips: open/close the thread and post comments without reloading the page.
(function () {
  function esc(s) { var d = document.createElement("div"); d.textContent = s; return d.innerHTML; }

  window.scRenderWho = function (thread, likers, dislikers) {
    if (!thread) return;
    var box = thread.querySelector(".who-reacted");
    if (!likers.length && !dislikers.length) { if (box) box.remove(); return; }
    if (!box) { box = document.createElement("div"); box.className = "who-reacted small"; thread.prepend(box); }
    var up = document.querySelector(".react-btn.like svg"), down = document.querySelector(".react-btn.dislike svg");
    box.innerHTML =
      (likers.length ? '<span class="who like">' + (up ? up.outerHTML : "") + esc(likers.join(", ")) + "</span>" : "") +
      (dislikers.length ? '<span class="who dislike">' + (down ? down.outerHTML : "") + esc(dislikers.join(", ")) + "</span>" : "");
  };

  // delegated: also works for content loaded later (e.g. the Home panels in version A)
  document.addEventListener("click", function (e) {
    var btn = e.target.closest("[data-thread-toggle]");
    if (!btn) return;
      var panel = document.getElementById(btn.dataset.threadToggle);
      if (!panel) return;
      e.preventDefault();
      var open = panel.hidden;
      panel.hidden = !open;
      btn.setAttribute("aria-expanded", open ? "true" : "false");
      if (open) { var i = panel.querySelector("input[name=text]"); if (i) i.focus({ preventScroll: true }); }
  });

  // delegated: also works for content loaded later (e.g. the Home panels in version A)
  document.addEventListener("submit", function (e) {
    var form = e.target.closest("form[data-comment-form]");
    if (!form) return;
      if (!window.fetch) return;
      var input = form.querySelector("input[name=text]");
      if (!input.value.trim()) { e.preventDefault(); return; }
      e.preventDefault();
      var btn = form.querySelector("button"); btn.disabled = true;
      fetch(form.action, { method: "POST", body: new FormData(form), headers: { "X-Requested-With": "fetch" }, credentials: "same-origin" })
        .then(function (r) { if (!r.ok) throw new Error(r.status); return r.json(); })
        .then(function (c) {
          var list = form.previousElementSibling;
          var empty = list.querySelector("[data-empty]"); if (empty) empty.remove();
          var li = document.createElement("li"); li.className = "c pop";
          li.innerHTML = '<span class="avatar xs">' + esc(c.initial) + '</span><div><strong>' + esc(c.nickname) +
            '</strong> <span class="muted small">' + esc(c.when) + "</span><div>" + esc(c.text) + "</div></div>";
          list.appendChild(li);
          input.value = "";
          var wrap = form.closest(".bet-wrap");
          var count = wrap && wrap.querySelector("[data-comment-count]");
          if (count) count.textContent = c.count;
          window.scChanged && window.scChanged(form);
        })
        .catch(function () { form.submit(); })
        .finally(function () { btn.disabled = false; });
  });
})();

// Visits: expand who is going, answer I'm going / Can't make it without reloading.
(function () {
  function esc(s) { var d = document.createElement("div"); d.textContent = s; return d.innerHTML; }
  function people(names, empty) {
    if (!names.length) return '<span class="small muted">' + empty + "</span>";
    return names.map(function (n) {
      return '<span class="person"><span class="avatar xs">' + esc(n.charAt(0).toUpperCase()) + "</span>" + esc(n) + "</span>";
    }).join("");
  }
  function fill(visit, res) {
    var count = visit.querySelector("[data-going-count]");
    if (count) count.textContent = res.going.length ? res.going.length + " going" : "Nobody going yet";
    var panel = visit.querySelector(".who-panel");
    if (!panel) return;
    panel.querySelector('[data-people="going"]').innerHTML = people(res.going, "Nobody yet. Be the first!");
    panel.querySelector('[data-people="not"]').innerHTML = people(res.not, "–");
    var labels = panel.querySelectorAll(".label");
    labels[0].textContent = "Going to watch (" + res.going.length + ")";
    labels[1].textContent = "Can't make it (" + res.not.length + ")";
  }

  // delegated: also works for content loaded later (e.g. the Home panels in version A)
  document.addEventListener("click", function (e) {
    var a = e.target.closest("[data-visit-toggle]");
    if (!a) return;
      var panel = document.getElementById(a.dataset.visitToggle);
      if (!panel) return;
      e.preventDefault();
      panel.hidden = !panel.hidden;
      a.setAttribute("aria-expanded", panel.hidden ? "false" : "true");
  });
  // delegated: also works for content loaded later (e.g. the Home panels in version A)
  document.addEventListener("submit", function (e) {
    var form = e.target.closest("form[data-attend]");
    if (!form) return;
      if (!window.fetch || !e.submitter) return;
      e.preventDefault();
      var data = new FormData(form); data.append("value", e.submitter.value);
      fetch(form.action, { method: "POST", body: data, headers: { "X-Requested-With": "fetch" }, credentials: "same-origin" })
        .then(function (r) { if (!r.ok) throw new Error(r.status); return r.json(); })
        .then(function (res) {
          form.querySelector(".yes").setAttribute("aria-pressed", res.mine === true ? "true" : "false");
          form.querySelector(".no").setAttribute("aria-pressed", res.mine === false ? "true" : "false");
          window.scChanged && window.scChanged(form);
          var watch = form.closest("[data-watch]");
          var sum = watch && watch.querySelector("[data-going-summary]");
          if (sum && res.summary) {  // Home panel: "N people you know are going"
            var tmp = document.createElement("div"); tmp.innerHTML = res.summary.trim();
            sum.replaceWith(tmp.firstElementChild);
            return;
          }
          if (watch && res.groups) {  // one answer, shown in every group (and friends)
            Object.keys(res.groups).forEach(function (id) {
              var row = watch.querySelector('[data-watch-group="' + id + '"]');
              if (row) fill(row, res.groups[id]);
            });
            return;
          }
          var visit = form.closest(".visit");
          if (visit) fill(visit, res);
        })
        .catch(function () { form.submit(); });
  });
})();

// Filter dropdown on Matches: close when clicking outside or pressing Escape.
(function () {
  var f = document.querySelector("[data-filter]");
  if (!f) return;
  document.addEventListener("click", function (e) { if (f.open && !f.contains(e.target)) f.open = false; });
  document.addEventListener("keydown", function (e) { if (e.key === "Escape") f.open = false; });
})();

// Favourite stars (teams and leagues): toggle without reloading, update every star of the same
// club/league, and rebuild the Favorites section and the league order on the Matches page.
(function () {
  function toast(text) {
    var box = document.querySelector(".toasts");
    if (!box) { box = document.createElement("div"); box.className = "toasts"; box.setAttribute("role", "status"); document.body.appendChild(box); }
    var t = document.createElement("div"); t.className = "toast info"; t.textContent = text;
    box.innerHTML = ""; box.appendChild(t);
  }

  function isFav(key) {
    return !!document.querySelector('.star-btn[data-fav-key="' + CSS.escape(key) + '"][aria-pressed="true"]');
  }

  // Favorites = copies of the league cards whose home or away team is starred.
  function refreshFavorites() {
    var section = document.querySelector("[data-fav-section]");
    var list = document.querySelector("[data-league-list]");
    if (!section || !list) return;
    var wanted = {};
    list.querySelectorAll(".match-card").forEach(function (card) {
      if (card.dataset.teams.split("|").some(isFav)) wanted[card.dataset.match] = card;
    });
    section.querySelectorAll(".match-card").forEach(function (card) {
      if (wanted[card.dataset.match]) delete wanted[card.dataset.match];  // already there
      else card.remove();
    });
    Object.keys(wanted).forEach(function (id) {
      var copy = wanted[id].cloneNode(true);
      copy.querySelectorAll("button").forEach(function (b) { b.disabled = false; });  // copied mid-request
      copy.classList.add("pop");
      section.appendChild(copy);
    });
    var desc = section.dataset.order === "desc";
    Array.prototype.slice.call(section.querySelectorAll(".match-card"))
      .sort(function (a, b) { return desc ? b.dataset.kickoff - a.dataset.kickoff : a.dataset.kickoff - b.dataset.kickoff; })
      .forEach(function (card) { section.appendChild(card); });
    section.hidden = !section.querySelector(".match-card");
  }

  // Favourite leagues first (alphabetically), then the others in their usual order.
  function reorderLeagues() {
    var list = document.querySelector("[data-league-list]");
    if (!list) return;
    Array.prototype.slice.call(list.querySelectorAll("[data-league-section]"))
      .sort(function (a, b) {
        var fa = isFav(a.dataset.leagueKey) ? 0 : 1, fb = isFav(b.dataset.leagueKey) ? 0 : 1;
        if (fa !== fb) return fa - fb;
        if (fa === 0) return a.dataset.leagueName.localeCompare(b.dataset.leagueName);
        return (a.dataset.leagueOrder - b.dataset.leagueOrder) || a.dataset.leagueName.localeCompare(b.dataset.leagueName);
      })
      .forEach(function (sec) { list.appendChild(sec); });
  }

  // Event delegation: also works for the cards copied into Favorites.
  document.addEventListener("submit", function (e) {
    var form = e.target.closest("form[data-fav]");
    if (!form || !window.fetch) return;
    e.preventDefault();
    var btn = form.querySelector(".star-btn");
    var key = btn.dataset.favKey;
    btn.disabled = true;
    fetch(form.action, { method: "POST", body: new FormData(form), headers: { "X-Requested-With": "fetch" }, credentials: "same-origin" })
      .then(function (r) { if (!r.ok) throw new Error(r.status); return r.json(); })
      .then(function (res) {
        btn.disabled = false;
        document.querySelectorAll('.star-btn[data-fav-key="' + CSS.escape(key) + '"]').forEach(function (b) {
          b.setAttribute("aria-pressed", res.favorite ? "true" : "false");
          b.title = b.title.replace(/^(Add|Remove) /, res.favorite ? "Remove " : "Add ").replace(/ (to|from) favourites$/, res.favorite ? " from favourites" : " to favourites");
          b.classList.remove("pop"); void b.offsetWidth; b.classList.add("pop");
        });
        if (key.indexOf("team-") === 0) refreshFavorites(); else reorderLeagues();
        toast(res.message);
      })
      .catch(function () { form.submit(); })
      .finally(function () { btn.disabled = false; });
  });
})();

// Club search on Matches: suggestions appear under the box while typing (no page reload, so the
// phone keyboard stays open). Tapping a club opens its page; Enter / Search still filters the list.
(function () {
  var box = document.querySelector("[data-club-search]");
  if (!box || !window.fetch) return;
  var input = box.querySelector("input");
  var list = document.getElementById("club-results");
  var clear = box.querySelector("[data-search-clear]");
  var applied = input.value;  // text already used to filter the list (from the URL)
  var items = [], active = -1, timer, lastQ = null, seq = 0;
  function toggleClear() { clear.hidden = !input.value; }

  function esc(s) { var d = document.createElement("div"); d.textContent = s; return d.innerHTML; }
  function crest(t) {
    return t.crest ? '<img class="crest" src="' + esc(t.crest) + '" alt="">' : '<span class="crest tla">' + esc(t.tla) + "</span>";
  }
  function close() { list.hidden = true; input.setAttribute("aria-expanded", "false"); active = -1; }
  function render(html) { list.innerHTML = html; list.hidden = false; input.setAttribute("aria-expanded", "true"); }
  function highlight(i) {
    list.querySelectorAll("li[data-i]").forEach(function (li, j) { li.setAttribute("aria-selected", j === i ? "true" : "false"); });
    active = i;
  }
  // Keep the list visible until the page changes: hiding it first let the tap "fall through"
  // to the league chip underneath.
  function open(t) { input.blur(); window.location.href = t.url; }

  function search() {
    var q = input.value.trim();
    if (q === lastQ) return;
    lastQ = q;
    if (q.length < 2) { close(); return; }
    var my = ++seq;
    fetch(box.dataset.url + "?q=" + encodeURIComponent(q), { credentials: "same-origin" })
      .then(function (r) { return r.json(); })
      .then(function (data) {
        if (my !== seq) return;  // an older answer arrived late
        items = data.results;
        if (!items.length) { render('<li class="note">No club found for “' + esc(q) + '”</li>'); return; }
        render(items.map(function (t, i) {
          var meta = t.upcoming ? t.upcoming + (t.upcoming === 1 ? " match" : " matches") : "";
          return '<li role="option" data-i="' + i + '" aria-selected="false">' + crest(t) + "<span>" + esc(t.name) +
            '</span><span class="meta">' + meta + "</span></li>";
        }).join(""));
        active = -1;
      })
      .catch(close);
  }

  input.addEventListener("input", function () { toggleClear(); clearTimeout(timer); timer = setTimeout(search, 180); });
  // X: empty the box; if the list was filtered by this text, show the full list again.
  clear.addEventListener("click", function () {
    input.value = ""; toggleClear(); close(); lastQ = "";
    if (applied) {
      var url = new URL(window.location.href);
      url.searchParams.delete("q");
      window.location.href = url.toString();
    } else {
      input.focus();
    }
  });
  input.addEventListener("focus", function () { lastQ = null; search(); });
  input.addEventListener("keydown", function (e) {
    if (list.hidden || !items.length) return;
    if (e.key === "ArrowDown") { e.preventDefault(); highlight((active + 1) % items.length); }
    else if (e.key === "ArrowUp") { e.preventDefault(); highlight((active - 1 + items.length) % items.length); }
    else if (e.key === "Enter" && active >= 0) { e.preventDefault(); open(items[active]); }
    else if (e.key === "Escape") { close(); }
  });
  list.addEventListener("pointerdown", function (e) { e.preventDefault(); });  // keep focus in the box
  list.addEventListener("click", function (e) {
    var li = e.target.closest("li[data-i]");
    if (li) { e.preventDefault(); e.stopPropagation(); open(items[+li.dataset.i]); }
  });
  document.addEventListener("pointerdown", function (e) { if (!box.contains(e.target) && !list.contains(e.target)) close(); });
})();

// Invitations: warn while typing when an email has no SportConnect account (usually a typo).
(function () {
  document.querySelectorAll("[data-email-check]").forEach(function (box) {
    var input = box.querySelector("input[name=invite_emails], input[name=email]");
    var warn = box.querySelector("[data-email-warning]");
    if (!input || !warn || !window.fetch) return;
    var list = warn.querySelector("[data-unknown-list]");
    var timer, seq = 0;
    function check() {
      var v = input.value.trim();
      var complete = v.split(/[\s,;]+/).filter(function (e) { return /^[^@\s]+@[^@\s]+\.[a-z]{2,}$/i.test(e); });
      if (!complete.length) { warn.hidden = true; return; }
      var my = ++seq;
      fetch(box.dataset.url + "?emails=" + encodeURIComponent(complete.join(",")), { credentials: "same-origin" })
        .then(function (r) { return r.json(); })
        .then(function (res) {
          if (my !== seq) return;
          warn.hidden = !res.unknown.length;
          list.textContent = res.unknown.join(", ");
        })
        .catch(function () {});
    }
    input.addEventListener("input", function () { clearTimeout(timer); timer = setTimeout(check, 500); });
    input.addEventListener("blur", check);
  });
})();

// Version A – Home: tapping a match unrolls its tips, groups and visits right below it (FR1).
(function () {
  document.addEventListener("click", function (e) {
    var link = e.target.closest("[data-home-panel]");
    if (!link || !window.fetch) return;
    e.preventDefault();
    var card = link.closest(".match-card");
    var open = card.nextElementSibling && card.nextElementSibling.classList.contains("home-panel-wrap") ? card.nextElementSibling : null;
    if (open) { open.remove(); card.classList.remove("open"); link.setAttribute("aria-expanded", "false"); return; }
    var wrap = document.createElement("div");
    wrap.className = "home-panel-wrap";
    wrap.innerHTML = '<div class="home-panel hp-loading">Loading…</div>';
    card.after(wrap); card.classList.add("open"); link.setAttribute("aria-expanded", "true");
    fetch(link.dataset.homePanel, { credentials: "same-origin" })
      .then(function (r) { if (!r.ok) throw new Error(r.status); return r.text(); })
      .then(function (html) { wrap.innerHTML = html; refresh(card); })
      .catch(function () { window.location.href = link.href; });
  });

  // FR2: the small counters on a Home card follow what happens in its panel right away.
  function refresh(card) {
    var box = card && card.querySelector("[data-counts]");
    if (!box) return;
    fetch(box.dataset.counts, { credentials: "same-origin" })
      .then(function (r) { if (!r.ok) throw new Error(r.status); return r.json(); })
      .then(function (n) {
        ["tips", "reactions", "comments", "going"].forEach(function (k) {
          var el = box.querySelector('[data-n="' + k + '"]');
          if (el) el.textContent = n[k];
        });
        box.setAttribute("aria-label", n.tips + " tips, " + n.reactions + " likes and dislikes, " + n.comments + " comments, " + n.going + " going");
        var fr = card.querySelector(".friend-activity");
        if (fr) {
          fr.hidden = !n.friends.length;
          fr.querySelector("[data-friends]").textContent = n.friends.join(", ");
          card.classList.toggle("friends-active", n.friends.length > 0);
        }
      })
      .catch(function () {});
  }
  window.scChanged = function (el) {
    var wrap = el.closest(".home-panel-wrap");
    if (wrap) refresh(wrap.previousElementSibling);
  };

  // "Show N more tips" in a Home panel
  document.addEventListener("click", function (e) {
    var b = e.target.closest("[data-show-extra]");
    if (!b) return;
    b.parentNode.querySelectorAll("[data-extra]").forEach(function (el) { el.hidden = false; });
    b.remove();
  });

  // FR6: share a match – the phone's share sheet, or copy the link on a computer.
  document.addEventListener("click", function (e) {
    var b = e.target.closest("[data-share]");
    if (!b) return;
    var url = new URL(b.dataset.url, window.location.origin).toString();
    if (navigator.share) {
      navigator.share({ title: b.dataset.title, text: b.dataset.title + " – tip it on SportConnect", url: url }).catch(function () {});
    } else if (navigator.clipboard) {
      navigator.clipboard.writeText(url).then(function () {
        var box = document.querySelector(".toasts") || document.body.appendChild(Object.assign(document.createElement("div"), { className: "toasts" }));
        box.innerHTML = '<div class="toast info">Link copied – paste it to your friends</div>';
      });
    } else { window.prompt("Copy this link", url); }
  });
})();
