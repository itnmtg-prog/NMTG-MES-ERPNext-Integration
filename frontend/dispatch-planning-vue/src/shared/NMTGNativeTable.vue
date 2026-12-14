
<script setup>
// NMTG_AUTO_TABLE_HEIGHT_V1

import {
    ref, onMounted, onUpdated, onBeforeUnmount
} from "vue";

const props = defineProps({
    fitViewport: { type: Boolean, default: true },
    minVisibleRows: { type: Number, default: 8 }
});

const tableRoot = ref(null);

// NMTG_DP_TABLE_REFINEMENT_V1

const nativeScrollLeft = ref(false);
const nativeScrollRight = ref(false);
const nativeArrowTop = ref(0);

function syncHorizontalNavigation() {
    const root = tableRoot.value;

    const scroll = root?.querySelector(
        ":scope > .erp-grid-scroll"
    );

    if (!scroll || window.innerWidth <= 768) {
        nativeScrollLeft.value = false;
        nativeScrollRight.value = false;
        return;
    }

    nativeScrollLeft.value = scroll.scrollLeft > 2;

    nativeScrollRight.value =
        scroll.scrollWidth -
        scroll.clientWidth -
        scroll.scrollLeft > 2;

    nativeArrowTop.value =
        scroll.getBoundingClientRect().top -
        root.getBoundingClientRect().top +
        scroll.clientHeight / 2;
}

function nativeScrollBy(direction) {
    const scroll = tableRoot.value?.querySelector(
        ":scope > .erp-grid-scroll"
    );

    if (!scroll) return;

    scroll.scrollBy({
        left: direction * Math.max(
            240, scroll.clientWidth * 0.6
        ),
        behavior: "smooth"
    });
}

let frame = 0;
let observer = null;
let activeScroll = null;
let originalMaxHeight = "";
let originalPriority = "";

function restoreHeight() {
    if (!activeScroll) return;

    if (originalMaxHeight) {
        activeScroll.style.setProperty(
            "max-height",
            originalMaxHeight,
            originalPriority
        );
    } else {
        activeScroll.style.removeProperty("max-height");
    }

    activeScroll = null;
}

function adjustTableHeight() {
    const root = tableRoot.value;

    if (!root) return;

    if (!props.fitViewport || window.innerWidth <= 768) {
        restoreHeight();
        return;
    }

    const scroll = root.querySelector(
        ":scope > .erp-grid-scroll"
    );

    if (!scroll) {
        restoreHeight();
        return;
    }

    if (activeScroll !== scroll) {
        restoreHeight();

        activeScroll = scroll;
        originalMaxHeight =
            scroll.style.getPropertyValue("max-height");

        originalPriority =
            scroll.style.getPropertyPriority("max-height");
    }

    const rect = scroll.getBoundingClientRect();

    if (!rect.width) return;

    const pagers = [...root.querySelectorAll(
        ":scope > .nmtg-pagination"
    )].filter(el =>
        el.getClientRects().length &&
        getComputedStyle(el).display !== "none"
    );

    const footerHeight = pagers.reduce((sum, el) => {
        const s = getComputedStyle(el);

        return sum + el.getBoundingClientRect().height
            + (parseFloat(s.marginTop) || 0)
            + (parseFloat(s.marginBottom) || 0);
    }, 0);

    const available =
        window.innerHeight
        - Math.max(0, rect.top)
        - footerHeight
        - 12;

    // NMTG_MINIMUM_VISIBLE_ROWS_V2

    const table = scroll.querySelector("table");

    const headerHeight =
        table?.tHead?.getBoundingClientRect().height || 0;

    const totalHeight =
        table?.tFoot?.getBoundingClientRect().height || 0;

    const bodyRows = table
        ? Array.from(table.tBodies).flatMap(
            body => Array.from(body.rows)
        )
        : [];

    let rowsHeight = 0;
    let recordCount = 0;

    for (const row of bodyRows) {
        if (!row.getClientRects().length) continue;

        rowsHeight += row.getBoundingClientRect().height;

        if (!row.classList.contains("nmtg-carry-group-row"))
            recordCount++;

        if (recordCount >= props.minVisibleRows)
            break;
    }

    const scrollbarHeight = Math.max(
        14, scroll.offsetHeight - scroll.clientHeight
    );

    const minimumHeight = Math.ceil(
        headerHeight +
        rowsHeight +
        totalHeight +
        scrollbarHeight + 2
    );

    const height = Math.max(
        180,
        minimumHeight,
        Math.floor(available)
    );
    const value = height + "px";

    if (scroll.style.getPropertyValue("max-height") !== value ||
        scroll.style.getPropertyPriority("max-height") !== "important") {

        scroll.style.setProperty(
            "max-height", value, "important"
        );
    }
}

function scheduleFit() {
    if (frame) return;

    frame = requestAnimationFrame(() => {
        frame = 0;
        adjustTableHeight();
        syncHorizontalNavigation();
    });
}

onMounted(() => {
    scheduleFit();

    window.addEventListener("resize", scheduleFit);
    // Page scrolling does not resize the table.

    if (typeof ResizeObserver !== "undefined" &&
        tableRoot.value) {

        observer = new ResizeObserver(scheduleFit);
        observer.observe(tableRoot.value);

        if (tableRoot.value.parentElement)
            observer.observe(tableRoot.value.parentElement);

        for (const child of tableRoot.value.children)
            observer.observe(child);
    }
});

onUpdated(scheduleFit);

onBeforeUnmount(() => {
    if (frame) cancelAnimationFrame(frame);

    observer?.disconnect();

    window.removeEventListener("resize", scheduleFit);
    // No page scroll listener.

    restoreHeight();
});
</script>


<!-- NMTG_NATIVE_TABLE_ADAPTER_V1 -->

<template>
    <section ref="tableRoot" @scroll.capture="syncHorizontalNavigation" data-nmtg-auto-fit="true" data-nmtg-row-floor="true" class="erp-grid-scope erp-grid-card nmtg-standard-table nmtg-native-table">
        <slot />

    <button
        v-if="nativeScrollLeft"
        type="button"
        class="nmtg-native-arrow nmtg-native-left"
        :style="{ top: nativeArrowTop + 'px' }"
        aria-label="Scroll table left"
        @click="nativeScrollBy(-1)">
        <i class="pi pi-angle-left"></i>
    </button>

    <button
        v-if="nativeScrollRight"
        type="button"
        class="nmtg-native-arrow nmtg-native-right"
        :style="{ top: nativeArrowTop + 'px' }"
        aria-label="Scroll table right"
        @click="nativeScrollBy(1)">
        <i class="pi pi-angle-right"></i>
    </button>
    </section>
</template>
