/* ==========================================================================
   erp-lib.js - Global JS helpers (namespace: ERP.*)
   Loaded from templates/base.html after base.js.
   Backward-compat: window.showToast still works (shims to ERP.toast).
   ========================================================================== */
(function (window, document) {
  "use strict";
  var ERP = window.ERP || {};

  ERP.$  = function (sel, root) { return (root || document).querySelector(sel); };
  ERP.$$ = function (sel, root) {
    return Array.prototype.slice.call((root || document).querySelectorAll(sel));
  };

  ERP.fmt = function (n, decimals) {
    if (n === null || n === undefined || n === "") return "\u2013";
    var num = Number(n);
    if (isNaN(num)) return String(n);
    var d = decimals === undefined ? 0 : decimals;
    return num.toLocaleString("en-IN",
      { minimumFractionDigits: d, maximumFractionDigits: d });
  };

  ERP.esc = function (s) {
    if (s === null || s === undefined) return "";
    return String(s).replace(/&/g, "&amp;").replace(/</g, "&lt;")
      .replace(/>/g, "&gt;").replace(/"/g, "&quot;").replace(/'/g, "&#39;");
  };

  ERP.fmtDate = function (v, fmt) {
    if (!v) return "";
    var d = (v instanceof Date) ? v : new Date(String(v).replace(" ", "T"));
    if (isNaN(d.getTime())) return String(v);
    var dd = String(d.getDate()).padStart(2, "0");
    var mm = String(d.getMonth() + 1).padStart(2, "0");
    var yyyy = d.getFullYear();
    var hh = String(d.getHours()).padStart(2, "0");
    var mi = String(d.getMinutes()).padStart(2, "0");
    fmt = fmt || "dd-mm-yyyy";
    return fmt.replace("yyyy", yyyy).replace("mm", mm)
              .replace("dd", dd).replace("HH", hh).replace("MM", mi);
  };

  function _ensureStack() {
    var st = document.getElementById("erp-toast-stack");
    if (!st) {
      st = document.createElement("div");
      st.id = "erp-toast-stack";
      st.className = "erp-toast-stack";
      document.body.appendChild(st);
    }
    return st;
  }
  var _iconByType = {
    success: "fa-check-circle", ok: "fa-check-circle",
    warn: "fa-exclamation-triangle", warning: "fa-exclamation-triangle",
    error: "fa-times-circle", err: "fa-times-circle",
    info: "fa-info-circle"
  };
  ERP.toast = function (msg, type, opts) {
    opts = opts || {};
    var stack = _ensureStack();
    var t = document.createElement("div");
    t.className = "erp-toast";
    t.setAttribute("data-type", type || "info");
    var icon = _iconByType[type] || "fa-info-circle";
    t.innerHTML =
      '<i class="fa ' + icon + ' erp-toast-icon"></i>' +
      '<button class="erp-toast-close" aria-label="Close">&times;</button>' +
      '<div class="erp-toast-msg">' + ERP.esc(msg) + '</div>';
    stack.appendChild(t);
    var timeout = opts.timeout === undefined ? 3500 : opts.timeout;
    var timer = null;
    function close() {
      if (timer) clearTimeout(timer);
      t.style.opacity = "0"; t.style.transform = "translateX(20px)";
      t.style.transition = "opacity 0.18s, transform 0.18s";
      setTimeout(function () { if (t.parentNode) t.parentNode.removeChild(t); }, 200);
    }
    t.querySelector(".erp-toast-close").addEventListener("click", close);
    if (timeout > 0) timer = setTimeout(close, timeout);
    return { close: close };
  };

  ERP.copy = function (text, opts) {
    opts = opts || {};
    var label = opts.label || "Copied";
    function done(ok) {
      if (opts.silent) return;
      if (ok) ERP.toast(label + ": " + text, "success", { timeout: 2000 });
      else    ERP.toast("Copy failed", "error");
    }
    if (navigator.clipboard && navigator.clipboard.writeText) {
      navigator.clipboard.writeText(text).then(
        function () { done(true); }, function () { done(false); });
    } else {
      var ta = document.createElement("textarea");
      ta.value = text; ta.style.position = "fixed"; ta.style.left = "-9999px";
      document.body.appendChild(ta); ta.select();
      try { document.execCommand("copy"); done(true); }
      catch (e) { done(false); }
      finally { document.body.removeChild(ta); }
    }
  };

  ERP.statusBadge = function (status, opts) {
    opts = opts || {};
    var s = String(status || "").trim();
    if (!s) return '<span class="erp-badge" data-status="muted">\u2013</span>';
    var label = opts.label || s;
    var icon = opts.icon ? '<i class="fa ' + opts.icon + '"></i>' : '';
    return '<span class="erp-badge" data-status="' + ERP.esc(s.toLowerCase()) + '">'
           + icon + ERP.esc(label) + '</span>';
  };

  ERP.emptyMini = function (elemOrId, msg, hint, icon) {
    var el = typeof elemOrId === "string" ? document.getElementById(elemOrId) : elemOrId;
    if (!el) return;
    el.innerHTML =
      '<div class="erp-empty-mini">' +
        '<i class="fa fa-' + (icon || "inbox") + '"></i>' +
        '<div>' + ERP.esc(msg) + '</div>' +
        (hint ? '<div class="hint">' + ERP.esc(hint) + '</div>' : '') +
      '</div>';
  };

  ERP.openDrawer = function (panelId, overlayId) {
    var p = document.getElementById(panelId);
    var o = overlayId ? document.getElementById(overlayId) : null;
    if (p) { p.classList.add("open"); p.setAttribute("aria-hidden", "false"); }
    if (o) { o.classList.add("open"); }
  };
  ERP.closeDrawer = function (panelId, overlayId) {
    var p = document.getElementById(panelId);
    var o = overlayId ? document.getElementById(overlayId) : null;
    if (p) { p.classList.remove("open"); p.setAttribute("aria-hidden", "true"); }
    if (o) { o.classList.remove("open"); }
  };

  ERP.skeleton = {
    show: function (target, rows) {
      var el = typeof target === "string" ? document.getElementById(target) : target;
      if (!el) return;
      rows = rows || 6;
      var html = "";
      for (var i = 0; i < rows; i++) {
        var w = 60 + Math.round(Math.random() * 30);
        html += '<div class="skeleton-line" style="width:' + w + '%;margin:8px 0;"></div>';
      }
      el.innerHTML = html;
    },
    hide: function (target) {
      var el = typeof target === "string" ? document.getElementById(target) : target;
      if (el) el.innerHTML = "";
    }
  };

  // Backward-compat: window.showToast still works, routes to ERP.toast.
  // The existing base.js showToast will be replaced by this shim on load.
  window.showToast = function (msg, type) { ERP.toast(msg, type); };

  window.ERP = ERP;
  console.log("[erp-lib] ready. Helpers:", Object.keys(ERP).join(", "));
})(window, document);

/* ERP_DATEPICKER_V1 */
(function () {
  "use strict";
  if (window.__erpDatePickerV1) { return; }
  window.__erpDatePickerV1 = true;

  var MONTHS = ["January","February","March","April","May","June",
                "July","August","September","October","November","December"];
  var DOW = ["SU","MO","TU","WE","TH","FR","SA"];
  var pop = null, current = null, viewY = 0, viewM = 0, pending = false;

  function pad(n) { return (n < 10 ? "0" : "") + n; }
  function toISO(d) { return d.getFullYear() + "-" + pad(d.getMonth() + 1) + "-" + pad(d.getDate()); }
  function parseISO(s) {
    var p = String(s || "").split("-");
    if (p.length !== 3) { return null; }
    var d = new Date(Number(p[0]), Number(p[1]) - 1, Number(p[2]));
    return isNaN(d.getTime()) ? null : d;
  }
  function fmt(s) {
    var p = String(s || "").split("-");
    return p.length === 3 ? p[2] + "-" + p[1] + "-" + p[0] : "";
  }

  function closePop() {
    if (current && current.disp) { current.disp.classList.remove("erp-dp-open"); }
    if (pop && pop.parentNode) { pop.parentNode.removeChild(pop); }
    pop = null;
    current = null;
  }

  function render() {
    if (!pop || !current) { return; }
    var native = current.native;
    var sel = parseISO(native.value);
    var today = new Date();
    var min = parseISO(native.min), max = parseISO(native.max);
    var start = new Date(viewY, viewM, 1).getDay();
    var h = "";

    h += '<div class="erp-dp-head">';
    h += '<button type="button" class="erp-dp-nav" data-go="-1">&#8249;</button>';
    h += '<div class="erp-dp-title"><strong>' + MONTHS[viewM] + ',</strong> <span>' + viewY + '</span></div>';
    h += '<button type="button" class="erp-dp-nav" data-go="1">&#8250;</button>';
    h += '</div><div class="erp-dp-dow">';
    for (var i = 0; i < 7; i++) { h += "<span>" + DOW[i] + "</span>"; }
    h += '</div><div class="erp-dp-grid">';
    for (var c = 0; c < 42; c++) {
      var d = new Date(viewY, viewM, 1 + c - start);
      var iso = toISO(d);
      var cls = "erp-dp-day";
      if (d.getMonth() !== viewM) { cls += " muted"; }
      if (sel && iso === toISO(sel)) { cls += " sel"; }
      if (iso === toISO(today)) { cls += " today"; }
      var dis = (min && d < min) || (max && d > max);
      if (dis) { cls += " dis"; }
      h += '<button type="button" class="' + cls + '" data-iso="' + iso + '"'
         + (dis ? " disabled" : "") + ">" + d.getDate() + "</button>";
    }
    h += '</div><div class="erp-dp-foot"><button type="button" class="erp-dp-today">Today</button></div>';
    pop.innerHTML = h;
  }

  function place() {
    if (!pop || !current) { return; }
    var r = current.disp.getBoundingClientRect();
    var ph = pop.offsetHeight || 360, pw = pop.offsetWidth || 300;
    var top = r.bottom + window.scrollY + 10;
    if (r.bottom + ph + 14 > window.innerHeight) { top = r.top + window.scrollY - ph - 10; }
    var left = r.left + window.scrollX;
    left = Math.max(8, Math.min(left, window.innerWidth - pw - 8));
    pop.style.top = top + "px";
    pop.style.left = left + "px";
  }

  function pick(iso) {
    var n = current.native;
    n.value = iso;
    n.dispatchEvent(new Event("input", { bubbles: true }));
    n.dispatchEvent(new Event("change", { bubbles: true }));
    closePop();
  }

  function onPopClick(e) {
    if (!e.target || !e.target.closest) { return; }
    var go = e.target.closest("[data-go]");
    if (go) {
      viewM += Number(go.getAttribute("data-go"));
      if (viewM < 0) { viewM = 11; viewY -= 1; }
      if (viewM > 11) { viewM = 0; viewY += 1; }
      render(); place();
      return;
    }
    if (e.target.closest(".erp-dp-today")) { pick(toISO(new Date())); return; }
    var day = e.target.closest(".erp-dp-day");
    if (day && !day.disabled) { pick(day.getAttribute("data-iso")); }
  }

  function open(entry) {
    closePop();
    current = entry;
    entry.disp.classList.add("erp-dp-open");
    pop = document.createElement("div");
    pop.className = "erp-dp-pop";
    pop.addEventListener("mousedown", function (e) { e.stopPropagation(); });
    pop.addEventListener("click", onPopClick);
    document.body.appendChild(pop);
    var d = parseISO(entry.native.value) || new Date();
    viewY = d.getFullYear();
    viewM = d.getMonth();
    render();
    place();
  }

  function attach(native) {
    if (native.getAttribute("data-erpdp")) { return; }
    native.setAttribute("data-erpdp", "1");

    var disp = document.createElement("input");
    disp.type = "text";
    disp.readOnly = true;
    disp.className = (native.className ? native.className + " " : "") + "erp-dp-field";
    var st = native.getAttribute("style");
    if (st) { disp.setAttribute("style", st); }
    disp.placeholder = native.getAttribute("placeholder") || "DD-MM-YYYY";
    if (native.disabled) { disp.disabled = true; }
    native.parentNode.insertBefore(disp, native.nextSibling);
    native.classList.add("erp-dp-native");

    var entry = { native: native, disp: disp };
    function pull() { disp.value = fmt(native.value); }
    pull();

    try {
      var proto = Object.getOwnPropertyDescriptor(HTMLInputElement.prototype, "value");
      Object.defineProperty(native, "value", {
        configurable: true,
        get: function () { return proto.get.call(this); },
        set: function (v) { proto.set.call(this, v); pull(); }
      });
    } catch (err) { }

    native.addEventListener("change", pull);
    disp.addEventListener("mousedown", function (e) {
      e.preventDefault();
      e.stopPropagation();
      if (current && current.disp === disp) { closePop(); return; }
      open(entry);
    });
  }

  function scan() {
    var list = document.querySelectorAll('input[type="date"]:not([data-erpdp])');
    for (var i = 0; i < list.length; i++) { attach(list[i]); }
  }

  function schedule() {
    if (pending) { return; }
    pending = true;
    window.requestAnimationFrame(function () { pending = false; scan(); });
  }

  document.addEventListener("mousedown", closePop);
  document.addEventListener("keydown", function (e) { if (e.key === "Escape") { closePop(); } });
  window.addEventListener("resize", place);
  window.addEventListener("scroll", place, true);

  function start() {
    scan();
    new MutationObserver(schedule).observe(document.documentElement, { childList: true, subtree: true });
  }
  if (document.readyState === "loading") {
    document.addEventListener("DOMContentLoaded", start);
  } else {
    start();
  }
  window.ERP_DP_SCAN = scan;
})();
/* ERP_DATEPICKER_V1 */
(function () {
  "use strict";
  if (window.__erpDatePickerV1) { return; }
  window.__erpDatePickerV1 = true;

  var MONTHS = ["January","February","March","April","May","June",
                "July","August","September","October","November","December"];
  var DOW = ["SU","MO","TU","WE","TH","FR","SA"];
  var pop = null, current = null, viewY = 0, viewM = 0, pending = false;

  function pad(n) { return (n < 10 ? "0" : "") + n; }
  function toISO(d) { return d.getFullYear() + "-" + pad(d.getMonth() + 1) + "-" + pad(d.getDate()); }
  function parseISO(s) {
    var p = String(s || "").split("-");
    if (p.length !== 3) { return null; }
    var d = new Date(Number(p[0]), Number(p[1]) - 1, Number(p[2]));
    return isNaN(d.getTime()) ? null : d;
  }
  function fmt(s) {
    var p = String(s || "").split("-");
    return p.length === 3 ? p[2] + "-" + p[1] + "-" + p[0] : "";
  }

  function closePop() {
    if (current && current.disp) { current.disp.classList.remove("erp-dp-open"); }
    if (pop && pop.parentNode) { pop.parentNode.removeChild(pop); }
    pop = null;
    current = null;
  }

  function render() {
    if (!pop || !current) { return; }
    var native = current.native;
    var sel = parseISO(native.value);
    var today = new Date();
    var min = parseISO(native.min), max = parseISO(native.max);
    var start = new Date(viewY, viewM, 1).getDay();
    var h = "";

    h += '<div class="erp-dp-head">';
    h += '<button type="button" class="erp-dp-nav" data-go="-1">&#8249;</button>';
    h += '<div class="erp-dp-title"><strong>' + MONTHS[viewM] + ',</strong> <span>' + viewY + '</span></div>';
    h += '<button type="button" class="erp-dp-nav" data-go="1">&#8250;</button>';
    h += '</div><div class="erp-dp-dow">';
    for (var i = 0; i < 7; i++) { h += "<span>" + DOW[i] + "</span>"; }
    h += '</div><div class="erp-dp-grid">';
    for (var c = 0; c < 42; c++) {
      var d = new Date(viewY, viewM, 1 + c - start);
      var iso = toISO(d);
      var cls = "erp-dp-day";
      if (d.getMonth() !== viewM) { cls += " muted"; }
      if (sel && iso === toISO(sel)) { cls += " sel"; }
      if (iso === toISO(today)) { cls += " today"; }
      var dis = (min && d < min) || (max && d > max);
      if (dis) { cls += " dis"; }
      h += '<button type="button" class="' + cls + '" data-iso="' + iso + '"'
         + (dis ? " disabled" : "") + ">" + d.getDate() + "</button>";
    }
    h += '</div><div class="erp-dp-foot"><button type="button" class="erp-dp-today">Today</button></div>';
    pop.innerHTML = h;
  }

  function place() {
    if (!pop || !current) { return; }
    var r = current.disp.getBoundingClientRect();
    var ph = pop.offsetHeight || 360, pw = pop.offsetWidth || 300;
    var top = r.bottom + window.scrollY + 10;
    if (r.bottom + ph + 14 > window.innerHeight) { top = r.top + window.scrollY - ph - 10; }
    var left = r.left + window.scrollX;
    left = Math.max(8, Math.min(left, window.innerWidth - pw - 8));
    pop.style.top = top + "px";
    pop.style.left = left + "px";
  }

  function pick(iso) {
    var n = current.native;
    n.value = iso;
    n.dispatchEvent(new Event("input", { bubbles: true }));
    n.dispatchEvent(new Event("change", { bubbles: true }));
    closePop();
  }

  function onPopClick(e) {
    if (!e.target || !e.target.closest) { return; }
    var go = e.target.closest("[data-go]");
    if (go) {
      viewM += Number(go.getAttribute("data-go"));
      if (viewM < 0) { viewM = 11; viewY -= 1; }
      if (viewM > 11) { viewM = 0; viewY += 1; }
      render(); place();
      return;
    }
    if (e.target.closest(".erp-dp-today")) { pick(toISO(new Date())); return; }
    var day = e.target.closest(".erp-dp-day");
    if (day && !day.disabled) { pick(day.getAttribute("data-iso")); }
  }

  function open(entry) {
    closePop();
    current = entry;
    entry.disp.classList.add("erp-dp-open");
    pop = document.createElement("div");
    pop.className = "erp-dp-pop";
    pop.addEventListener("mousedown", function (e) { e.stopPropagation(); });
    pop.addEventListener("click", onPopClick);
    document.body.appendChild(pop);
    var d = parseISO(entry.native.value) || new Date();
    viewY = d.getFullYear();
    viewM = d.getMonth();
    render();
    place();
  }

  function attach(native) {
    if (native.getAttribute("data-erpdp")) { return; }
    native.setAttribute("data-erpdp", "1");

    var disp = document.createElement("input");
    disp.type = "text";
    disp.readOnly = true;
    disp.className = (native.className ? native.className + " " : "") + "erp-dp-field";
    var st = native.getAttribute("style");
    if (st) { disp.setAttribute("style", st); }
    disp.placeholder = native.getAttribute("placeholder") || "DD-MM-YYYY";
    if (native.disabled) { disp.disabled = true; }
    native.parentNode.insertBefore(disp, native.nextSibling);
    native.classList.add("erp-dp-native");

    var entry = { native: native, disp: disp };
    function pull() { disp.value = fmt(native.value); }
    pull();

    try {
      var proto = Object.getOwnPropertyDescriptor(HTMLInputElement.prototype, "value");
      Object.defineProperty(native, "value", {
        configurable: true,
        get: function () { return proto.get.call(this); },
        set: function (v) { proto.set.call(this, v); pull(); }
      });
    } catch (err) { }

    native.addEventListener("change", pull);
    disp.addEventListener("mousedown", function (e) {
      e.preventDefault();
      e.stopPropagation();
      if (current && current.disp === disp) { closePop(); return; }
      open(entry);
    });
  }

  function scan() {
    var list = document.querySelectorAll('input[type="date"]:not([data-erpdp])');
    for (var i = 0; i < list.length; i++) { attach(list[i]); }
  }

  function schedule() {
    if (pending) { return; }
    pending = true;
    window.requestAnimationFrame(function () { pending = false; scan(); });
  }

  document.addEventListener("mousedown", closePop);
  document.addEventListener("keydown", function (e) { if (e.key === "Escape") { closePop(); } });
  window.addEventListener("resize", place);
  window.addEventListener("scroll", place, true);

  function start() {
    scan();
    new MutationObserver(schedule).observe(document.documentElement, { childList: true, subtree: true });
  }
  if (document.readyState === "loading") {
    document.addEventListener("DOMContentLoaded", start);
  } else {
    start();
  }
  window.ERP_DP_SCAN = scan;
})();
/* ERP_FIELD_ARROWNAV_V1 */
(function () {
  "use strict";
  if (window.__erpFieldArrowNavV1) { return; }
  window.__erpFieldArrowNavV1 = true;

  var SEL = "input:not([type=hidden]):not([disabled]),textarea:not([disabled]),[role=combobox]";

  function fields(root) {
    var all = root.querySelectorAll(SEL);
    var out = [];
    for (var i = 0; i < all.length; i++) {
      if (all[i].offsetWidth > 0 || all[i].offsetHeight > 0) { out.push(all[i]); }
    }
    return out;
  }

  function move(root, from, step) {
    var list = fields(root);
    var i = list.indexOf(from);
    if (i < 0) { return; }
    var next = list[i + step];
    if (!next) { return; }
    next.focus();
    if (typeof next.select === "function") {
      try { next.select(); } catch (err) { }
    }
  }

  document.addEventListener("keydown", function (e) {
    if (e.defaultPrevented || e.ctrlKey || e.altKey || e.metaKey || e.isComposing) { return; }
    if (e.key !== "ArrowUp" && e.key !== "ArrowDown" && e.key !== "ArrowLeft" && e.key !== "ArrowRight") { return; }

    var t = e.target;
    if (!t || !t.closest) { return; }

    var root = t.closest(".osv-drawer");
    if (!root) { return; }

    var tag = String(t.tagName || "").toUpperCase();
    if (tag === "TEXTAREA") { return; }
    if (t.getAttribute("role") === "combobox" || t.closest(".p-select")) { return; }
    if (tag === "INPUT" && String(t.type || "").toLowerCase() === "date") { return; }

    var step = 0;

    if (e.key === "ArrowDown") { step = 1; }
    if (e.key === "ArrowUp") { step = -1; }

    if (e.key === "ArrowRight" || e.key === "ArrowLeft") {
      if (tag !== "INPUT") { return; }
      var s = t.selectionStart, en = t.selectionEnd;
      if (s === null || s !== en) { return; }
      var len = String(t.value || "").length;
      if (e.key === "ArrowRight" && s >= len) { step = 1; }
      if (e.key === "ArrowLeft" && s <= 0) { step = -1; }
      if (!step) { return; }
    }

    if (!step) { return; }
    e.preventDefault();
    move(root, t, step);
  });
})();
/* ERP_DATEFMT_V1  system-wide DD-MM-YYYY for displayed dates */
(function () {
  if (window.__erpDateFmtV1) { return; }
  window.__erpDateFmtV1 = true;

  var SKIP_TAGS = {
    INPUT: 1, TEXTAREA: 1, SELECT: 1, OPTION: 1,
    SCRIPT: 1, STYLE: 1, CODE: 1, PRE: 1
  };
  var FIND = /(?<![\d-])(\d{4})-(\d{2})-(\d{2})(?![\d-])/g;
  var HAS = /\d{4}-\d{2}-\d{2}/;
  var mo = null;

  function conv(txt) {
    return txt.replace(FIND, function (whole, y, m, d) {
      var yi = Number(y), mi = Number(m), di = Number(d);
      if (mi < 1 || mi > 12 || di < 1 || di > 31) { return whole; }
      if (yi < 1900 || yi > 2999) { return whole; }
      return d + "-" + m + "-" + y;
    });
  }

  function skip(el) {
    while (el && el.nodeType === 1) {
      if (SKIP_TAGS[el.tagName]) { return true; }
      if (el.isContentEditable) { return true; }
      if (el.hasAttribute && el.hasAttribute("data-no-date-format")) { return true; }
      el = el.parentElement;
    }
    return false;
  }

  function scan() {
    var root = document.body;
    if (!root) { return; }
    var walker = document.createTreeWalker(root, NodeFilter.SHOW_TEXT, null);
    var batch = [];
    var node;
    while ((node = walker.nextNode())) {
      var v = node.nodeValue;
      if (!v || v.length > 400 || v.indexOf("-") < 0) { continue; }
      if (!HAS.test(v)) { continue; }
      if (skip(node.parentElement)) { continue; }
      var out = conv(v);
      if (out !== v) { batch.push([node, out]); }
    }
    if (!batch.length) { return; }
    if (mo) { try { mo.disconnect(); } catch (e) { } }
    for (var i = 0; i < batch.length; i++) { batch[i][0].nodeValue = batch[i][1]; }
    if (mo) { try { mo.observe(document.body, OBS); } catch (e) { } }
  }

  var OBS = { childList: true, subtree: true, characterData: true };
  var timer = null;

  function schedule() {
    if (timer) { return; }
    timer = setTimeout(function () { timer = null; scan(); }, 120);
  }

  function boot() {
    scan();
    try {
      mo = new MutationObserver(schedule);
      mo.observe(document.body, OBS);
    } catch (e) { }
  }

  if (document.readyState === "loading") {
    document.addEventListener("DOMContentLoaded", boot);
  } else {
    boot();
  }
})();