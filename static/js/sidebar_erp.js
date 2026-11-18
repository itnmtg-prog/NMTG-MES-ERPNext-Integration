(function () {
    "use strict";

    const STORAGE_KEY = "jms_sidebar_collapsed";

    function isDesktop() {
        return window.matchMedia("(min-width: 769px)").matches;
    }

    function applyState(collapsed) {

        document.documentElement.classList.remove(
            "sidebar-collapsed-preload"
        );

        if (!isDesktop()) {
            document.body.classList.remove("sidebar-collapsed");
            return;
        }

        document.body.classList.toggle("sidebar-collapsed", collapsed);

        const icon = document.getElementById("erp-sidebar-collapse-icon");
        const btn = document.getElementById("erp-sidebar-collapse");

        if (icon) {
            icon.className = collapsed
                ? "fa fa-angle-right"
                : "fa fa-angle-left";
        }

        if (btn) {
            btn.title = collapsed
                ? "Expand sidebar"
                : "Collapse sidebar";
        }
    }

    function toggleSidebar() {

        if (!isDesktop()) return;

        const collapsed =
            !document.body.classList.contains("sidebar-collapsed");

        localStorage.setItem(
            STORAGE_KEY,
            collapsed ? "1" : "0"
        );

        applyState(collapsed);
    }

    function searchModules() {

        if (document.body.classList.contains("sidebar-collapsed")) {
            localStorage.setItem(STORAGE_KEY, "0");
            applyState(false);
        }

        const query = window.prompt("Search modules");

        if (query === null) return;

        const needle = query.trim().toLowerCase();

        if (!needle) return;

        const links = Array.from(
            document.querySelectorAll(".sidebar-links .sidebar-link")
        );

        const match = links.find(function (link) {
            return link.textContent
                .trim()
                .toLowerCase()
                .includes(needle);
        });

        if (match) {
            window.location.href = match.href;
        }
    }

    document.addEventListener("DOMContentLoaded", function () {

        const stored = localStorage.getItem(STORAGE_KEY);

        /* Default is expanded */
        applyState(stored === "1");

        const collapseBtn =
            document.getElementById("erp-sidebar-collapse");

        if (collapseBtn) {
            collapseBtn.addEventListener("click", toggleSidebar);
        }

        const searchBtn =
            document.getElementById("erp-sidebar-search-btn");

        if (searchBtn) {
            searchBtn.addEventListener("click", searchModules);
        }

    });

    document.addEventListener("keydown", function (event) {

        if (
            (event.ctrlKey || event.metaKey) &&
            event.key.toLowerCase() === "k"
        ) {
            event.preventDefault();
            searchModules();
        }
    });

    window.addEventListener("resize", function () {
        const stored = localStorage.getItem(STORAGE_KEY);
        applyState(stored === "1");
    });

})();


/* =========================================================
   COLLAPSED_DATE_FILTER_FLYOUT_V1
========================================================= */

(function () {
    "use strict";

    const FILTER_KEY = "jms_filter_date";


    function getElements() {
        return {
            root:
                document.getElementById(
                    "sidebar-date-filter"
                ),

            toggle:
                document.getElementById(
                    "erp-date-filter-toggle"
                ),

            popover:
                document.getElementById(
                    "erp-date-filter-popover"
                ),

            input:
                document.getElementById(
                    "global-date-filter"
                ),

            clear:
                document.querySelector(
                    "#sidebar-date-filter .sidebar-date-clear"
                ),

            dot:
                document.getElementById(
                    "erp-date-active-dot"
                )
        };
    }


    function sidebarIsCollapsed() {
        return (
            window.matchMedia(
                "(min-width: 769px)"
            ).matches &&
            document.body.classList.contains(
                "sidebar-collapsed"
            )
        );
    }


    function closeDateFlyout() {

        const el = getElements();

        if (!el.root) {
            return;
        }

        el.root.classList.remove(
            "date-flyout-open"
        );

        if (el.toggle) {
            el.toggle.setAttribute(
                "aria-expanded",
                "false"
            );
        }
    }


    function openDateFlyout() {

        const el = getElements();

        if (
            !el.root ||
            !el.toggle ||
            !sidebarIsCollapsed()
        ) {
            return;
        }

        el.root.classList.add(
            "date-flyout-open"
        );

        el.toggle.setAttribute(
            "aria-expanded",
            "true"
        );


        /*
         * Put keyboard focus directly onto the
         * existing date field.
         */
        window.setTimeout(function () {

            if (el.input) {
                el.input.focus();
            }

        }, 40);
    }


    function toggleDateFlyout() {

        const el = getElements();

        if (!el.root) {
            return;
        }

        if (
            el.root.classList.contains(
                "date-flyout-open"
            )
        ) {
            closeDateFlyout();
        }
        else {
            openDateFlyout();
        }
    }


    function syncDateIndicator() {

        const el = getElements();

        if (!el.root) {
            return;
        }

        let value = "";

        if (
            el.input &&
            el.input.value
        ) {
            value = el.input.value;
        }
        else {
            try {
                value =
                    localStorage.getItem(
                        FILTER_KEY
                    ) || "";
            }
            catch (error) {
                value = "";
            }
        }


        const active = Boolean(value);


        el.root.classList.toggle(
            "has-active-date",
            active
        );


        if (el.dot) {
            el.dot.hidden = !active;
        }


        if (el.toggle) {

            el.toggle.title = active
                ? "Date filter active: " + value
                : "Filter by date";

        }
    }


    /*
     * Public helper.
     * Existing filter logic does not depend on this,
     * but it allows indicator refresh when needed.
     */
    window.updateSidebarDateFilterIndicator =
        syncDateIndicator;


    document.addEventListener(
        "DOMContentLoaded",
        function () {

            const el = getElements();

            /*
             * Pages without the sidebar date filter
             * require no further work.
             */
            if (!el.root) {
                return;
            }


            if (el.toggle) {

                el.toggle.addEventListener(
                    "click",
                    function (event) {

                        event.preventDefault();
                        event.stopPropagation();

                        toggleDateFlyout();

                    }
                );

            }


            if (el.popover) {

                el.popover.addEventListener(
                    "click",
                    function (event) {

                        /*
                         * Clicking inside the flyout
                         * must not close it.
                         */
                        event.stopPropagation();

                    }
                );

            }


            if (el.input) {

                el.input.addEventListener(
                    "change",
                    function () {

                        /*
                         * Existing inline onchange first
                         * updates the actual filter.
                         * Indicator refreshes afterwards.
                         */
                        window.setTimeout(
                            syncDateIndicator,
                            0
                        );

                    }
                );

            }


            if (el.clear) {

                el.clear.addEventListener(
                    "click",
                    function () {

                        window.setTimeout(
                            syncDateIndicator,
                            0
                        );

                    }
                );

            }


            /*
             * Click outside closes the flyout.
             */
            document.addEventListener(
                "click",
                function () {

                    closeDateFlyout();

                }
            );


            /*
             * Escape closes the flyout.
             */
            document.addEventListener(
                "keydown",
                function (event) {

                    if (event.key === "Escape") {
                        closeDateFlyout();
                    }

                }
            );


            /*
             * Initial active-date indicator.
             */
            window.setTimeout(
                syncDateIndicator,
                0
            );

        }
    );


    /*
     * If sidebar is expanded while the date
     * flyout is open, close the floating state.
     */
    window.addEventListener(
        "resize",
        function () {

            if (!sidebarIsCollapsed()) {
                closeDateFlyout();
            }

        }
    );

})();

/* =========================================================
   ERP_COMMAND_PALETTE_V1
========================================================= */

(function () {
    "use strict";

    let selectedIndex = 0;
    let visibleCommands = [];


    function getElements() {

        return {
            overlay:
                document.getElementById(
                    "erp-command-overlay"
                ),

            input:
                document.getElementById(
                    "erp-command-input"
                ),

            list:
                document.getElementById(
                    "erp-command-list"
                )
        };

    }


    function getCommands() {

        const links = Array.from(
            document.querySelectorAll(
                ".sidebar-links .sidebar-link"
            )
        );


        return links
            .map(function (link) {

                const textNode =
                    link.querySelector(
                        ".sidebar-text"
                    );

                const name = textNode
                    ? textNode.textContent.trim()
                    : link.textContent.trim();


                return {
                    name: name,
                    url: link.href
                };

            })
            .filter(function (command) {

                return (
                    command.name &&
                    command.url
                );

            });

    }


    function selectIndex(index) {

        const el = getElements();

        if (!el.list || !visibleCommands.length) {
            return;
        }


        if (index < 0) {
            index = visibleCommands.length - 1;
        }


        if (index >= visibleCommands.length) {
            index = 0;
        }


        selectedIndex = index;


        const items = Array.from(
            el.list.querySelectorAll(
                ".erp-command-item"
            )
        );


        items.forEach(
            function (item, itemIndex) {

                const selected =
                    itemIndex === selectedIndex;

                item.classList.toggle(
                    "is-selected",
                    selected
                );

                item.setAttribute(
                    "aria-selected",
                    selected ? "true" : "false"
                );

            }
        );


        const current =
            items[selectedIndex];

        if (current) {

            current.scrollIntoView({
                block: "nearest"
            });

        }

    }


    function renderCommands(query) {

        const el = getElements();

        if (!el.list) {
            return;
        }


        const needle =
            (query || "")
                .trim()
                .toLowerCase();


        visibleCommands =
            getCommands().filter(
                function (command) {

                    return (
                        !needle ||
                        command.name
                            .toLowerCase()
                            .includes(needle)
                    );

                }
            );


        el.list.innerHTML = "";


        if (!visibleCommands.length) {

            const empty =
                document.createElement("div");

            empty.className =
                "erp-command-empty";

            empty.textContent =
                "No matching module found";

            el.list.appendChild(empty);

            selectedIndex = -1;

            return;

        }


        visibleCommands.forEach(
            function (command, index) {

                const button =
                    document.createElement("button");

                button.type = "button";

                button.className =
                    "erp-command-item";

                button.setAttribute(
                    "role",
                    "option"
                );


                const name =
                    document.createElement("span");

                name.className =
                    "erp-command-item-name";

                name.textContent =
                    command.name;


                const type =
                    document.createElement("span");

                type.className =
                    "erp-command-item-type";

                type.textContent =
                    "Module";


                button.appendChild(name);
                button.appendChild(type);


                button.addEventListener(
                    "mouseenter",
                    function () {

                        selectIndex(index);

                    }
                );


                button.addEventListener(
                    "click",
                    function () {

                        window.location.href =
                            command.url;

                    }
                );


                el.list.appendChild(button);

            }
        );


        selectIndex(0);

    }


    function openCommandPalette() {

        const el = getElements();

        if (
            !el.overlay ||
            !el.input ||
            !el.list
        ) {
            return;
        }


        el.overlay.hidden = false;

        el.overlay.setAttribute(
            "aria-hidden",
            "false"
        );


        el.input.value = "";

        renderCommands("");


        window.setTimeout(
            function () {

                el.input.focus();

            },
            20
        );

    }


    function closeCommandPalette() {

        const el = getElements();

        if (!el.overlay) {
            return;
        }


        el.overlay.hidden = true;

        el.overlay.setAttribute(
            "aria-hidden",
            "true"
        );

    }


    function chooseCurrentCommand() {

        if (
            selectedIndex < 0 ||
            selectedIndex >= visibleCommands.length
        ) {
            return;
        }


        const command =
            visibleCommands[selectedIndex];


        if (command && command.url) {

            window.location.href =
                command.url;

        }

    }


    function initializePalette() {

        const el = getElements();

        if (
            !el.overlay ||
            !el.input ||
            !el.list
        ) {
            return;
        }


        el.input.addEventListener(
            "input",
            function () {

                renderCommands(
                    el.input.value
                );

            }
        );


        el.input.addEventListener(
            "keydown",
            function (event) {

                if (event.key === "ArrowDown") {

                    event.preventDefault();

                    selectIndex(
                        selectedIndex + 1
                    );

                    return;

                }


                if (event.key === "ArrowUp") {

                    event.preventDefault();

                    selectIndex(
                        selectedIndex - 1
                    );

                    return;

                }


                if (event.key === "Enter") {

                    event.preventDefault();

                    chooseCurrentCommand();

                    return;

                }


                if (event.key === "Escape") {

                    event.preventDefault();

                    closeCommandPalette();

                }

            }
        );


        el.overlay.addEventListener(
            "mousedown",
            function (event) {

                if (event.target === el.overlay) {

                    closeCommandPalette();

                }

            }
        );

    }


    /*
     * CAPTURE click before the older sidebar search
     * listener can run window.prompt().
     */
    document.addEventListener(
        "click",
        function (event) {

            const button =
                event.target.closest(
                    "#erp-sidebar-search-btn"
                );


            if (!button) {
                return;
            }


            event.preventDefault();

            event.stopImmediatePropagation();

            openCommandPalette();

        },
        true
    );


    /*
     * CAPTURE Ctrl+K before the legacy handler.
     */
    document.addEventListener(
        "keydown",
        function (event) {

            if (
                (event.ctrlKey || event.metaKey) &&
                event.key.toLowerCase() === "k"
            ) {

                event.preventDefault();

                event.stopImmediatePropagation();

                openCommandPalette();

            }

        },
        true
    );


    /*
     * ESC also works when focus is elsewhere.
     */
    document.addEventListener(
        "keydown",
        function (event) {

            const el = getElements();

            if (
                event.key === "Escape" &&
                el.overlay &&
                !el.overlay.hidden
            ) {

                event.preventDefault();

                closeCommandPalette();

            }

        }
    );


    if (document.readyState === "loading") {

        document.addEventListener(
            "DOMContentLoaded",
            initializePalette
        );

    }
    else {

        initializePalette();

    }

})();

/* =========================================================
   ERP_DYNAMIC_PAGE_HEADER_V1
========================================================= */

(function () {
    "use strict";


    function syncSidebarPageHeader() {

        const headerIcon =
            document.getElementById(
                "erp-current-page-icon"
            );

        const headerName =
            document.getElementById(
                "erp-current-page-name"
            );


        if (!headerIcon || !headerName) {
            return;
        }


        /*
         * The active navigation item is already determined
         * by the existing Jinja/sidebar permission logic.
         */
        const activeLink =
            document.querySelector(
                ".sidebar-links .sidebar-link.active"
            );


        if (!activeLink) {

            headerName.textContent = "NMTG";

            headerIcon.innerHTML =
                '<i class="fa fa-industry" aria-hidden="true"></i>';

            return;
        }


        const activeText =
            activeLink.querySelector(
                ".sidebar-text"
            );


        const activeIcon =
            activeLink.querySelector(
                ".sidebar-icon"
            );


        /*
         * Page name
         */
        if (activeText) {

            headerName.textContent =
                activeText.textContent.trim();

        }
        else {

            headerName.textContent =
                activeLink.textContent.trim();

        }


        /*
         * Reuse the exact same icon already shown
         * beside the active navigation item.
         */
        if (activeIcon) {

            headerIcon.innerHTML =
                activeIcon.innerHTML;

        }
        else {

            headerIcon.innerHTML =
                '<i class="fa fa-file-o" aria-hidden="true"></i>';

        }

    }


    if (document.readyState === "loading") {

        document.addEventListener(
            "DOMContentLoaded",
            syncSidebarPageHeader
        );

    }
    else {

        syncSidebarPageHeader();

    }


    /*
     * Public helper in case a future page changes
     * its active navigation state dynamically.
     */
    window.syncSidebarPageHeader =
        syncSidebarPageHeader;

})();

/* =========================================================
   ERP_HEADER_MENU_THEME_V1
========================================================= */

(function () {
    "use strict";

    const THEME_KEY = "jms_theme";


    function elements() {

        return {
            header:
                document.querySelector(
                    ".erp-current-page"
                ),

            menu:
                document.getElementById(
                    "erp-header-menu"
                ),

            reload:
                document.getElementById(
                    "erp-header-reload"
                ),

            theme:
                document.getElementById(
                    "erp-header-theme-toggle"
                ),

            themeIcon:
                document.getElementById(
                    "erp-header-theme-icon"
                )
        };

    }


    function menuIsOpen() {

        const el = elements();

        return Boolean(
            el.menu &&
            !el.menu.hidden
        );

    }


    function openMenu() {

        const el = elements();

        if (!el.menu || !el.header) {
            return;
        }

        el.menu.hidden = false;

        el.header.setAttribute(
            "aria-expanded",
            "true"
        );

    }


    function closeMenu() {

        const el = elements();

        if (!el.menu || !el.header) {
            return;
        }

        el.menu.hidden = true;

        el.header.setAttribute(
            "aria-expanded",
            "false"
        );

    }


    function toggleMenu() {

        if (menuIsOpen()) {
            closeMenu();
        }
        else {
            openMenu();
        }

    }


    function isDark() {

        return document.documentElement
            .classList
            .contains("jms-dark-theme");

    }


    function syncThemeIcon() {

        const el = elements();

        if (!el.themeIcon) {
            return;
        }

        el.themeIcon.className =
            isDark()
                ? "fa fa-sun-o"
                : "fa fa-moon-o";

    }


    function toggleTheme() {

        const nextDark = !isDark();

        document.documentElement
            .classList
            .toggle(
                "jms-dark-theme",
                nextDark
            );

        try {

            localStorage.setItem(
                THEME_KEY,
                nextDark ? "dark" : "light"
            );

        }
        catch (error) {}

        syncThemeIcon();

        closeMenu();

    }


    function initializeHeaderMenu() {

        const el = elements();

        if (!el.header || !el.menu) {
            return;
        }


        /*
         * Existing dynamic page header stays unchanged.
         * We only make the whole header clickable.
         */
        el.header.setAttribute(
            "role",
            "button"
        );

        el.header.setAttribute(
            "tabindex",
            "0"
        );

        el.header.setAttribute(
            "aria-haspopup",
            "menu"
        );

        el.header.setAttribute(
            "aria-expanded",
            "false"
        );


        el.header.addEventListener(
            "click",
            function (event) {

                event.stopPropagation();

                toggleMenu();

            }
        );


        el.header.addEventListener(
            "keydown",
            function (event) {

                if (
                    event.key === "Enter" ||
                    event.key === " "
                ) {

                    event.preventDefault();

                    toggleMenu();

                }

                if (event.key === "Escape") {

                    closeMenu();

                }

            }
        );


        el.menu.addEventListener(
            "click",
            function (event) {

                event.stopPropagation();

            }
        );


        if (el.reload) {

            el.reload.addEventListener(
                "click",
                function () {

                    window.location.reload();

                }
            );

        }


        if (el.theme) {

            el.theme.addEventListener(
                "click",
                toggleTheme
            );

        }


        document.addEventListener(
            "click",
            closeMenu
        );


        document.addEventListener(
            "keydown",
            function (event) {

                if (event.key === "Escape") {
                    closeMenu();
                }

            }
        );


        syncThemeIcon();

    }


    if (document.readyState === "loading") {

        document.addEventListener(
            "DOMContentLoaded",
            initializeHeaderMenu
        );

    }
    else {

        initializeHeaderMenu();

    }


    window.syncJmsThemeIcon =
        syncThemeIcon;

})();


// NMTG_UPCOMING_DD_PANEL_V1
(function () {
    "use strict";

    function initializeUpcomingDdPanel() {
        const trigger = document.getElementById(
            "erp-sidebar-notification-btn"
        );
        const panel = document.getElementById("nmtg-dd-panel");
        const overlay = document.getElementById(
            "nmtg-dd-panel-overlay"
        );
        const closeButton = document.getElementById(
            "nmtg-dd-panel-close"
        );

        if (!trigger || !panel || !overlay || !closeButton) {
            return;
        }

        let previousFocus = null;

        trigger.setAttribute("aria-haspopup", "dialog");
        trigger.setAttribute("aria-controls", "nmtg-dd-panel");
        trigger.setAttribute("aria-expanded", "false");
        trigger.title = "Delivery Notifications";

        function closePanel() {
            if (panel.hidden) return;

            panel.hidden = true;
            overlay.hidden = true;
            document.body.classList.remove("nmtg-dd-panel-open");
            trigger.setAttribute("aria-expanded", "false");

            if (previousFocus && previousFocus.isConnected) {
                previousFocus.focus();
            }
        }

        function openPanel() {
            if (!panel.hidden) return;

            previousFocus = document.activeElement;
            panel.hidden = false;
            overlay.hidden = false;
            document.body.classList.add("nmtg-dd-panel-open");
            trigger.setAttribute("aria-expanded", "true");
            closeButton.focus();
        }

        trigger.addEventListener("click", function () {
            if (panel.hidden) {
                openPanel();
            } else {
                closePanel();
            }
        });

        closeButton.addEventListener("click", closePanel);
        overlay.addEventListener("click", closePanel);

        document.addEventListener("keydown", function (event) {
            if (panel.hidden) return;

            if (event.key === "Escape") {
                event.preventDefault();
                closePanel();
            }

            if (event.key === "Tab") {
                const focusable = Array.from(
                    panel.querySelectorAll(
                        'button:not([disabled]), a[href], ' +
                        'input:not([disabled]), [tabindex="0"]'
                    )
                ).filter(function (el) {
                    return el.getClientRects().length > 0;
                });

                if (!focusable.length) {
                    event.preventDefault();
                    panel.focus();
                    return;
                }

                const first = focusable[0];
                const last = focusable[focusable.length - 1];

                if (event.shiftKey &&
                    document.activeElement === first) {
                    event.preventDefault();
                    last.focus();
                } else if (!event.shiftKey &&
                    document.activeElement === last) {
                    event.preventDefault();
                    first.focus();
                }
            }
        });
    }

    if (document.readyState === "loading") {
        document.addEventListener(
            "DOMContentLoaded",
            initializeUpcomingDdPanel
        );
    } else {
        initializeUpcomingDdPanel();
    }
})();

// NMTG_DD_ERP_STYLE_V3
(function () {
    "use strict";

    const endpoint = "/api/dispatch-planning/upcoming-deliveries";

    function node(tag, className, text) {
        const e = document.createElement(tag);
        if (className) e.className = className;
        if (text !== undefined) e.textContent = String(text);
        return e;
    }

    function formatDate(iso) {
        const p = String(iso || "").split("-");
        return p.length === 3
            ? p[2] + "/" + p[1] + "/" + p[0]
            : String(iso || "-");
    }

    function targetUrl(item) {
        const q = new URLSearchParams({
            item_id: String(item.item_id),
            date: String(item.delivery_date),
            production_status: String(item.production_status || "")
        });
        return "/dispatch-planning?" + q.toString();
    }

    function urgencyText(days) {
        if (days === 0) return "Due Today";
        if (days < 0) return Math.abs(days) + " Days Overdue";
        return days === 1 ? "1 Day Left" : days + " Days Left";
    }

    function createNotification(item, conflict) {
        const link = node(
            "a",
            "nmtg-dd-v3-item" + (item.is_read ? " is-read" : " is-unread")
        );
        link.href = targetUrl(item);
        link.title = "Open FG record in Dispatch Planning";

        const avatar = node("span", "nmtg-dd-v3-avatar");
        avatar.setAttribute("aria-hidden", "true");

        const icon = node("i", "fa fa-cube");
        avatar.appendChild(icon);
        link.appendChild(avatar);

        if (!item.is_read) {
            const unreadDot = node("span", "nmtg-dd-v4-unread-dot");
            unreadDot.setAttribute("aria-label", "Unread");
            link.appendChild(unreadDot);
        }

        const content = node("div", "nmtg-dd-v3-content");
        const product = node(
            "div",
            "nmtg-dd-v3-product",
            item.assembly_name || "Unnamed Assembly"
        );
        content.appendChild(product);

        const customer = node(
            "div",
            "nmtg-dd-v3-customer",
            item.customer_name || "-"
        );
        content.appendChild(customer);

        const details = node("div", "nmtg-dd-v3-details");
        details.appendChild(
            node("span", "", "SO: " + (item.so_no || "-"))
        );
        details.appendChild(
            node("span", "", "WO: " + (item.work_order_no || "-"))
        );
        content.appendChild(details);

        const bottom = node("div", "nmtg-dd-v3-bottom");
        const days = Number(item.days_remaining);

        const urgency = node(
            "span",
            "nmtg-dd-v3-urgency" +
                (days === 0 ? " due" : ""),
            conflict ? "Verify Delivery Date" : urgencyText(days)
        );

        if (conflict) urgency.classList.add("conflict");

        bottom.appendChild(urgency);
        bottom.appendChild(
            node("span", "nmtg-dd-v3-date", formatDate(item.delivery_date))
        );

        content.appendChild(bottom);
        link.appendChild(content);

        // NMTG_DD_READ_ACTIONS_V1
        link.addEventListener("click", async function (event) {
            if (
                event.defaultPrevented ||
                event.button !== 0 ||
                event.ctrlKey ||
                event.metaKey ||
                event.shiftKey ||
                event.altKey
            ) {
                return;
            }

            event.preventDefault();

            if (link.dataset.navigating === "1") return;
            link.dataset.navigating = "1";

            try {
                const response = await fetch(
                    "/api/dispatch-planning/notifications/mark-read",
                    {
                        method: "POST",
                        credentials: "same-origin",
                        headers: {
                            "Content-Type": "application/json"
                        },
                        body: JSON.stringify({
                            notification_key: item.notification_key
                        })
                    }
                );

                const result = await response.json();

                if (!response.ok || !result.success) {
                    throw Error(result.error || "Mark Read failed");
                }
            } catch (error) {
                console.error(
                    "[DD Notifications] Mark Read failed:",
                    error
                );
                // Navigation remains available even if read update fails.
            }

            window.location.assign(link.href);
        });

        return link;
    }


    // NMTG_HISTORICAL_REVIEW_UI_V1
    function createHistoricalReview(item) {
        const link = node("a", "nmtg-dd-v3-item is-read");
        link.href = targetUrl(item);
        link.title = "Review historical delivery in Dispatch Planning";
        link.style.borderLeft = "3px solid #d97706";

        const avatar = node("span", "nmtg-dd-v3-avatar");
        avatar.appendChild(node("i", "fa fa-history"));
        link.appendChild(avatar);

        const content = node("div", "nmtg-dd-v3-content");
        content.appendChild(node(
            "div", "nmtg-dd-v3-product",
            item.assembly_name || "Unnamed Assembly"
        ));
        content.appendChild(node(
            "div", "nmtg-dd-v3-customer",
            item.customer_name || "-"
        ));

        const details = node("div", "nmtg-dd-v3-details");
        details.appendChild(node(
            "span", "", "SO: " + (item.so_no || "-")
        ));
        details.appendChild(node(
            "span", "", "WO: " + (item.work_order_no || "-")
        ));
        content.appendChild(details);

        const bottom = node("div", "nmtg-dd-v3-bottom");
        const urgency = node(
            "span", "nmtg-dd-v3-urgency",
            String(item.overdue_days || 0) + " Days Overdue"
        );
        urgency.style.color = "#b91c1c";
        bottom.appendChild(urgency);
        bottom.appendChild(node(
            "span", "nmtg-dd-v3-date",
            formatDate(item.delivery_date)
        ));
        content.appendChild(bottom);

        const state = item.dispatch_state === "PARTIAL_REVIEW_REQUIRED"
            ? "Partial Dispatch - Review Required"
            : "Dispatch Unverified - Review Required";

        const status = node("div", "", state);
        status.style.cssText =
            "font-size:11px;color:#92400e;margin-top:6px";
        content.appendChild(status);

        if (item.date_conflict) {
            const warning = node(
                "div", "", "Delivery Date Conflict - Verify"
            );
            warning.style.cssText =
                "font-size:11px;color:#b91c1c;margin-top:4px";
            content.appendChild(warning);
        }

        link.appendChild(content);
        return link;
    }

    function initialize() {
        const trigger = document.getElementById(
            "erp-sidebar-notification-btn"
        );
        const panel = document.getElementById("nmtg-dd-panel");
        const body = panel &&
            panel.querySelector(".nmtg-dd-panel-body");

        if (!trigger || !panel || !body) return;

        const title = document.getElementById("nmtg-dd-panel-title");
        if (title) title.textContent = "Notifications";

        const subtitle = panel.querySelector(
            ".nmtg-dd-panel-header p"
        );
        if (subtitle) subtitle.hidden = true;

        let sequence = 0;
        let records = [];
        let conflicts = [];
        let historicalReview = [];

        const panelHeader = panel.querySelector(
            ".nmtg-dd-panel-header"
        );
        const closeButton = document.getElementById(
            "nmtg-dd-panel-close"
        );

        const markAllButton = node(
            "button",
            "nmtg-dd-mark-all-read"
        );
        markAllButton.type = "button";
        markAllButton.title = "Mark all notifications as read";
        markAllButton.setAttribute(
            "aria-label",
            "Mark all notifications as read"
        );

        const markAllIcon = node("i", "fa fa-check-double");
        // Font Awesome 4.7 uses fa-check for this action.
        markAllIcon.className = "fa fa-check";
        markAllIcon.setAttribute("aria-hidden", "true");
        markAllButton.appendChild(markAllIcon);

        if (panelHeader && closeButton) {
            panelHeader.insertBefore(markAllButton, closeButton);
        }
        // NMTG_DD_READ_UI_V4
        let activeTab = "all";
        const badge = document.getElementById("erp-notification-count");

        function updateBadge(count) {
            if (!badge) return;
            const value = Math.max(0, Number(count) || 0);
            badge.textContent = value > 99 ? "99+" : String(value);
            badge.hidden = value === 0;
        }

        const wrapper = node("div", "nmtg-dd-v3-wrapper");

        const tabs = node("div", "nmtg-dd-v3-tabs");

        const all = node("button", "active", "All");
        all.type = "button";
        all.setAttribute("aria-pressed", "true");

        const unread = node("button", "", "Unread");
        unread.type = "button";
        unread.disabled = false;
        unread.title = "Show unread delivery notifications";

        tabs.appendChild(all);
        tabs.appendChild(unread);

        const reviewTab = node("button", "", "Review (0)");
        reviewTab.type = "button";
        reviewTab.title = "Historical overdue deliveries requiring review";
        tabs.appendChild(reviewTab);
        wrapper.appendChild(tabs);

        const searchBox = node("div", "nmtg-dd-v3-search");
        const searchIcon = node("i", "fa fa-search");
        searchIcon.setAttribute("aria-hidden", "true");
        searchBox.appendChild(searchIcon);

        const search = node("input");
        search.type = "search";
        search.placeholder = "Search SO No. / Customer Name";
        search.setAttribute(
            "aria-label", "Search delivery notifications"
        );

        searchBox.appendChild(search);
        wrapper.appendChild(searchBox);

        const count = node("div", "nmtg-dd-v3-count");
        wrapper.appendChild(count);

        const list = node("div", "nmtg-dd-v3-list");
        wrapper.appendChild(list);

        body.replaceChildren(wrapper);

        function render() {
            const q = search.value.trim().toLowerCase();

            const matches = function (item) {
                return !q || [
                    item.so_no,
                    item.customer_name
                ].some(function (value) {
                    return String(value || "")
                        .toLowerCase().includes(q);
                });
            };

            if (activeTab === "review") {
                const visibleReview = historicalReview.filter(matches);
                count.textContent = visibleReview.length +
                    " Historical Records - Dispatch Review Required";

                const fragment = document.createDocumentFragment();

                if (!visibleReview.length) {
                    fragment.appendChild(node(
                        "div", "nmtg-dd-v3-empty",
                        q ? "No historical records match your search."
                          : "No historical deliveries require review."
                    ));
                }

                visibleReview.forEach(function (item) {
                    fragment.appendChild(createHistoricalReview(item));
                });

                list.replaceChildren(fragment);
                return;
            }

            const visible = records.filter(function (item) {
                return matches(item) &&
                    (activeTab === "all" || !item.is_read);
            });
            const review = conflicts.filter(function (item) {
                return matches(item) &&
                    (activeTab === "all" || !item.is_read);
            });
            const total = visible.length + review.length;

            count.textContent = total + (
                total === 1 ? " Notification" : " Notifications"
            );

            const fragment = document.createDocumentFragment();

            if (!total) {
                fragment.appendChild(
                    node(
                        "div",
                        "nmtg-dd-v3-empty",
                        q
                            ? "No notifications match your search."
                            : "No upcoming delivery notifications."
                    )
                );
            }

            visible.forEach(function (item) {
                fragment.appendChild(
                    createNotification(item, false)
                );
            });

            if (review.length) {
                fragment.appendChild(
                    node(
                        "div",
                        "nmtg-dd-v3-section",
                        "Delivery Dates Need Verification"
                    )
                );

                review.forEach(function (item) {
                    fragment.appendChild(
                        createNotification(item, true)
                    );
                });
            }

            list.replaceChildren(fragment);
        }

        search.addEventListener("input", render);

        markAllButton.addEventListener("click", async function () {
            if (markAllButton.disabled) return;

            markAllButton.disabled = true;

            try {
                const response = await fetch(
                    "/api/dispatch-planning/notifications/mark-all-read",
                    {
                        method: "POST",
                        credentials: "same-origin",
                        headers: {
                            "Content-Type": "application/json"
                        },
                        body: "{}"
                    }
                );

                const result = await response.json();

                if (!response.ok || !result.success) {
                    throw Error(result.error || "Mark All failed");
                }

                await load();

                if (
                    window.ERP &&
                    typeof window.ERP.toast === "function"
                ) {
                    window.ERP.toast(
                        "Delivery notifications marked as read",
                        "success"
                    );
                }
            } catch (error) {
                console.error(
                    "[DD Notifications] Mark All failed:",
                    error
                );

                if (
                    window.ERP &&
                    typeof window.ERP.toast === "function"
                ) {
                    window.ERP.toast(
                        "Could not mark notifications as read",
                        "error"
                    );
                }
            } finally {
                markAllButton.disabled = false;
            }
        });

        function selectTab(value) {
            activeTab = value;
            all.classList.toggle("active", value === "all");
            unread.classList.toggle("active", value === "unread");
            reviewTab.classList.toggle("active", value === "review");
            all.setAttribute("aria-pressed", String(value === "all"));
            unread.setAttribute("aria-pressed", String(value === "unread"));
            reviewTab.setAttribute("aria-pressed", String(value === "review"));
            render();
        }

        all.addEventListener("click", function () {
            selectTab("all");
        });

        unread.addEventListener("click", function () {
            selectTab("unread");
        });

        reviewTab.addEventListener("click", function () {
            selectTab("review");
        });

        async function load() {
            const id = ++sequence;
            count.textContent = "Loading notifications...";
            list.replaceChildren();

            try {
                const response = await fetch(endpoint, {
                    credentials: "same-origin",
                    cache: "no-store"
                });

                if (!response.ok) {
                    throw Error("HTTP " + response.status);
                }

                const data = await response.json();

                if (!data.success) {
                    throw Error(
                        data.error || "Could not load notifications"
                    );
                }

                if (id !== sequence) return;

                records = Array.isArray(data.records)
                    ? data.records : [];

                conflicts = Array.isArray(data.date_conflicts)
                    ? data.date_conflicts : [];

                historicalReview = Array.isArray(data.historical_review)
                    ? data.historical_review : [];

                reviewTab.textContent =
                    "Review (" + historicalReview.length + ")";

                updateBadge(data.unread_count);

                records.sort(function (a, b) {
                    const difference =
                        Number(a.days_remaining) -
                        Number(b.days_remaining);

                    return difference ||
                        String(a.so_no || "").localeCompare(
                            String(b.so_no || "")
                        );
                });

                render();
            } catch (error) {
                if (id !== sequence) return;

                count.textContent = "Notifications unavailable";
                list.replaceChildren(
                    node("div", "nmtg-dd-v3-empty", error.message)
                );
            }
        }

        // This listener runs after the existing V1 panel
        // open/close listener on the same trigger.
        trigger.addEventListener("click", function () {
            if (!panel.hidden) {
                load();
            } else {
                ++sequence;
            }
        });

                // Initial refresh updates the badge without opening the drawer.
        load();

        const close = document.getElementById(
            "nmtg-dd-panel-close"
        );
        const overlay = document.getElementById(
            "nmtg-dd-panel-overlay"
        );

        if (close) {
            close.addEventListener("click", function () {
                ++sequence;
            });
        }

        if (overlay) {
            overlay.addEventListener("click", function () {
                ++sequence;
            });
        }

        document.addEventListener("keydown", function (event) {
            if (event.key === "Escape") ++sequence;
        });
    }

    if (document.readyState === "loading") {
        document.addEventListener("DOMContentLoaded", initialize);
    } else {
        initialize();
    }
})();