/* OEE_ADMIN_SIDEBAR_NAV_V2
 * Add an OEE Entry link beside CNC / VMC Planning for ADMIN only.
 * This file is injected exclusively under a Jinja admin role check in base.html.
 * Clone the existing nav item so typography, indentation and responsive
 * sidebar styles continue to match the app without assuming CSS classes.
 */
(function () {
    "use strict";
    // OEE_ADMIN_SHARED_OPERATOR_NAV_V3
    // This asset is loaded by base.html ONLY for admin sessions.
    // Reuse the same human-operator control as zone workstations.
    window.NMTG_OEE_ADMIN_ENTRY_V3 = true;
    // Repair a possible initialization race if this deferred asset loads
    // after the page's 100ms Zone-only operator initialization.
    window.setTimeout(function () {
        if (window.location.pathname.indexOf("/oee-machine/operator") !== 0) { return; }
        if (document.getElementById("machine-oee-operator-search-v130")) { return; }
        if (typeof window.machineOeeInitActualOperatorV1 === "function") {
            window.machineOeeInitActualOperatorV1();
        }
    }, 250);
    var URL = "/oee-machine/operator";
    var LABEL = "OEE Entry";

    function clean(s) {
        return String(s || "").replace(/\s+/g, " ").trim();
    }

    function isPlanningLink(el) {
        return /\bCNC\s*\/\s*VMC\s+Planning\b/i.test(clean(el.textContent));
    }

    function hasLink() {
        var links = document.querySelectorAll("a[href]");
        for (var i = 0; i < links.length; i++) {
            if (clean(links[i].textContent) === LABEL) { return true; }
            var href = links[i].getAttribute("href") || "";
            if (href.split("?")[0].replace(/\/$/, "") === URL) { return true; }
        }
        return false;
    }

    function insertLink() {
        if (hasLink()) { return true; }

        // Restrict search to the sidebar; never duplicate a content/table link.
        var links = document.querySelectorAll(
            "aside a, .sidebar a, #sidebar a, [class*='sidebar'] a, nav a"
        );
        var anchor = null;
        for (var i = 0; i < links.length; i++) {
            if (isPlanningLink(links[i])) { anchor = links[i]; break; }
        }
        if (!anchor || !anchor.parentNode) { return false; }

        // Standard sidebar markup is often <li><a>..</a></li>.
        // Clone the whole LI in that case to keep one menu item per row.
        var sourceRow = anchor.parentElement &&
                        anchor.parentElement.tagName === "LI"
                        ? anchor.parentElement : anchor;
        var item = sourceRow.cloneNode(true);
        var link = (sourceRow === anchor) ? item : item.querySelector("a");
        if (!link) { return false; }
        link.setAttribute("href", URL);
        link.removeAttribute("id");
        link.removeAttribute("onclick");
        link.removeAttribute("aria-current");
        ["active", "selected", "current", "on"].forEach(function (x) {
            item.classList.remove(x);
            link.classList.remove(x);
        });

        var descendants = item.querySelectorAll("[id], [onclick], [aria-current], .active, .selected, .current, .on");
        for (var j = 0; j < descendants.length; j++) {
            descendants[j].removeAttribute("id");
            descendants[j].removeAttribute("onclick");
            descendants[j].removeAttribute("aria-current");
            ["active", "selected", "current", "on"].forEach(function (x) {
                descendants[j].classList.remove(x);
            });
        }

        var walker = document.createTreeWalker(item, NodeFilter.SHOW_TEXT);
        var txt;
        var replaced = false;
        while ((txt = walker.nextNode())) {
            if (isPlanningLink({ textContent: txt.nodeValue })) {
                txt.nodeValue = txt.nodeValue.replace(/CNC\s*\/\s*VMC\s+Planning/i, LABEL);
                replaced = true;
                break;
            }
        }
        if (!replaced) { item.textContent = LABEL; }
        link.setAttribute("aria-label", LABEL);
        if (window.location.pathname.replace(/\/$/, "") === URL) {
            link.classList.add("active");
            link.setAttribute("aria-current", "page");
        }
        sourceRow.parentNode.insertBefore(item, sourceRow.nextSibling);
        return true;
    }

    function setup() {
        if (insertLink()) { return; }
        // Some installations render sidebar links after the initial DOM load.
        var observer = new MutationObserver(function () {
            if (insertLink()) { observer.disconnect(); }
        });
        observer.observe(document.body, { childList: true, subtree: true });
    }

    if (document.readyState === "loading") {
        document.addEventListener("DOMContentLoaded", setup, { once: true });
    } else {
        setup();
    }
})();
