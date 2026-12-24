(function () {
  "use strict";
  function longDate(iso) {
    var options = {day: "numeric", month: "long", year: "numeric", timeZone: "UTC"};
    return iso ? new Date(iso).toLocaleDateString("en-GB", options) : "";
  }
  function shortDate(iso) { return iso ? iso.split("-").reverse().join("-") : ""; }
  function secondTitle(iso) { return iso ? "Meeting Minutes " + iso.slice(0, 4) : "Meeting Minutes"; }
  function footerTitle(title, iso) { return title + (iso ? " Minutes " + iso.slice(0, 4) : " Minutes"); }

  var root = document.getElementById("root");
  var P = null, wrap = null, sheet = null, second = null, footTitle = null, footDate = null, body = null;
  var grids = {attendees: [], apologies: []};
  var seed = 0, timer = null, lastSent = null, datePicker = null, observer = null, rebuilding = false;
  var DEBOUNCE = 700;

  function post(type, data) {
    var message = {isStreamlitMessage: true, type: type};
    for (var k in data) message[k] = data[k];
    window.parent.postMessage(message, "*");
  }
  function setHeight() {
    if (wrap) post("streamlit:setFrameHeight", {height: Math.ceil(wrap.parentNode.getBoundingClientRect().height) + 2});
  }
  function send(value) { post("streamlit:setComponentValue", {value: value, dataType: "json"}); }

  function make(tag, cls) {
    var node = document.createElement(tag);
    if (cls) node.className = cls;
    return node;
  }
  function editable(node, placeholder) {
    node.className += " wp-ed";
    node.contentEditable = "plaintext-only";
    if (node.contentEditable !== "plaintext-only") node.contentEditable = "true";
    node.spellcheck = true;
    node.setAttribute("data-ph", placeholder || "");
    return node;
  }
  function textOf(node) {
    return String(node.innerText != null ? node.innerText : node.textContent).replace(/\s+/g, " ").trim();
  }
  function clean(s) { return String(s == null ? "" : s).replace(/\s+/g, " ").trim(); }
  function bulletText(s) { return clean(String(s).replace(/^\s*[-•*]\s+/, "")); }
  function allEditable() { return Array.prototype.slice.call(sheet.querySelectorAll(".wp-ed")); }

  function caret(node) {
    var sel = window.getSelection();
    if (!sel.rangeCount) return 0;
    var r = sel.getRangeAt(0), pre = r.cloneRange();
    pre.selectNodeContents(node);
    pre.setEnd(r.endContainer, r.endOffset);
    return pre.toString().length;
  }
  function collapsed() {
    var sel = window.getSelection();
    return !sel.rangeCount || sel.getRangeAt(0).collapsed;
  }
  function focusAt(node, pos) {
    node.focus();
    var range = document.createRange(), sel = window.getSelection(), text = node.firstChild;
    if (!text) range.setStart(node, 0);
    else range.setStart(text, Math.max(0, Math.min(pos, text.length)));
    range.collapse(true);
    sel.removeAllRanges();
    sel.addRange(range);
  }
  function insertText(text) {
    if (!document.execCommand("insertText", false, text)) {
      var sel = window.getSelection();
      if (!sel.rangeCount) return;
      var r = sel.getRangeAt(0);
      r.deleteContents();
      var t = document.createTextNode(text);
      r.insertNode(t);
      r.setStartAfter(t);
      r.collapse(true);
      sel.removeAllRanges();
      sel.addRange(r);
    }
  }

  function cellField(td, field, placeholder, text) {
    var box = editable(make("div", "wp-cell"), placeholder);
    box.setAttribute("data-f", field);
    box.textContent = text || "";
    td.appendChild(box);
    return td;
  }
  function dateField(td, iso) {
    var box = make("div", "wp-cell wp-date"), shown = make("span");
    datePicker = make("input");
    datePicker.type = "date";
    datePicker.value = iso || "";
    datePicker.setAttribute("aria-label", "Date of Meeting");
    shown.textContent = longDate(datePicker.value);
    box.appendChild(shown);
    box.appendChild(datePicker);
    td.appendChild(box);
    return td;
  }
  var menu = null, menuBox = null, menuIndex = -1;
  function peopleOptions() {
    var seen = {}, out = [];
    function add(name, note) {
      var key = clean(name).toLowerCase();
      if (!key || seen[key]) return;
      seen[key] = true;
      out.push({name: clean(name), note: note || ""});
    }
    (P.people || []).forEach(function (p) { add(p.name, p.group); });
    return out;
  }
  function peopleField(td, field, placeholder, text) {
    cellField(td, field, placeholder, text);
    td.className += " wp-has-menu";
    var caret = make("button", "wp-caret");
    caret.type = "button";
    caret.tabIndex = -1;
    caret.setAttribute("data-act", "people");
    caret.setAttribute("aria-label", "Choose a name from the list");
    caret.textContent = "\u25BE";
    td.appendChild(caret);
    return td;
  }
  function closeMenu() {
    if (menu && menu.parentNode) menu.parentNode.removeChild(menu);
    menu = null; menuBox = null; menuIndex = -1;
  }
  function pickName(name) {
    var box = menuBox;
    closeMenu();
    if (!box) return;
    box.textContent = name;
    sameName(box);
    focusAt(box, name.length);
    flush();
  }
  function sameName(box) {
    Array.prototype.forEach.call(sheet.querySelectorAll('[data-f="recorded_by"]'), function (n) {
      if (n !== box) n.textContent = box.textContent;
    });
  }
  function recordedLine(name) {
    var line = make("div", "wp-recorded"), label = make("b");
    label.textContent = "Minutes recorded by:";
    line.appendChild(label);
    line.appendChild(peopleField(make("div", "wp-pick"), "recorded_by", "Name", name));
    var sign = make("b", "wp-sign");
    sign.textContent = "Signature:";
    line.appendChild(sign);
    return line;
  }
  function highlight(i) {
    if (!menu) return;
    var items = menu.querySelectorAll(".wp-opt");
    if (!items.length) return;
    menuIndex = (i + items.length) % items.length;
    Array.prototype.forEach.call(items, function (n, k) { n.classList.toggle("on", k === menuIndex); });
    items[menuIndex].scrollIntoView({block: "nearest"});
  }
  function openMenu(box, showAll) {
    var words = showAll ? [] : clean(box.textContent).toLowerCase().split(" ").filter(Boolean);
    var options = peopleOptions().filter(function (o) {
      var hay = o.name.toLowerCase();
      return words.every(function (w) { return hay.indexOf(w) >= 0; });
    });
    closeMenu();
    menu = make("div", "wp-menu");
    menuBox = box;
    menu.setAttribute("role", "listbox");
    if (!options.length) {
      var none = make("div", "wp-none");
      none.textContent = "No match: the name you type is used as it is.";
      menu.appendChild(none);
    }
    options.forEach(function (o) {
      var row = make("div", "wp-opt"), name = make("span"), note = make("small");
      name.textContent = o.name;
      note.textContent = o.note;
      row.appendChild(name);
      row.appendChild(note);
      row.setAttribute("role", "option");
      row.addEventListener("mousedown", function (e) { e.preventDefault(); pickName(o.name); });
      menu.appendChild(row);
    });
    sheet.appendChild(menu);
    var s = sheet.getBoundingClientRect(), b = box.parentNode.getBoundingClientRect();
    menu.style.left = Math.round(b.left - s.left) + "px";
    var below = b.bottom - s.top + 2;
    var room = root.getBoundingClientRect().bottom - b.bottom - 8;
    menu.style.top = Math.round(menu.offsetHeight > room ? b.top - s.top - menu.offsetHeight - 2 : below) + "px";
    menu.style.minWidth = Math.max(220, Math.round(b.width)) + "px";
    menuIndex = -1;
  }

  function labelCell(text, colspan) {
    var td = make("td", "lab");
    if (colspan) td.colSpan = colspan;
    var box = make("div", "wp-cell");
    box.textContent = text;
    td.appendChild(box);
    return td;
  }
  function columns(widths) {
    var group = make("colgroup");
    widths.forEach(function (w) { var c = make("col"); c.style.width = w + "%"; group.appendChild(c); });
    return group;
  }

  function headerTable(h) {
    var table = make("table", "wp-tbl");
    table.appendChild(columns([25, 25, 25, 25]));
    var rows = [make("tr"), make("tr"), make("tr")];
    rows[0].appendChild(labelCell("Chair"));
    rows[0].appendChild(cellField(make("td"), "chair", "Chair", h.chair));
    var role = cellField(make("td"), "chair_role", "Role", h.chair_role);
    role.colSpan = 2;
    rows[0].appendChild(role);
    rows[1].appendChild(labelCell("Minutes recorded by"));
    rows[1].appendChild(peopleField(make("td"), "recorded_by", "Name", h.recorded_by));
    rows[1].appendChild(labelCell("Time"));
    rows[1].appendChild(cellField(make("td"), "time", "10:00 AM – 11:00 AM", h.time));
    rows[2].appendChild(labelCell("Date of Meeting"));
    rows[2].appendChild(dateField(make("td"), h.date_iso));
    rows[2].appendChild(labelCell("Location"));
    rows[2].appendChild(cellField(make("td"), "location", "Room", h.location));
    rows.forEach(function (r) { table.appendChild(r); });
    return table;
  }

  function gridRows(name) {
    var min = name === "attendees" ? P.min_attendees : P.min_apologies, per = P.columns;
    var names = grids[name];
    var count = Math.max(min, Math.ceil((names.length + 1) / per));
    var out = [];
    for (var r = 0; r < count; r++) {
      var tr = make("tr");
      for (var c = 0; c < per; c++) {
        var i = r * per + c, td = make("td");
        var box = editable(make("div", "wp-cell"), i === names.length ? "Add a name" : "");
        box.setAttribute("data-grid", name);
        box.textContent = names[i] || "";
        td.appendChild(box);
        tr.appendChild(td);
      }
      out.push(tr);
    }
    return out;
  }
  function renderGrids(focusGrid, focusIndex) {
    var table = sheet.querySelector(".wp-names"), fresh = [];
    ["attendees", "apologies"].forEach(function (name) {
      var head = make("tr");
      head.appendChild(labelCell(name === "attendees" ? "Attendees" : "Apologies", P.columns));
      fresh.push(head);
      gridRows(name).forEach(function (tr) { fresh.push(tr); });
    });
    rebuilding = true;
    try {
      while (table.lastChild && table.lastChild.tagName !== "COLGROUP") table.removeChild(table.lastChild);
    } finally {
      rebuilding = false;
    }
    fresh.forEach(function (tr) { table.appendChild(tr); });
    if (focusGrid) {
      var box = table.querySelectorAll('[data-grid="' + focusGrid + '"]')[focusIndex];
      if (box) focusAt(box, 0);
    }
  }
  function gridValues(name) {
    return Array.prototype.map.call(sheet.querySelectorAll('[data-grid="' + name + '"]'), textOf).filter(Boolean);
  }
  function repack() {
    grids.attendees = gridValues("attendees");
    grids.apologies = gridValues("apologies");
    renderGrids();
  }

  function makeBullet(text) {
    var line = make("div", "wp-b"), dot = make("span", "wp-dot");
    dot.textContent = "●";
    var t = editable(make("span", "wp-bt"), "Click to add a bullet");
    t.textContent = text || "";
    line.appendChild(dot);
    line.appendChild(t);
    return line;
  }
  function makeGroup(name) {
    var tr = make("tr", "wp-group"), td = make("td"), box = editable(make("div", "wp-cell"), "Main topic");
    td.colSpan = 2;
    box.textContent = name;
    td.appendChild(box);
    tr.appendChild(td);
    return tr;
  }
  function makeRow(d) {
    var tr = make("tr", d.group ? "wp-row wp-sub" : "wp-row"), main = make("td"), lead = make("td");
    tr.setAttribute("data-uid", String(d.uid));
    var head = make("div", "wp-h");
    var title = editable(make("span", "wp-ttl"), "Title of the topic");
    title.textContent = d.title || "";
    head.appendChild(document.createTextNode(" "));
    head.appendChild(title);
    main.appendChild(head);
    var list = make("div");
    (d.bullets && d.bullets.length ? d.bullets : [""]).forEach(function (b) { list.appendChild(makeBullet(b)); });
    main.appendChild(list);
    main.appendChild(make("div", "wp-after"));
    var ctl = make("div", "wp-ctl");
    [["add", "+", "Add a topic below this one"], ["del", "×", "Remove this topic"]].forEach(function (b) {
      var button = make("button", b[0] === "del" ? "wp-del" : "");
      button.type = "button";
      button.tabIndex = -1;
      button.setAttribute("data-act", b[0]);
      button.title = b[2];
      button.setAttribute("aria-label", b[2]);
      button.textContent = b[1];
      ctl.appendChild(button);
    });
    main.appendChild(ctl);
    var ld = editable(make("div", "wp-cell wp-leadtext"), "Lead");
    ld.textContent = d.lead || "";
    lead.appendChild(ld);
    tr.appendChild(main);
    tr.appendChild(lead);
    return tr;
  }
  function discussionTable(rows) {
    var table = make("table", "wp-tbl wp-disc");
    table.appendChild(columns([74.64, 25.36]));
    body = make("tbody");
    var head = make("tr");
    head.appendChild(labelCell("Meeting discussion"));
    head.appendChild(labelCell("Lead"));
    body.appendChild(head);
    var previous = "";
    rows.forEach(function (d) {
      if (d.group && d.group !== previous) body.appendChild(makeGroup(d.group));
      previous = d.group;
      body.appendChild(makeRow(d));
    });
    table.appendChild(body);
    return table;
  }
  function updateDerived() {
    second.textContent = secondTitle(datePicker.value);
    var title = sheet.querySelector('[data-f="title"]');
    footTitle.textContent = footerTitle((title && clean(title.textContent)) || P.title_default, datePicker.value);
    footDate.textContent = shortDate(datePicker.value);
  }

  function build(page) {
    P = page;
    grids.attendees = (page.attendees || []).slice();
    grids.apologies = (page.apologies || []).slice();
    root.textContent = "";
    var pad = make("div", "wp-pad");
    wrap = make("div", "wp-wrap wp-edit");
    sheet = make("div", "wp-sheet");
    var logo = make("div", "wp-logo");
    if (page.logo) logo.style.backgroundImage = "url(" + page.logo + ")";
    sheet.appendChild(logo);
    var title = make("div", "wp-title"), first = editable(make("div"), "Title of the meeting");
    first.setAttribute("data-f", "title");
    first.textContent = page.header.title || "";
    second = make("div");
    title.appendChild(first);
    title.appendChild(second);
    sheet.appendChild(title);
    sheet.appendChild(headerTable(page.header));
    sheet.appendChild(make("div", "wp-gap"));
    var names = make("table", "wp-tbl wp-names");
    names.appendChild(columns([100 / page.columns, 100 / page.columns, 100 / page.columns]));
    sheet.appendChild(names);
    renderGrids();
    sheet.appendChild(make("div", "wp-gap"));
    sheet.appendChild(discussionTable(page.rows || []));
    sheet.appendChild(recordedLine(page.header.recorded_by));
    var add = make("button", "wp-add");
    add.type = "button";
    add.setAttribute("data-act", "addtopic");
    add.textContent = "+ Add a topic";
    sheet.appendChild(add);
    var foot = make("div", "wp-foot");
    footTitle = make("div");
    footDate = make("div");
    foot.appendChild(footTitle);
    foot.appendChild(footDate);
    sheet.appendChild(foot);
    wrap.appendChild(sheet);
    pad.appendChild(wrap);
    root.appendChild(pad);
    updateDerived();
    lastSent = JSON.stringify(collect());
    if (observer) observer.disconnect();
    if (window.ResizeObserver) {
      observer = new ResizeObserver(setHeight);
      observer.observe(pad);
    }
    setHeight();
  }

  function collect() {
    var header = {};
    Array.prototype.forEach.call(sheet.querySelectorAll("[data-f]"), function (n) { header[n.getAttribute("data-f")] = textOf(n); });
    var rows = [], group = "";
    Array.prototype.forEach.call(body.querySelectorAll("tr"), function (tr) {
      if (tr.classList.contains("wp-group")) group = textOf(tr);
      if (!tr.classList.contains("wp-row")) return;
      var bullets = Array.prototype.map.call(tr.querySelectorAll(".wp-bt"), textOf).filter(Boolean);
      rows.push({uid: tr.getAttribute("data-uid"), group: tr.classList.contains("wp-sub") ? group : "",
                 title: textOf(tr.querySelector(".wp-ttl")), lead: textOf(tr.querySelector(".wp-leadtext")), bullets: bullets});
    });
    header.date_iso = datePicker.value;
    return {header: header, attendees: gridValues("attendees"), apologies: gridValues("apologies"), rows: rows};
  }
  function flush() {
    window.clearTimeout(timer);
    timer = null;
    var value = collect(), json = JSON.stringify(value);
    if (json !== lastSent) {
      lastSent = json;
      send(value);
    }
  }
  function schedule() {
    window.clearTimeout(timer);
    timer = window.setTimeout(flush, DEBOUNCE);
  }

  function neighbour(node, step) {
    var list = allEditable(), i = list.indexOf(node);
    return i < 0 ? null : list[i + step] || null;
  }
  function splitBullet(t) {
    var text = t.textContent, pos = caret(t);
    t.textContent = text.slice(0, pos);
    var line = makeBullet(text.slice(pos));
    t.parentNode.parentNode.insertBefore(line, t.parentNode.nextSibling);
    focusAt(line.querySelector(".wp-bt"), 0);
    flush();
  }
  function mergeBullet(prev, t) {
    var before = prev.textContent;
    prev.textContent = before + t.textContent;
    t.parentNode.parentNode.removeChild(t.parentNode);
    focusAt(prev, before.length);
    schedule();
  }
  function pastedLines(text) {
    var lines = String(text).replace(/\r/g, "").split("\n").map(bulletText).filter(Boolean);
    if (lines.length) {
      if (/^\s/.test(text)) lines[0] = " " + lines[0];
      if (/\s$/.test(text)) lines[lines.length - 1] += " ";
    }
    return lines;
  }
  function onPaste(e) {
    var t = e.target.closest && e.target.closest(".wp-ed");
    if (!t) return;
    e.preventDefault();
    var raw = (e.clipboardData || window.clipboardData).getData("text/plain") || "";
    var lines = pastedLines(raw);
    if (!lines.length) return;
    if (t.classList.contains("wp-bt") && lines.length > 1) {
      var text = t.textContent, pos = caret(t), tail = text.slice(pos), at = t.parentNode;
      t.textContent = text.slice(0, pos) + lines[0];
      for (var i = 1; i < lines.length; i++) {
        var line = makeBullet(i === lines.length - 1 ? lines[i] + tail : lines[i]);
        at.parentNode.insertBefore(line, at.nextSibling);
        at = line;
      }
      var last = at.querySelector(".wp-bt");
      focusAt(last, last.textContent.length - tail.length);
      flush();
    } else if (t.hasAttribute("data-grid") && lines.length > 1) {
      var name = t.getAttribute("data-grid"), index = Array.prototype.indexOf.call(sheet.querySelectorAll('[data-grid="' + name + '"]'), t);
      var all = Array.prototype.map.call(sheet.querySelectorAll('[data-grid="' + name + '"]'), textOf);
      all.splice.apply(all, [index, 1].concat(lines));
      grids[name] = all.filter(Boolean);
      renderGrids(name, index + lines.length - 1);
      flush();
    } else {
      insertText(lines.join(" "));
      schedule();
    }
  }
  function onKey(e) {
    var t = e.target;
    if (!t.classList || !t.classList.contains("wp-ed") || e.isComposing) return;
    if (menu && menuBox === t) {
      if (e.key === "ArrowDown" || e.key === "ArrowUp") {
        e.preventDefault();
        highlight(menuIndex + (e.key === "ArrowDown" ? 1 : -1));
        return;
      }
      if (e.key === "Escape") { e.preventDefault(); closeMenu(); return; }
      if (e.key === "Enter" && menuIndex >= 0) {
        e.preventDefault();
        pickName(menu.querySelectorAll(".wp-opt")[menuIndex].firstChild.textContent);
        return;
      }
    }
    var bullet = t.classList.contains("wp-bt");
    if (e.key === "Enter") {
      e.preventDefault();
      if (bullet) splitBullet(t);
      else {
        var next = neighbour(t, 1);
        if (next) focusAt(next, 0);
      }
    } else if (e.key === "Backspace" && bullet && collapsed() && caret(t) === 0) {
      var prev = t.parentNode.previousElementSibling;
      if (prev) {
        e.preventDefault();
        mergeBullet(prev.querySelector(".wp-bt"), t);
      }
    } else if ((e.key === "ArrowDown" || e.key === "ArrowUp") && collapsed() && !e.shiftKey) {
      var down = e.key === "ArrowDown";
      if (down ? caret(t) >= t.textContent.length : caret(t) === 0) {
        var other = neighbour(t, down ? 1 : -1);
        if (other) {
          e.preventDefault();
          focusAt(other, down ? 0 : other.textContent.length);
        }
      }
    }
  }
  function onInput(e) {
    var t = e.target;
    if (t === datePicker) {
      t.previousSibling.textContent = longDate(t.value);
      updateDerived();
      flush();
      return;
    }
    if (t.classList && t.classList.contains("wp-ed") && t.innerHTML === "<br>") t.innerHTML = "";
    if (t.getAttribute && t.getAttribute("data-f") === "recorded_by") { sameName(t); openMenu(t, false); }
    if (t.getAttribute && t.getAttribute("data-f") === "title" && footTitle) updateDerived();
    schedule();
  }
  function onFocusOut(e) {
    var t = e.target;
    if (rebuilding || !t.classList || !t.classList.contains("wp-ed")) return;
    if (t === menuBox) closeMenu();
    var into = e.relatedTarget && e.relatedTarget.closest ? e.relatedTarget.closest(".wp-names") : null;
    if (t.hasAttribute("data-grid") && !into) repack();
    flush();
  }
  function onFocusIn(e) {
    var t = e.target;
    if (t.getAttribute && t.getAttribute("data-f") === "recorded_by" && t !== menuBox && !rebuilding) openMenu(t, !clean(t.textContent));
  }
  function onCaretDown(e) {
    var button = e.target.closest && e.target.closest(".wp-caret");
    if (!button) return;
    e.preventDefault();
    var box = button.parentNode.querySelector("[data-f]");
    if (menu && menuBox === box) { closeMenu(); return; }
    box.focus();
    openMenu(box, true);
  }
  function addRow(before, group) {
    var tr = makeRow({uid: "n" + (++seed), group: group, title: "", lead: "", bullets: []});
    body.insertBefore(tr, before);
    focusAt(tr.querySelector(".wp-ttl"), 0);
    flush();
  }
  function onClick(e) {
    if (e.target === datePicker && datePicker.showPicker) datePicker.showPicker();
    var button = e.target.closest && e.target.closest("button");
    if (!button) return;
    var act = button.getAttribute("data-act"), tr = button.closest(".wp-row");
    if (act === "del" && tr) {
      var after = neighbour(tr.querySelector(".wp-ttl"), -1);
      body.removeChild(tr);
      Array.prototype.forEach.call(body.querySelectorAll(".wp-group"), function (head) {
        var next = head.nextElementSibling;
        if (!next || !next.classList.contains("wp-sub")) body.removeChild(head);
      });
      flush();
      if (after) focusAt(after, after.textContent.length);
    } else if (act === "add" && tr) {
      addRow(tr.nextSibling, tr.classList.contains("wp-sub"));
    } else if (act === "addtopic") {
      var anchor = body.querySelector('.wp-row[data-uid="' + String(P.anchor) + '"]');
      addRow(anchor);
    }
  }

  function render(args) {
    var page = args && args.page;
    if (!page) return;
    if (!sheet) {
      build(page);
      sheet.addEventListener("input", onInput);
      sheet.addEventListener("keydown", onKey);
      sheet.addEventListener("paste", onPaste);
      sheet.addEventListener("focusout", onFocusOut);
      sheet.addEventListener("focusin", onFocusIn);
      sheet.addEventListener("mousedown", onCaretDown);
      sheet.addEventListener("click", onClick);
    }
  }

  window.addEventListener("message", function (event) {
    if (event.data && event.data.type === "streamlit:render") render(event.data.args);
  });
  post("streamlit:componentReady", {apiVersion: 1});
})();
