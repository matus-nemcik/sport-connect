// Small progressive enhancements; every page also works without JavaScript.
(function () {
  // Auto-submit selects (community / match pickers) and debounce the team search.
  document.querySelectorAll("form[data-autosubmit]").forEach(function (form) {
    form.querySelectorAll("select").forEach(function (s) {
      s.addEventListener("change", function () { form.submit(); });
    });
    var search = form.querySelector("input[type=search]");
    if (search) {
      var t;
      search.addEventListener("input", function () {
        clearTimeout(t);
        t = setTimeout(function () { form.submit(); }, 450);
      });
      // keep the caret at the end after the page reloads with results
      if (search.value) { search.focus(); var v = search.value; search.value = ""; search.value = v; }
    }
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
  document.querySelectorAll("form.reactions").forEach(function (form) {
    form.addEventListener("submit", function (e) {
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
        })
        .catch(function () { form.submit(); })
        .finally(function () { buttons.forEach(function (b) { b.disabled = false; }); });
    });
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

// Favourite teams picker: type at least 3 characters, pick from the list, remove with ×.
(function () {
  var picker = document.querySelector("[data-team-picker]");
  if (!picker) return;
  var input = picker.querySelector("input[type=search]");
  var list = picker.querySelector(".combo-list");
  var picked = picker.querySelector("[data-picked]");
  var active = -1, items = [], timer, lastQ = "";

  function esc(s) { var d = document.createElement("div"); d.textContent = s; return d.innerHTML; }
  function crest(t) {
    return t.crest ? '<img class="crest" src="' + esc(t.crest) + '" alt="">' : '<span class="crest tla">' + esc(t.tla) + "</span>";
  }
  function pickedIds() {
    return Array.prototype.map.call(picked.querySelectorAll("[data-id]"), function (el) { return el.dataset.id; });
  }
  function close() { list.hidden = true; input.setAttribute("aria-expanded", "false"); active = -1; }
  function show(html) { list.innerHTML = html; list.hidden = false; input.setAttribute("aria-expanded", "true"); }
  function highlight(i) {
    var lis = list.querySelectorAll("li[data-i]");
    lis.forEach(function (li, j) { li.setAttribute("aria-selected", j === i ? "true" : "false"); });
    active = i;
    if (lis[i]) lis[i].scrollIntoView({ block: "nearest" });
  }
  function add(t) {
    if (pickedIds().indexOf(String(t.id)) === -1) {
      var span = document.createElement("span");
      span.className = "picked-team"; span.dataset.id = t.id;
      span.innerHTML = crest(t) + esc(t.name) + '<input type="hidden" name="favorite_teams" value="' + t.id + '">' +
        '<button type="button" class="picked-remove" aria-label="Remove ' + esc(t.name) + '">×</button>';
      picked.appendChild(span);
    }
    input.value = ""; lastQ = ""; close(); input.focus();
  }
  function search() {
    var q = input.value.trim();
    if (q === lastQ) return;
    lastQ = q;
    if (q.length < 3) { if (q.length) show('<li class="note">Type at least 3 characters</li>'); else close(); return; }
    fetch(picker.dataset.url + "?q=" + encodeURIComponent(q), { credentials: "same-origin" })
      .then(function (r) { return r.json(); })
      .then(function (data) {
        if (input.value.trim() !== q) return;
        var ids = pickedIds();
        items = data.results.filter(function (t) { return ids.indexOf(String(t.id)) === -1; });
        if (!items.length) { show('<li class="note">No team found for “' + esc(q) + '”</li>'); return; }
        show(items.map(function (t, i) {
          return '<li role="option" data-i="' + i + '" aria-selected="false">' + crest(t) + esc(t.name) + "</li>";
        }).join(""));
        highlight(0);
      })
      .catch(function () { show('<li class="note">Search failed, try again.</li>'); });
  }

  input.addEventListener("input", function () { clearTimeout(timer); timer = setTimeout(search, 200); });
  input.addEventListener("keydown", function (e) {
    if (list.hidden) return;
    var n = items.length;
    if (e.key === "ArrowDown" && n) { e.preventDefault(); highlight((active + 1) % n); }
    else if (e.key === "ArrowUp" && n) { e.preventDefault(); highlight((active - 1 + n) % n); }
    else if (e.key === "Enter") { e.preventDefault(); if (items[active]) add(items[active]); }
    else if (e.key === "Escape") { close(); }
  });
  // Enter in the search box must never submit the whole profile form.
  input.form.addEventListener("submit", function (e) { if (document.activeElement === input && input.value) e.preventDefault(); });
  list.addEventListener("mousedown", function (e) {
    var li = e.target.closest("li[data-i]");
    if (li) { e.preventDefault(); add(items[+li.dataset.i]); }
  });
  input.addEventListener("blur", function () { setTimeout(close, 100); });
  picked.addEventListener("click", function (e) {
    var b = e.target.closest(".picked-remove");
    if (b) b.closest(".picked-team").remove();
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

  document.querySelectorAll("[data-thread-toggle]").forEach(function (btn) {
    btn.addEventListener("click", function (e) {
      var panel = document.getElementById(btn.dataset.threadToggle);
      if (!panel) return;
      e.preventDefault();
      var open = panel.hidden;
      panel.hidden = !open;
      btn.setAttribute("aria-expanded", open ? "true" : "false");
      if (open) { var i = panel.querySelector("input[name=text]"); if (i) i.focus({ preventScroll: true }); }
    });
  });

  document.querySelectorAll("form[data-comment-form]").forEach(function (form) {
    form.addEventListener("submit", function (e) {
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
        })
        .catch(function () { form.submit(); })
        .finally(function () { btn.disabled = false; });
    });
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
  document.querySelectorAll("[data-visit-toggle]").forEach(function (a) {
    a.addEventListener("click", function (e) {
      var panel = document.getElementById(a.dataset.visitToggle);
      if (!panel) return;
      e.preventDefault();
      panel.hidden = !panel.hidden;
      a.setAttribute("aria-expanded", panel.hidden ? "false" : "true");
    });
  });
  document.querySelectorAll("form[data-attend]").forEach(function (form) {
    form.addEventListener("submit", function (e) {
      if (!window.fetch || !e.submitter) return;
      e.preventDefault();
      var data = new FormData(form); data.append("value", e.submitter.value);
      fetch(form.action, { method: "POST", body: data, headers: { "X-Requested-With": "fetch" }, credentials: "same-origin" })
        .then(function (r) { if (!r.ok) throw new Error(r.status); return r.json(); })
        .then(function (res) {
          form.querySelector(".yes").setAttribute("aria-pressed", res.mine === true ? "true" : "false");
          form.querySelector(".no").setAttribute("aria-pressed", res.mine === false ? "true" : "false");
          var visit = form.closest(".visit");
          visit.querySelector("[data-going-count]").textContent = res.going.length ? res.going.length + " going" : "Nobody going yet";
          var panel = visit.querySelector(".who-panel");
          panel.querySelector('[data-people="going"]').innerHTML = people(res.going, "Nobody yet. Be the first!");
          panel.querySelector('[data-people="not"]').innerHTML = people(res.not, "–");
          var labels = panel.querySelectorAll(".label");
          labels[0].textContent = "Going to watch (" + res.going.length + ")";
          labels[1].textContent = "Can't make it (" + res.not.length + ")";
        })
        .catch(function () { form.submit(); });
    });
  });
})();

// Filter dropdown on Matches: close when clicking outside or pressing Escape.
(function () {
  var f = document.querySelector("[data-filter]");
  if (!f) return;
  document.addEventListener("click", function (e) { if (f.open && !f.contains(e.target)) f.open = false; });
  document.addEventListener("keydown", function (e) { if (e.key === "Escape") f.open = false; });
})();
