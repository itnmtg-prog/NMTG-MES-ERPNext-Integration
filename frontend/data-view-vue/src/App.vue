<script setup>

// NMTG_DATAVIEW_VENDOR_SELECT_V2
import { nextTick as nmtgVendorNextTick } from "vue";


import {
    computed,
    onBeforeUnmount,
    onMounted,
    ref,
    watch
} from "vue";

import Button from "primevue/button";
import Dialog from "primevue/dialog";
import NMTGStandardTable from "../../shared/NMTGStandardTable.vue";
import InputText from "primevue/inputtext";
import Message from "primevue/message";
import ProgressSpinner from "primevue/progressspinner";
import Select from "primevue/select";
import Skeleton from "primevue/skeleton";
import Tag from "primevue/tag";


/* =========================================================
   BOOTSTRAP
========================================================= */

const bootstrap =
    window.NMTG_DATA_VIEW || {};

const previousGlobalLoadData =
    window.loadData;


/* =========================================================
   BASIC STATE
========================================================= */

const activeTab = ref("ppc");
const jcView = ref("active");

const loading = ref(false);
const errorMessage = ref("");

const rows = ref([]);
const total = ref(0);

const page = ref(1);
const perPage = ref(50);

const search = ref("");
const sortCol = ref("");
const sortOrder = ref("desc");

const autoOnly = ref(false);

watch(autoOnly, () => { page.value = 1; loadPpcData(); });

let searchTimer = null;
let requestSequence = 0;


/* =========================================================
   SERVER OPTIONS
========================================================= */

const wipOptions = ref([]);
const statusOptions = ref([]);
const supervisorOptions = ref([]);
const woOptions = ref([]);

const canSeePriority = ref(false);
const canSeeRmStatus = ref(false);


/* =========================================================
   GLOBAL SIDEBAR DATE
========================================================= */

const sidebarDate = ref(
    localStorage.getItem(
        "jms_filter_date"
    ) || ""
);


/* =========================================================
   NORMAL DATA VIEW COLUMNS
   SAME FAMILIAR ORDER AS EXISTING PAGE
========================================================= */

const NORMAL_COLUMNS = [
    {
        key: "is_priority",
        label: "Urgent",
        width: 74,
        center: true
    },
    {
        key: "job_card_no",
        label: "JC No",
        width: 132
    },
    {
        key: "wip_status",
        label: "WIP Status",
        width: 170
    },
    {
        key: "wip_stage_days",
        label: "Days in Stage",
        width: 112,
        center: true
    },
    {
        key: "remarks",
        label: "Remarks",
        width: 230
    },
    {
        key: "vendor_name",
        label: "Subcontractor",
        width: 175
    },
    {
        key: "so_no",
        label: "SO No",
        width: 125
    },
    {
        key: "customer_name",
        label: "Customer Name",
        width: 215
    },
    {
        key: "parent_code",
        label: "Parent Code",
        width: 145
    },
    {
        key: "child_code",
        label: "Child Code",
        width: 145
    },
    {
        key: "work_order_no",
        label: "WO No",
        width: 130
    },
    {
        key: "item_name",
        label: "Item Name",
        width: 260
    },
    {
        key: "material",
        label: "Material",
        width: 205
    },
    {
        key: "cut_size",
        label: "Cutting Size",
        width: 120
    },
    {
        key: "so_qty",
        label: "SO Qty",
        width: 90,
        center: true
    },
    {
        key: "actual_qty",
        label: "Actual Qty",
        width: 94,
        center: true
    },
    {
        key: "total_days",
        label: "Total Days",
        width: 94,
        center: true
    },
    {
        key: "remaining_days",
        label: "Remaining Days",
        width: 118,
        center: true
    },
    {
        key: "days_overdue",
        label: "Days Overdue",
        width: 108,
        center: true
    },
    {
        key: "final_status",
        label: "Status",
        width: 115
    },
    {
        key: "delivery_date",
        label: "Delivery Date",
        width: 128
    },
    {
        key: "so_date",
        label: "SO Date",
        width: 118
    },
    {
        key: "last_audit",
        label: "Last Updated",
        width: 330,
        noSort: true
    }
];


const DISPATCH_COLUMNS = [
    {
        key: "job_card_no",
        label: "JC No",
        width: 135
    },
    {
        key: "wip_status",
        label: "WIP Status",
        width: 175
    },
    {
        key: "so_no",
        label: "SO No",
        width: 130
    },
    {
        key: "customer_name",
        label: "Customer Name",
        width: 230
    },
    {
        key: "delivery_date",
        label: "Delivery Date",
        width: 135
    },
    {
        key: "remaining_days",
        label: "Remaining Days",
        width: 125,
        center: true
    },
    {
        key: "item_name",
        label: "Item Name",
        width: 280
    }
];


const FILTERABLE_COLUMNS =
    new Set([
        "is_priority",
        "job_card_no",
        "so_no",
        "customer_name",
        "parent_code",
        "child_code",
        "work_order_no",
        "item_name",
        "material",
        "cut_size",
        "so_qty",
        "actual_qty",
        "wip_status",
        "remarks",
        "vendor_name",
        "wip_stage_days",
        "total_days",
        "remaining_days",
        "days_overdue",
        "final_status",
        "delivery_date",
        "so_date",
        "last_audit"
    ]);


/* =========================================================
   DISPATCH MODE
========================================================= */

const dispatchMode =
    computed(() => {

        const role =
            String(
                bootstrap.role || ""
            )
                .trim()
                .toLowerCase();

        return Boolean(
            bootstrap.dispatchAccess ||
            bootstrap.isDispatch ||
            bootstrap.is_dispatch ||
            role === "dispatch"
        );

    });


const baseColumns =
    computed(() => {

        const source =
            dispatchMode.value
                ? DISPATCH_COLUMNS
                : NORMAL_COLUMNS;

        return source.filter(
            column => (
                column.key !== "is_priority" ||
                canSeePriority.value
            )
        );

    });


/* =========================================================
   COLUMN VISIBILITY
========================================================= */

const columnStorageKey =
    `jms_page5_vue_hidden_columns_v2_${
        bootstrap.currentUser ||
        bootstrap.username ||
        bootstrap.role ||
        "default"
    }`;


function readHiddenColumns() {

    try {

        const value =
            JSON.parse(
                localStorage.getItem(
                    columnStorageKey
                ) || "{}"
            );

        if (
            value &&
            typeof value === "object"
        ) {
            return value;
        }

    }
    catch (error) {

        console.warn(
            "Could not read Data View column settings",
            error
        );

    }

    return {};
}


const hiddenColumns =
    ref(
        readHiddenColumns()
    );


const columnDraft =
    ref({});


const visibleColumns =
    computed(() => {

        const visible =
            baseColumns.value.filter(
                column =>
                    !hiddenColumns.value[
                        column.key
                    ]
            );

        return visible.length
            ? visible
            : baseColumns.value;

    });


function saveHiddenColumns() {

    localStorage.setItem(
        columnStorageKey,
        JSON.stringify(
            hiddenColumns.value
        )
    );
}


/* =========================================================
   COLUMN CHOOSER
========================================================= */

const columnsOpen = ref(false);

const columnsPosition =
    ref({
        top: 0,
        left: 0
    });


function openColumns(event) {

    if (columnsOpen.value) {

        columnsOpen.value = false;
        return;

    }

    closeHeaderFilter();

    columnDraft.value = {
        ...hiddenColumns.value
    };

    const rect =
        event.currentTarget
            .getBoundingClientRect();

    const width = 280;

    columnsPosition.value = {
        top:
            Math.min(
                rect.bottom + 6,
                window.innerHeight - 390
            ),

        left:
            Math.max(
                12,
                Math.min(
                    rect.right - width,
                    window.innerWidth -
                        width -
                        12
                )
            )
    };

    columnsOpen.value = true;
}


function draftColumnVisible(key) {

    return !columnDraft.value[key];
}


function toggleDraftColumn(
    key,
    checked
) {

    const next = {
        ...columnDraft.value
    };

    if (checked) {

        delete next[key];

    }
    else {

        next[key] = true;

    }

    columnDraft.value = next;
}


function applyColumns() {

    const visibleCount =
        baseColumns.value.filter(
            column =>
                !columnDraft.value[
                    column.key
                ]
        ).length;

    if (!visibleCount) {
        return;
    }

    hiddenColumns.value = {
        ...columnDraft.value
    };

    saveHiddenColumns();

    columnsOpen.value = false;
}


function showAllColumns() {

    columnDraft.value = {};
}


function closeColumns() {

    columnsOpen.value = false;
}


/* =========================================================
   ADVANCED FILTER PANEL
========================================================= */

const filterOpen = ref(false);


const filters =
    ref({
        wip: "",
        status: "",
        delivery_from: "",
        delivery_to: "",
        overdue: "",
        subcontracting: "",
        supervisor_user_id: "",
        urgent_only: ""
    });


const overdueOptions = [
    {
        label: "All Delivery Status",
        value: ""
    },
    {
        label: "Overdue Only",
        value: "yes"
    },
    {
        label: "Critical (>7 Days)",
        value: "critical"
    }
];


const subcontractOptions = [
    {
        label: "All",
        value: ""
    },
    {
        label: "Subcontract Only",
        value: "yes"
    },
    {
        label: "Non-Subcontract",
        value: "no"
    }
];


const urgentOptions = [
    {
        label: "All Priority",
        value: ""
    },
    {
        label: "Urgent Only",
        value: "yes"
    }
];


const supervisorSelectOptions =
    computed(() => {

        return [
            {
                label: "All Supervisors",
                value: ""
            },

            ...supervisorOptions.value.map(
                row => ({
                    label:
                        row.username ||
                        row.full_name ||
                        `User ${row.id}`,

                    value:
                        String(
                            row.id
                        )
                })
            )
        ];

    });


const advancedFilterCount =
    computed(() => {

        return Object.values(
            filters.value
        ).filter(Boolean).length;

    });


function toggleFilters() {

    filterOpen.value =
        !filterOpen.value;
}


function applyAdvancedFilters() {

    page.value = 1;

    loadPpcData();
}


function clearAdvancedFilters() {

    filters.value = {
        wip: "",
        status: "",
        delivery_from: "",
        delivery_to: "",
        overdue: "",
        subcontracting: "",
        supervisor_user_id: "",
        urgent_only: ""
    };

    page.value = 1;

    loadPpcData();
}


/* =========================================================
   EXCEL-LIKE HEADER FILTERS
========================================================= */

const excelFilters = ref({});

const filterOptionsCache =
    ref({});


const headerFilter =
    ref({
        open: false,
        key: "",
        label: "",
        top: 0,
        left: 0,
        loading: false,
        search: "",
        options: [],
        draft: [],
        message: ""
    });


const excelFilterCount =
    computed(() => {

        return Object.values(
            excelFilters.value
        ).filter(
            values =>
                Array.isArray(values) &&
                values.length
        ).length;

    });


const totalFilterCount =
    computed(() =>
        advancedFilterCount.value +
        excelFilterCount.value
    );


function isFilterable(key) {

    return FILTERABLE_COLUMNS.has(
        key
    );
}


function isExcelFilterActive(key) {

    return (
        Array.isArray(
            excelFilters.value[key]
        ) &&
        excelFilters.value[key].length > 0
    );
}


async function fetchHeaderFilterOptions(
    key
) {

    if (
        Array.isArray(
            filterOptionsCache.value[key]
        )
    ) {

        return filterOptionsCache
            .value[key];
    }


    const params =
        new URLSearchParams({
            column: key
        });


    if (search.value.trim()) {

        params.set(
            "search",
            search.value.trim()
        );

    }


    const data =
        await apiJson(
            "/api/data/job_cards/filter_options?" +
            params.toString()
        );


    const values =
        Array.isArray(data.values)
            ? data.values.map(
                value =>
                    String(
                        value ?? ""
                    )
            )
            : [];


    filterOptionsCache.value = {
        ...filterOptionsCache.value,

        [key]:
            values
    };


    return values;
}


async function openHeaderFilter(
    event,
    column
) {

    event.preventDefault();
    event.stopPropagation();

    columnsOpen.value = false;


    if (
        headerFilter.value.open &&
        headerFilter.value.key ===
            column.key
    ) {

        closeHeaderFilter();

        return;
    }


    const rect =
        event.currentTarget
            .getBoundingClientRect();


    const width = 300;


    headerFilter.value = {
        open: true,

        key:
            column.key,

        label:
            column.label,

        top:
            Math.min(
                rect.bottom + 6,
                window.innerHeight - 470
            ),

        left:
            Math.max(
                12,
                Math.min(
                    rect.left,
                    window.innerWidth -
                        width -
                        12
                )
            ),

        loading: true,

        search: "",

        options: [],

        draft: [],

        message: ""
    };


    try {

        const options =
            await fetchHeaderFilterOptions(
                column.key
            );


        const active =
            excelFilters.value[
                column.key
            ];


        headerFilter.value.options =
            options;


        headerFilter.value.draft =
            Array.isArray(active) &&
            active.length
                ? [...active]
                : [...options];

    }
    catch (error) {

        headerFilter.value.message =
            error.message ||
            "Unable to load filter values.";

    }
    finally {

        headerFilter.value.loading =
            false;

    }
}


const visibleHeaderFilterOptions =
    computed(() => {

        const query =
            String(
                headerFilter.value.search ||
                ""
            )
                .trim()
                .toLowerCase();


        if (!query) {

            return headerFilter
                .value.options;

        }


        return headerFilter
            .value.options.filter(
                value => {

                    const label =
                        value === ""
                            ? "(Blanks)"
                            : value;

                    return label
                        .toLowerCase()
                        .includes(query);
                }
            );

    });


function toggleHeaderFilterValue(
    value,
    checked
) {

    const stringValue =
        String(
            value ?? ""
        );


    const set =
        new Set(
            headerFilter.value.draft
                .map(String)
        );


    if (checked) {

        set.add(
            stringValue
        );

    }
    else {

        set.delete(
            stringValue
        );

    }


    headerFilter.value.draft =
        [...set];


    headerFilter.value.message = "";
}


function selectAllHeaderValues() {

    headerFilter.value.draft = [
        ...headerFilter.value.options
    ];

    headerFilter.value.message = "";
}


function clearHeaderValuesDraft() {

    headerFilter.value.draft = [];
}


function applyHeaderFilter() {

    const key =
        headerFilter.value.key;


    if (!key) {
        return;
    }


    const draft =
        Array.from(
            new Set(
                headerFilter.value.draft
                    .map(String)
            )
        );


    if (!draft.length) {

        headerFilter.value.message =
            "Select at least one value, or use Clear Filter.";

        return;
    }


    const allOptions =
        headerFilter.value.options
            .map(String);


    const allSelected =
        draft.length ===
            allOptions.length &&
        allOptions.every(
            value =>
                draft.includes(value)
        );


    const next = {
        ...excelFilters.value
    };


    if (allSelected) {

        delete next[key];

    }
    else {

        next[key] =
            draft;

    }


    excelFilters.value = next;

    page.value = 1;

    closeHeaderFilter();

    loadPpcData();
}


function clearCurrentHeaderFilter() {

    const key =
        headerFilter.value.key;


    const next = {
        ...excelFilters.value
    };


    delete next[key];

    excelFilters.value = next;

    page.value = 1;

    closeHeaderFilter();

    loadPpcData();
}


function clearAllHeaderFilters() {

    excelFilters.value = {};

    page.value = 1;

    closeHeaderFilter();

    loadPpcData();
}


function closeHeaderFilter() {

    headerFilter.value.open =
        false;
}


/* =========================================================
   API
========================================================= */

async function apiJson(
    url,
    options = {}
) {

    const response =
        await fetch(
            url,
            {
                credentials:
                    "same-origin",

                ...options
            }
        );


    let data = null;


    try {

        data =
            await response.json();

    }
    catch {

        throw new Error(
            "Invalid server response."
        );

    }


    if (
        !response.ok ||
        data.success === false
    ) {

        throw new Error(
            data.error ||
            `Request failed (${response.status})`
        );

    }


    return data;
}


/* =========================================================
   PPC QUERY
========================================================= */

function buildPpcParams({
    exportAll = false
} = {}) {

    const params =
        new URLSearchParams();


    if (search.value.trim()) {

        params.set(
            "search",
            search.value.trim()
        );

    }


    params.set(
        "page",
        exportAll
            ? "1"
            : String(page.value)
    );


    params.set(
        "per_page",
        exportAll
            ? "99999"
            : String(perPage.value)
    );


    if (sortCol.value) {

        params.set(
            "sort",
            sortCol.value
        );

        params.set(
            "order",
            sortOrder.value
        );

    }


    const filterDate =
        localStorage.getItem(
            "jms_filter_date"
        ) || "";


    sidebarDate.value =
        filterDate;


    if (filterDate) {

        params.set(
            "filter_date",
            filterDate
        );

    }


    const simpleFilters = [
        "wip",
        "status",
        "delivery_from",
        "delivery_to",
        "overdue",
        "subcontracting",
        "supervisor_user_id",
        "urgent_only"
    ];


    simpleFilters.forEach(
        key => {

            const value =
                filters.value[key];

            if (value) {

                params.set(
                    key,
                    value
                );

            }

        }
    );


    /*
     * Preserve the same dependency enrichment
     * requested by the existing Data View.
     */
    params.set(
        "include_dependencies",
        "1"
    );

    if (autoOnly.value) {
        params.set("auto_oee_only", "1");
    }

    params.set("jc_view", jcView.value);


    Object.entries(
        excelFilters.value
    ).forEach(
        ([
            columnKey,
            selectedValues
        ]) => {

            if (
                !Array.isArray(
                    selectedValues
                ) ||
                !selectedValues.length
            ) {
                return;
            }


            selectedValues.forEach(
                value => {

                    params.append(
                        `xf_${columnKey}`,
                        value === ""
                            ? "__BLANK__"
                            : value
                    );

                }
            );

        }
    );


    return params;
}


/* =========================================================
   LOAD PPC DATA
========================================================= */

async function loadPpcData() {

    const currentRequest =
        ++requestSequence;


    loading.value = true;

    errorMessage.value = "";


    try {

        const data =
            await apiJson(
                "/api/data/job_cards?" +
                buildPpcParams()
                    .toString()
            );


        if (
            currentRequest !==
            requestSequence
        ) {

            return;
        }


        rows.value =
            Array.isArray(data.data)
                ? data.data
                : [];


        total.value =
            Number(
                data.total || 0
            );


        if (
            Number(data.page)
        ) {

            page.value =
                Number(data.page);

        }


        if (
            Number(data.per_page)
        ) {

            perPage.value =
                Number(
                    data.per_page
                );

        }


        if (
            Array.isArray(
                data.wip_options
            )
        ) {

            wipOptions.value =
                data.wip_options;

        }


        if (
            Array.isArray(
                data.status_options
            )
        ) {

            statusOptions.value =
                data.status_options;

        }


        if (
            Array.isArray(
                data.supervisor_options
            )
        ) {

            supervisorOptions.value =
                data.supervisor_options;

        }


        if (
            Array.isArray(
                data.wo_options
            )
        ) {

            woOptions.value =
                data.wo_options;

        }


        canSeePriority.value =
            Boolean(
                data.can_see_priority_column
            );


        canSeeRmStatus.value =
            Boolean(
                data.can_see_rm_status
            );

    }
    catch (error) {

        console.error(error);

        errorMessage.value =
            error.message ||
            "Unable to load Data View.";

        rows.value = [];

        total.value = 0;

    }
    finally {

        if (
            currentRequest ===
            requestSequence
        ) {

            loading.value =
                false;

        }

    }
}


/* =========================================================
   SEARCH
========================================================= */

watch(
    search,
    () => {

        clearTimeout(
            searchTimer
        );


        searchTimer =
            setTimeout(
                () => {

                    filterOptionsCache.value = {};

                    page.value = 1;

                    loadPpcData();

                },
                350
            );

    }
);


function clearSearch() {

    search.value = "";
}


/* =========================================================
   SORTING
========================================================= */

function sortBy(column) {

    if (column.noSort) {
        return;
    }


    if (
        sortCol.value ===
        column.key
    ) {

        sortOrder.value =
            sortOrder.value === "asc"
                ? "desc"
                : "asc";

    }
    else {

        sortCol.value =
            column.key;

        sortOrder.value =
            "asc";

    }


    page.value = 1;

    loadPpcData();
}


function sortIcon(column) {

    if (
        sortCol.value !==
        column.key
    ) {

        return "pi pi-sort-alt";

    }


    return (
        sortOrder.value === "asc"
            ? "pi pi-sort-amount-up"
            : "pi pi-sort-amount-down"
    );
}


/* =========================================================
   PAGINATION
========================================================= */

const totalPages =
    computed(() => {

        return Math.max(
            1,
            Math.ceil(
                Number(total.value || 0) /
                Number(perPage.value || 50)
            )
        );

    });


const firstRecord =
    computed(() => {

        if (!total.value) {
            return 0;
        }

        return (
            (page.value - 1) *
            perPage.value +
            1
        );

    });


const lastRecord =
    computed(() => {

        return Math.min(
            page.value *
                perPage.value,
            total.value
        );

    });


const perPageOptions = [
    25,
    50,
    100
];


function previousPage() {

    if (page.value <= 1) {
        return;
    }

    page.value -= 1;

    loadPpcData();
}


function nextPage() {

    if (
        page.value >=
        totalPages.value
    ) {
        return;
    }

    page.value += 1;

    loadPpcData();
}


function changePerPage() {

    page.value = 1;

    loadPpcData();
}


/* =========================================================
   FORMATTERS
========================================================= */

function text(value) {

    if (
        value === null ||
        value === undefined ||
        String(value).trim() === ""
    ) {
        return "—";
    }

    return String(value);
}


function formatDate(value) {

    if (!value) {
        return "—";
    }


    const raw =
        String(value).trim();


    const match =
        raw.match(
            /^(\d{4})-(\d{2})-(\d{2})/
        );


    if (!match) {
        return raw;
    }


    const date =
        new Date(
            Number(match[1]),
            Number(match[2]) - 1,
            Number(match[3])
        );


    return date.toLocaleDateString(
        "en-IN",
        {
            day: "2-digit",
            month: "short",
            year: "numeric"
        }
    );
}


function displayValue(
    row,
    column
) {

    const value =
        row?.[column.key];


    if (
        column.key ===
            "delivery_date" ||
        column.key ===
            "so_date"
    ) {

        return formatDate(
            value
        );

    }


    return text(
        value
    );
}


function statusSeverity(value) {

    const normalized =
        String(
            value || ""
        )
            .trim()
            .toLowerCase();


    if (
        normalized === "completed" ||
        normalized === "store"
    ) {
        return "success";
    }


    if (
        normalized === "partial"
    ) {
        return "warn";
    }


    return "secondary";
}


// NMTG_WIP_BUSINESS_COLORS_V1

function wipFlag(value) {
    return value === true ||
           value === 1 ||
           value === "1";
}

function wipClass(value, row = null) {
    const normalized = String(value || "")
        .trim().toLowerCase();

    // Preserve original subcontract priority.
    if (wipFlag(row?.is_subcontract))
        return "subcontract";

    // Use existing purchase shortage calculation.
    if (normalized === "raw material" &&
        wipFlag(row?.purchase_shortage_zero))
        return "rm-covered";

    if (["store", "complete", "completed"].includes(normalized))
        return "complete";

    // NMTG_WIP_COLOR_DISPATCH_MOBILE_V1 - quality uses normal WIP color

    if (normalized.includes("raw material"))
        return "raw";

    return "active";
}

function wipColorTitle(row) {
    const cls = wipClass(row?.wip_status, row);

    if (cls === "rm-covered")
        return "Purchase shortage is zero";

    if (cls === "subcontract")
        return row?.vendor_name
            ? "Subcontracting: " + row.vendor_name
            : "Subcontracting process";

    return String(row?.wip_status || "");
}


function rowClass(row) {

    return {
        "dvv-row-urgent":
            Boolean(
                Number(
                    row?.is_priority || 0
                )
            ),

        "dvv-row-overdue":
            !Number(
                row?.is_priority || 0
            ) &&
            Number(
                row?.days_overdue || 0
            ) > 0
    };
}


function cellClass(
    row,
    column
) {

    return {
        "dvv-cell-center":
            Boolean(
                column.center
            ),

        "dvv-cell-overdue":
            column.key ===
                "days_overdue" &&
            Number(
                row?.days_overdue || 0
            ) > 0,

        "dvv-cell-warning":
            column.key ===
                "remaining_days" &&
            Number(
                row?.remaining_days
            ) >= 0 &&
            Number(
                row?.remaining_days
            ) <= 7,

        "dvv-cell-negative":
            column.key ===
                "remaining_days" &&
            Number(
                row?.remaining_days
            ) < 0
    };
}


/* =========================================================
   RIGHT DRAWER
========================================================= */

const sideOpen = ref(false);
const sideMode = ref("");
const sideRow = ref(null);

const stageLoading = ref(false);
const stagePayload = ref(null);
const stageItem = ref(null);


function openDetail(row) {

    sideMode.value = "detail";

    sideRow.value = row;

    stagePayload.value = null;

    stageItem.value = null;

    sideOpen.value = true;
}




// NMTG_NATIVE_JOB_CARD_EDIT_V1

const nmtgEditOriginal = ref(null);
const nmtgEditForm = ref({});
const nmtgEditReason = ref("");
const nmtgEditBusy = ref(false);
const nmtgEditError = ref("");

const nmtgEditFields = [
    { key: "job_card_no", label: "JC No" },
    { key: "so_no", label: "SO No" },
    { key: "customer_name", label: "Customer" },
    { key: "work_order_no", label: "WO No" },
    { key: "parent_code", label: "Parent Code" },
    { key: "child_code", label: "Child Code" },
    { key: "item_name", label: "Item Name", wide: true },
    { key: "material", label: "Material", wide: true },
    { key: "so_qty", label: "SO Qty", numeric: true },
    { key: "actual_qty", label: "Actual Qty", numeric: true }
];

// ========================================
// EXISTING USER PERMISSIONS
// ========================================

function nmtgEditRole() {
    return String(bootstrap.role || "")
        .trim().toLowerCase();
}

function nmtgEditPrivileged() {
    return nmtgEditRole() === "admin" ||
        bootstrap.canDeleteJobCard === true;
}

function nmtgEditDispatch() {
    return nmtgEditRole() === "admin" ||
        (
            nmtgEditRole() === "supervisor" &&
            bootstrap.dispatchAccess === true
        );
}

function nmtgEditAssignedFields(row) {
    return Array.isArray(row?.page5_editable_fields)
        ? row.page5_editable_fields
        : [];
}

function nmtgEditDispatchOnly(row) {
    return nmtgEditRole() === "supervisor" &&
        !nmtgEditPrivileged() &&
        nmtgEditDispatch() &&
        nmtgEditAssignedFields(row).length === 0;
}

function nmtgEditCan(key, row = nmtgEditOriginal.value) {

    if (!row) return false;

    const role = nmtgEditRole();

    if (role === "plant_head") {
        return key === "remarks";
    }

    if (key === "delivery_date") {
        return nmtgEditDispatch();
    }

    if (nmtgEditDispatchOnly(row)) {
        return false;
    }

    if (nmtgEditPrivileged()) {
        return true;
    }

    if (role !== "supervisor") {
        return false;
    }

    if (
        key === "remarks" &&
        !wipFlag(row.can_edit_current_process)
    ) {
        return false;
    }

    return nmtgEditAssignedFields(row).includes(key);
}

function nmtgEditCanVendor(
    row = nmtgEditOriginal.value
) {
    return nmtgEditCan("vendor_name", row) ||
        nmtgEditCan("subcontractor_name", row);
}

function nmtgCanOpenEdit(row) {

    if (!row) return false;

    return nmtgEditFields.some(
        field => nmtgEditCan(field.key, row)
    ) ||
        nmtgEditCan("remarks", row) ||
        nmtgEditCan("delivery_date", row) ||
        nmtgEditCanVendor(row);
}

// ========================================
// FORM INITIALIZATION
// ========================================

function nmtgEditString(value) {
    return String(value ?? "").trim();
}

function nmtgEditDate(value) {
    const text = nmtgEditString(value);

    return /^\d{4}-\d{2}-\d{2}/.test(text)
        ? text.slice(0, 10)
        : text;
}

function nmtgEditInitial(row) {

    const form = {};

    for (const field of nmtgEditFields) {
        form[field.key] =
            nmtgEditString(row[field.key]);
    }

    form.remarks =
        nmtgEditString(row.remarks);

    form.delivery_date =
        nmtgEditDate(row.delivery_date);

    form.vendor_name =
        nmtgEditString(row.vendor_name);

    form.is_subcontract =
        wipFlag(row.is_subcontract) ||
        Boolean(form.vendor_name);

    return form;
}

function nmtgInitializeEdit(row) {

    nmtgEditOriginal.value = { ...row };

    nmtgEditForm.value =
        nmtgEditInitial(row);

    nmtgEditReason.value = "";
    nmtgEditError.value = "";
}

const nmtgEditVisibleFields = computed(() => {

    if (
        nmtgEditDispatchOnly(
            nmtgEditOriginal.value
        )
    ) {
        return nmtgEditFields.filter(
            field => [
                "so_no",
                "customer_name"
            ].includes(field.key)
        );
    }

    return nmtgEditFields;
});

// ========================================
// CHANGED FIELDS ONLY
// ========================================

const nmtgEditChanges = computed(() => {

    const row = nmtgEditOriginal.value;

    if (!row) return {};

    const before = nmtgEditInitial(row);
    const form = nmtgEditForm.value;
    const changes = {};

    for (const key of [
        ...nmtgEditFields.map(field => field.key),
        "remarks",
        "delivery_date"
    ]) {

        if (!nmtgEditCan(key, row)) {
            continue;
        }

        const value =
            nmtgEditString(form[key]);

        if (value === before[key]) {
            continue;
        }

        const apiKey = key === "job_card_no"
            ? "new_job_card_no"
            : key;

        changes[apiKey] = value;
    }

    if (nmtgEditCanVendor(row)) {

        const enabled =
            Boolean(form.is_subcontract);

        const vendor = enabled
            ? nmtgEditString(form.vendor_name)
            : "";

        if (
            enabled !== before.is_subcontract ||
            vendor !== before.vendor_name
        ) {
            changes.is_subcontract =
                enabled ? 1 : 0;

            changes.vendor_name = vendor;
        }
    }

    return changes;
});

const nmtgEditDateChanged = computed(() =>
    Object.hasOwn(
        nmtgEditChanges.value,
        "delivery_date"
    )
);

const nmtgEditHasChanges = computed(() =>
    Object.keys(nmtgEditChanges.value).length > 0
);

// ========================================
// NATIVE SAVE
// ========================================

async function nmtgSaveJobCard() {

    const row = nmtgEditOriginal.value;

    if (
        nmtgEditBusy.value ||
        !row ||
        !nmtgCanOpenEdit(row)
    ) {
        return;
    }

    nmtgEditError.value = "";

    const changes = {
        ...nmtgEditChanges.value
    };

    if (!Object.keys(changes).length) {
        nmtgEditError.value =
            "No changes to save.";
        return;
    }

    if (
        !row.job_card_no ||
        (!row.item_id && !row.item_name)
    ) {
        nmtgEditError.value =
            "Record identifier is missing.";
        return;
    }

    if (
        Object.hasOwn(
            changes,
            "new_job_card_no"
        ) &&
        !changes.new_job_card_no
    ) {
        nmtgEditError.value =
            "Job Card No is required.";
        return;
    }

    for (const key of [
        "so_qty",
        "actual_qty"
    ]) {

        if (!Object.hasOwn(changes, key)) {
            continue;
        }

        const raw = changes[key];

        if (
            raw !== "" &&
            (
                !Number.isFinite(Number(raw)) ||
                Number(raw) < 0
            )
        ) {
            nmtgEditError.value =
                "Enter a valid non-negative quantity.";
            return;
        }
    }

    

    if (
        changes.is_subcontract === 1 &&
        changes.vendor_name &&
        (
            editVendorLoading.value ||
            editVendorError.value ||
            !editVendorOptions.value.includes(
                changes.vendor_name
            )
        )
    ) {
        nmtgEditError.value =
            "Select an active subcontractor from the dropdown.";
        return;
    }

    if (
        changes.is_subcontract === 1 &&
        !changes.vendor_name
    ) {
        nmtgEditError.value =
            "Please enter vendor name for subcontracting.";
        return;
    }

    if (
        Object.hasOwn(
            changes,
            "delivery_date"
        )
    ) {

        if (
            !/^\d{4}-\d{2}-\d{2}$/.test(
                changes.delivery_date
            )
        ) {
            nmtgEditError.value =
                "Enter a valid delivery date.";
            return;
        }

        const reason =
            nmtgEditReason.value.trim();

        if (!reason) {
            nmtgEditError.value =
                "Delivery date change reason is required.";
            return;
        }

        changes.dd_change_reason = reason;
    }

    const payload = {
        job_card_no: row.job_card_no,
        item_id: row.item_id || null,
        original_item_name: row.item_name,
        process_name: row.wip_status || "",
        ...changes
    };

    nmtgEditBusy.value = true;

    let result;

    try {

        const response = await fetch(
            "/api/job_card/update_fields",
            {
                method: "POST",
                credentials: "same-origin",
                headers: {
                    "Content-Type": "application/json"
                },
                body: JSON.stringify(payload)
            }
        );

        result = await response.json();

        if (!response.ok || !result.success) {
            throw new Error(
                result.error || "Update failed"
            );
        }

    } catch (error) {

        nmtgEditError.value =
            error.message ||
            "Unable to update Job Card";

        return;

    } finally {

        nmtgEditBusy.value = false;
    }

    closeSidePanel();

    stageToast(
        result.message ||
        "Job Card updated successfully.",
        "success"
    );

    try {

        await loadPpcData();

    } catch {

        stageToast(
            "Record saved. Refresh Data View.",
            "warn"
        );
    }
}


function openEditPreview(row) {

    if (
        nmtgEditBusy.value ||
        !nmtgCanOpenEdit(row)
    ) {
        return;
    }

    nmtgInitializeEdit(row);


    sideMode.value = "edit";

    sideRow.value = row;

    stagePayload.value = null;

    stageItem.value = null;

    sideOpen.value = true;
}


function openPriorityPreview(row) {

    sideMode.value = "priority";

    sideRow.value = row;

    stagePayload.value = null;

    stageItem.value = null;

    sideOpen.value = true;
}


window.JMS_STAGE_CHANGED = function () { loadPpcData(); };

// DVV_STAGE_FORM_V1
const stageSaving = ref(false);
const stageConfirm = ref(false);
const stageForm = ref({ actual: "", remark: "", rm: "", sub: false, vendor: "" });

const stagePlanned = computed(() => {
  const it = stageItem.value || {};
  const jc = Number(it.job_card_qty);
  if (isFinite(jc) && jc > 0) { return jc; }
  const so = Number(it.so_qty);
  if (isFinite(so) && so > 0) { return so; }
  return null;
});

const stageIsRm = computed(() =>
  String(previewNextProcess.value || "").trim().toLowerCase() === "raw material"
);



// NMTG_DATAVIEW_SUBCONTRACT_CUTSIZE_V1

const nmtgStageVendors = ref([]);

const nmtgStageVendorLoading = ref(false);
const nmtgStageVendorError = ref("");

let nmtgStageVendorRequest = 0;

function nmtgStageNormalize(value) {
    return String(value ?? "").trim().toLowerCase();
}

// Match the next process using the existing saved timeline.

const nmtgStageLeadDays = computed(() => {

    const next = nmtgStageNormalize(
        previewNextProcess.value
    );

    if (!next) return null;

    const timeline = stageItem.value?.process_timeline;

    if (!Array.isArray(timeline))
        return null;

    const row = timeline.find(item =>
        nmtgStageNormalize(item.process_name) === next
    );

    const days = Number(row?.lead_days);

    return Number.isInteger(days) && days > 0
        ? days
        : null;
});

// Same calendar-day calculation as original Data View.

const stageExpected = computed(() => {

    const days = nmtgStageLeadDays.value;

    if (days === null)
        return "";

    const date = new Date();

    date.setDate(date.getDate() + days);

    return date.toLocaleDateString("en-IN", {
        day: "2-digit",
        month: "short",
        year: "numeric"
    });
});

async function nmtgLoadStageVendors() {

    const requestId = ++nmtgStageVendorRequest;

    nmtgStageVendorLoading.value = true;
    nmtgStageVendorError.value = "";
    nmtgStageVendors.value = [];

    stageForm.value.vendor = "";
    stageConfirm.value = false;

    try {

        const response = await fetch(
            "/api/subcontractors",
            {
                credentials: "same-origin",
                cache: "no-store"
            }
        );

        const data = await response.json();

        if (!response.ok || !data.success) {
            throw new Error(
                data.error || "Unable to load subcontractors"
            );
        }

        if (requestId !== nmtgStageVendorRequest)
            return;

        const records = data.subcontractors;

        if (!Array.isArray(records))
            throw new Error("Invalid subcontractor master response");

        nmtgStageVendors.value = [
            ...new Set(
                records
                    .map(row =>
                        String(
                            row.subcontractor_name ?? ""
                        ).trim()
                    )
                    .filter(Boolean)
            )
        ].sort((a, b) => a.localeCompare(b));

        if (!nmtgStageVendors.value.length) {
            nmtgStageVendorError.value =
                "No active subcontractors found.";
        }

    } catch (error) {

        if (requestId === nmtgStageVendorRequest) {
            nmtgStageVendorError.value =
                error.message ||
                "Unable to load subcontractors";
        }

    } finally {

        if (requestId === nmtgStageVendorRequest) {
            nmtgStageVendorLoading.value = false;
        }
    }
}



// NMTG_STAGE_VENDOR_INLINE_V3

const nmtgVendorOpen = ref(false);
const nmtgVendorQuery = ref("");
const nmtgVendorSearchRef = ref(null);
const nmtgVendorTriggerRef = ref(null);

const nmtgVendorOptions = computed(() => {

    const query = nmtgStageNormalize(
        nmtgVendorQuery.value
    );

    return nmtgStageVendors.value.filter(name =>
        nmtgStageNormalize(name).includes(query)
    );
});

async function nmtgToggleVendorPicker() {

    if (
        stageSaving.value ||
        nmtgStageVendorLoading.value ||
        !nmtgStageVendors.value.length
    ) return;

    nmtgVendorOpen.value =
        !nmtgVendorOpen.value;

    nmtgVendorQuery.value = "";

    if (nmtgVendorOpen.value) {

        await nmtgVendorNextTick();

        nmtgVendorSearchRef.value?.focus();
    }
}

function nmtgCloseVendorPicker() {

    nmtgVendorOpen.value = false;
    nmtgVendorQuery.value = "";
}

function nmtgSelectStageVendor(name) {

    if (
        stageSaving.value ||
        nmtgStageVendorLoading.value ||
        !nmtgStageVendors.value.includes(name)
    ) return;

    stageForm.value.vendor = name;

    stageConfirm.value = false;

    nmtgCloseVendorPicker();

    nmtgVendorTriggerRef.value?.focus();
}

watch(
    [
        sideOpen,
        sideMode,
        stageItem,
        () => stageForm.value.sub
    ],
    nmtgCloseVendorPicker
);

watch(nmtgStageVendorLoading, loading => {
    if (loading)
        nmtgCloseVendorPicker();
});



// NMTG_EDIT_VENDOR_PICKER_V1

const editVendorOptions = ref([]);
const editVendorLoading = ref(false);
const editVendorError = ref("");
const editVendorOpen = ref(false);
const editVendorQuery = ref("");
const editVendorSearchRef = ref(null);

let editVendorRequest = 0;

const editFilteredVendors = computed(() => {

    const query = nmtgStageNormalize(
        editVendorQuery.value
    );

    return editVendorOptions.value.filter(name =>
        nmtgStageNormalize(name).includes(query)
    );
});

function closeEditVendorPicker() {

    editVendorOpen.value = false;
    editVendorQuery.value = "";
}

async function loadEditVendors() {

    if (
        !nmtgEditCanVendor() ||
        nmtgEditBusy.value ||
        !nmtgEditForm.value.is_subcontract
    ) return;

    const requestId = ++editVendorRequest;

    editVendorLoading.value = true;
    editVendorError.value = "";
    editVendorOptions.value = [];

    closeEditVendorPicker();

    try {

        const response = await fetch(
            "/api/subcontractors",
            {
                credentials: "same-origin",
                cache: "no-store"
            }
        );

        const data = await response.json();

        if (!response.ok || !data.success)
            throw new Error(
                data.error || "Unable to load subcontractors"
            );

        if (requestId !== editVendorRequest)
            return;

        if (!Array.isArray(data.subcontractors))
            throw new Error("Invalid subcontractor master response");

        editVendorOptions.value = [
            ...new Set(
                data.subcontractors
                    .map(row =>
                        String(
                            row.subcontractor_name ?? ""
                        ).trim()
                    )
                    .filter(Boolean)
            )
        ].sort((a, b) => a.localeCompare(b));

        if (!editVendorOptions.value.length)
            editVendorError.value =
                "No active subcontractors found.";

    } catch (error) {

        if (requestId === editVendorRequest)
            editVendorError.value =
                error.message || "Unable to load subcontractors";

    } finally {

        if (requestId === editVendorRequest)
            editVendorLoading.value = false;
    }
}

async function toggleEditVendorPicker() {

    if (
        !nmtgEditCanVendor() ||
        nmtgEditBusy.value ||
        editVendorLoading.value ||
        !editVendorOptions.value.length
    ) return;

    editVendorOpen.value = !editVendorOpen.value;
    editVendorQuery.value = "";

    if (editVendorOpen.value) {

        await nmtgVendorNextTick();

        editVendorSearchRef.value?.focus();
    }
}

function selectEditVendor(name) {

    if (
        !nmtgEditCanVendor() ||
        nmtgEditBusy.value ||
        editVendorLoading.value ||
        !editVendorOptions.value.includes(name)
    ) return;

    nmtgEditForm.value.vendor_name = name;

    closeEditVendorPicker();
}

watch(
    [
        sideOpen,
        sideMode,
        nmtgEditOriginal,
        () => nmtgEditForm.value?.is_subcontract
    ],
    ([open, mode, row, subcontract]) => {

        ++editVendorRequest;

        closeEditVendorPicker();

        editVendorOptions.value = [];
        editVendorError.value = "";
        editVendorLoading.value = false;

        if (
            open &&
            mode === "edit" &&
            row &&
            subcontract &&
            nmtgEditCanVendor()
        ) {
            loadEditVendors();
        }
    }
);

watch(nmtgEditBusy, busy => {

    if (busy)
        closeEditVendorPicker();
});

const nmtgStageVendorReady = computed(() =>
    !nmtgStageVendorLoading.value &&
    !nmtgStageVendorError.value &&
    nmtgStageVendors.value.includes(
        stageForm.value.vendor
    )
);

const nmtgStageSubcontractReady = computed(() =>
    nmtgStageVendorReady.value &&
    nmtgStageLeadDays.value !== null
);

watch(stageItem, (it) => {
  stageConfirm.value = false;
  stageMore.value = false;
  const planned = stagePlanned.value;
  let a = it && it.actual_qty;
  if (!a || String(a) === "0") { a = planned == null ? "" : planned; }
  stageForm.value = { actual: a, remark: "", rm: "", sub: false, vendor: "" };
});

// DVV_RAIL_V1
const stageMore = ref(false);

const stageProcesses = computed(() => {
  const it = stageItem.value || {};
  return Array.isArray(it.processes) ? it.processes : [];
});

const stageIdx = computed(() => {
  const it = stageItem.value || {};
  return it.wip_process_index == null ? -1 : Number(it.wip_process_index);
});

function stageRailClass(i) {
  return {
    done: i < stageIdx.value,
    now: i === stageIdx.value,
    next: i === stageIdx.value + 1
  };
}

function stageToast(message, kind) {
  if (window.ERP && typeof window.ERP.toast === "function") {
    window.ERP.toast(message, kind || "success");
  }
}

async function submitStageChange() {
  const next = previewNextProcess.value;
  if (!next) { stageToast("No further stage for this item.", "warn"); return; }

  const planned = stagePlanned.value;
  const raw = stageForm.value.actual;
  const actual = raw === "" || raw == null ? null : Number(raw);
  if (actual !== null && (!isFinite(actual) || actual < 0)) {
    stageToast("Enter a valid Actual Qty", "error"); return;
  }
  if (actual !== null && planned != null && actual > planned) {
    stageToast("Actual Qty cannot be more than Planned Qty", "error"); return;
  }
  if (stageForm.value.sub) {
    
    if (!nmtgStageVendorReady.value) {
        stageToast(
            "Select an active subcontractor from the dropdown",
            "error"
        );
        return;
    }
    if (nmtgStageLeadDays.value === null) {
        stageToast(
            "Default lead days are not configured for " + next,
            "error"
        );
        return;
    }
  }

  if (!stageConfirm.value) { stageConfirm.value = true; return; }

  stageSaving.value = true;
  const by = String(window.JMS_CURRENT_USER || window.JMS_CURRENT_USERNAME || "System").trim();
  const jcNo = sideRow.value.job_card_no;
  const itemName = sideRow.value.item_name;

  try {
    let data;
    if (stageForm.value.sub) {
      data = await apiJson("/api/wip/subcontract", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({
          job_card_no: jcNo, item_name: itemName, process: next,
          vendor_name: String(stageForm.value.vendor).trim(),
          lead_days: nmtgStageLeadDays.value,
          changed_by: by,
          stage_remark: String(stageForm.value.remark || "").trim(),
          rm_hold_reason: stageForm.value.rm || null
        })
      });
    } else {
      data = await apiJson("/api/wip/update", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({
          job_card_no: jcNo, item_name: itemName, new_stage: next,
          changed_by: by, actual_qty: actual == null ? 0 : actual,
          rejected_qty: 0, rework_qty: 0, rework_remarks: "",
          stage_remark: String(stageForm.value.remark || "").trim()
        })
      });
    }
    stageToast(data.message || "Stage updated", "success");
    stageConfirm.value = false;
  stageMore.value = false;
    closeSidePanel();
    loadPpcData();
  } catch (err) {
    stageToast(err.message || "Update failed", "error");
  } finally {
    stageSaving.value = false;
  }
}
async function openStagePreview(row) {

    sideMode.value = "stage";

    sideRow.value = row;

    sideOpen.value = true;

    stageLoading.value = true;

    stagePayload.value = null;

    stageItem.value = null;


    try {

        const data =
            await apiJson(
                "/api/quality_check/fetch/" +
                encodeURIComponent(
                    row.job_card_no
                )
            );


        stagePayload.value =
            data;


        const items =
            Array.isArray(
                data.items
            )
                ? data.items
                : (
                    Array.isArray(
                        data.data?.items
                    )
                        ? data.data.items
                        : []
                );


        const selected =
            items.find(
                item =>
                    String(
                        item.item_name || ""
                    )
                        .trim()
                        .toLowerCase() ===
                    String(
                        row.item_name || ""
                    )
                        .trim()
                        .toLowerCase()
            ) ||
            items[0] ||
            null;


        stageItem.value =
            selected;

    }
    catch (error) {

        stagePayload.value = {
            error:
                error.message ||
                "Unable to load stage preview."
        };

    }
    finally {

        stageLoading.value =
            false;

    }
}


function closeSidePanel() {

    if (
        nmtgEditBusy.value &&
        sideMode.value === "edit"
    ) {
        return;
    }


    sideOpen.value = false;

    sideMode.value = "";

    sideRow.value = null;

    stagePayload.value = null;

    stageItem.value = null;
}


const sideTitle =
    computed(() => {

        if (!sideRow.value) {
            return "Job Card";
        }


        switch (
            sideMode.value
        ) {

            case "stage":
                return "Stage Change Preview";

            case "edit":
                return "Edit Job Card";

            case "priority":
                return "Priority Preview";

            default:
                return "Job Card Detail";
        }

    });


const previewNextProcess = computed(() => {
    // DVV_NEXT_PROCESS_V1  same rule the original page used
    const it = stageItem.value || {};
    const direct = it.next_process || (stagePayload.value && stagePayload.value.next_process) || "";
    if (direct) { return direct; }
    const procs = Array.isArray(it.processes) ? it.processes : [];
    const idx = it.wip_process_index == null ? -1 : Number(it.wip_process_index);
    if (idx < 0) { return ""; }
    return idx + 1 < procs.length ? procs[idx + 1] : "Store";
});




// NMTG_STAGE_VENDOR_WATCH_V1

watch(
    [
        sideOpen,
        sideMode,
        stageItem,
        previewNextProcess,
        () => stageForm.value.sub
    ],
    ([open, mode, item, next, subcontract]) => {

        ++nmtgStageVendorRequest;

        
        nmtgStageVendorError.value = "";
        nmtgStageVendorLoading.value = false;
        nmtgStageVendors.value = [];

        stageForm.value.vendor = "";
        stageConfirm.value = false;

        if (
            open &&
            mode === "stage" &&
            item &&
            next &&
            subcontract
        ) {
            nmtgLoadStageVendors();
        }
    }
);

watch(
    [
        () => stageForm.value.vendor,
        () => stageForm.value.sub,
        nmtgStageLeadDays
    ],
    () => {
        stageConfirm.value = false;
    }
);

function fieldEditable(key) {

    const fields =
        sideRow.value
            ?.page5_editable_fields;


    return (
        Array.isArray(fields) &&
        fields.includes(key)
    );
}


function openOriginalPage() {

    window.location.href =
        "/page5";
}


/* =========================================================
   WIP SUMMARY
========================================================= */

const wipSummaryLoading =
    ref(false);

const wipSummaryLoaded =
    ref(false);

const wipFrom = ref("");
const wipTo = ref("");

const wipProcesses = ref([]);
const wipRows = ref([]);


async function loadWipSummary() {

    wipSummaryLoading.value = true;

    errorMessage.value = "";


    try {

        const params =
            new URLSearchParams();


        if (wipFrom.value) {

            params.set(
                "from_date",
                wipFrom.value
            );

        }


        if (wipTo.value) {

            params.set(
                "to_date",
                wipTo.value
            );

        }


        const data =
            await apiJson(
                "/api/wip_summary?" +
                params.toString()
            );


        wipProcesses.value =
            Array.isArray(
                data.processes
            )
                ? data.processes
                : [];


        wipRows.value =
            Array.isArray(
                data.rows
            )
                ? data.rows
                : [];


        if (data.from_date) {
            wipFrom.value =
                data.from_date;
        }


        if (data.to_date) {
            wipTo.value =
                data.to_date;
        }


        wipSummaryLoaded.value =
            true;

    }
    catch (error) {

        errorMessage.value =
            error.message ||
            "Unable to load WIP Summary.";

        wipProcesses.value = [];

        wipRows.value = [];

    }
    finally {

        wipSummaryLoading.value =
            false;

    }
}


/* =========================================================
   WIP SUMMARY DETAIL
========================================================= */

const wipDetailOpen = ref(false);
const wipDetailLoading = ref(false);

const wipDetailDate = ref("");
const wipDetailProcess = ref("");
const wipDetailRows = ref([]);


async function openWipDetail(
    date,
    process,
    count
) {

    if (
        !Number(count)
    ) {
        return;
    }


    wipDetailOpen.value =
        true;

    wipDetailLoading.value =
        true;

    wipDetailDate.value =
        date;

    wipDetailProcess.value =
        process;

    wipDetailRows.value = [];


    try {

        const params =
            new URLSearchParams({
                date,
                process
            });


        const data =
            await apiJson(
                "/api/wip_summary/detail?" +
                params.toString()
            );


        wipDetailRows.value =
            Array.isArray(
                data.rows
            )
                ? data.rows
                : [];

    }
    catch (error) {

        errorMessage.value =
            error.message ||
            "Unable to load WIP detail.";

    }
    finally {

        wipDetailLoading.value =
            false;

    }
}


function closeWipDetail() {

    wipDetailOpen.value =
        false;
}


/* =========================================================
   TAB SWITCH
========================================================= */

async function switchJcView(mode) {
    jcView.value = mode;
    activeTab.value = "ppc";
    closeSidePanel();
    closeHeaderFilter();
    closeColumns();
    filterOptionsCache.value = {};
    page.value = 1;
    loadPpcData();
}

async function switchTab(tab) {

    activeTab.value =
        tab;

    closeSidePanel();

    closeHeaderFilter();

    closeColumns();


    if (
        tab === "wip" &&
        !wipSummaryLoaded.value
    ) {

        await loadWipSummary();

    }
}


/* =========================================================
   REFRESH
========================================================= */

function refreshCurrent() {

    if (
        activeTab.value === "wip"
    ) {

        loadWipSummary();

    }
    else {

        loadPpcData();

    }
}


/* =========================================================
   EXPORT CURRENT DATA AS EXCEL-FRIENDLY CSV
========================================================= */

const exportLoading =
    ref(false);


function csvEscape(value) {

    const text =
        String(
            value ?? ""
        );

    return (
        '"' +
        text.replace(
            /"/g,
            '""'
        ) +
        '"'
    );
}



// DVV_EXCEL_EXPORT_V1

// NMTG_OFFLINE_EXCEL_V1

let nmtgXlsxPromise = null;

function nmtgXlsxReady() {
    const lib = window.XLSX;

    return Boolean(
        lib &&
        lib.version === "0.20.3" &&
        lib.utils &&
        typeof lib.utils.aoa_to_sheet === "function" &&
        typeof lib.writeFile === "function"
    );
}

function loadXlsx() {

    if (nmtgXlsxReady()) {
        return Promise.resolve(window.XLSX);
    }

    if (nmtgXlsxPromise) {
        return nmtgXlsxPromise;
    }

    function attempt() {

        return new Promise((resolve, reject) => {

            const script = document.createElement("script");

            let finished = false;

            function finish(error) {

                if (finished) return;

                finished = true;
                clearTimeout(timer);

                script.onload = null;
                script.onerror = null;

                if (error) {
                    script.remove();
                    reject(error);
                } else {
                    resolve(window.XLSX);
                }
            }

            const timer = setTimeout(() => {
                finish(new Error("Excel library loading timed out."));
            }, 15000);

            script.src =
                "/static/vendor/sheetjs/0.20.3/xlsx.full.min.js";

            script.onload = () => {

                if (nmtgXlsxReady()) {
                    finish(null);
                } else {
                    finish(new Error(
                        "Invalid JMS Excel library."
                    ));
                }
            };

            script.onerror = () => {
                finish(new Error(
                    "JMS Excel library temporarily unavailable."
                ));
            };

            document.head.appendChild(script);
        });
    }

    nmtgXlsxPromise = (async () => {

        let lastError;

        for (let i = 0; i < 3; i++) {

            try {
                return await attempt();

            } catch (error) {

                lastError = error;

                if (i < 2) {
                    await new Promise(resolve =>
                        setTimeout(resolve, 500 * (i + 1))
                    );
                }
            }
        }

        throw lastError;

    })().finally(() => {

        // Never retain a failed loading promise.
        nmtgXlsxPromise = null;
    });

    return nmtgXlsxPromise;
}

async function exportExcel() {
  exportLoading.value = true;
  errorMessage.value = "";
  try {
    await loadXlsx();
    const data = await apiJson(
      "/api/data/job_cards?" + buildPpcParams({ exportAll: true }).toString()
    );
    const exportRows = Array.isArray(data.data) ? data.data : [];
    const columns = standardExportColumns();

    const headers = columns.map(function (c) { return c.label; });
    const rows = exportRows.map(function (row) {
      return columns.map(function (c) {
        const val = displayValue(row, c);
        return val === "\u2014" ? "" : val;
      });
    });

    const d = new Date();
    const stamp = d.getFullYear() +
      String(d.getMonth() + 1).padStart(2, "0") +
      String(d.getDate()).padStart(2, "0");
    if (!window.ERP?.export?.excel) {
      throw new Error("JMS offline export helper is unavailable.");
    }
    window.ERP.export.excel({
      headers,
      rows,
      widths: columns.map(function (c) {
        return Math.max(10, Math.min(42, Math.round((c.width || 120) / 7)));
      }),
      sheetName: "Data View",
      filename: "Data View " + stamp + ".xlsx"
    });
  } catch (err) {
    errorMessage.value = err.message || "Export failed.";
  } finally {
    exportLoading.value = false;
  }
}
async function exportCsv() {

    exportLoading.value = true;

    errorMessage.value = "";


    try {

        const data =
            await apiJson(
                "/api/data/job_cards?" +
                buildPpcParams({
                    exportAll: true
                }).toString()
            );


        const exportRows =
            Array.isArray(data.data)
                ? data.data
                : [];


        const columns = standardExportColumns();


        const matrix = [
            columns.map(
                column =>
                    csvEscape(
                        column.label
                    )
            ).join(","),

            ...exportRows.map(
                row =>
                    columns.map(
                        column =>
                            csvEscape(
                                displayValue(
                                    row,
                                    column
                                ) === "—"
                                    ? ""
                                    : displayValue(
                                        row,
                                        column
                                    )
                            )
                    ).join(",")
            )
        ];


        const blob =
            new Blob(
                [
                    "\uFEFF" +
                    matrix.join(
                        "\r\n"
                    )
                ],
                {
                    type:
                        "text/csv;charset=utf-8"
                }
            );


        const url =
            URL.createObjectURL(
                blob
            );


        const anchor =
            document.createElement(
                "a"
            );


        const stamp =
            new Date()
                .toISOString()
                .slice(0, 10);


        anchor.href = url;

        anchor.download =
            `NMTG_Data_View_${stamp}.csv`;


        document.body
            .appendChild(
                anchor
            );


        anchor.click();

        anchor.remove();

        URL.revokeObjectURL(
            url
        );

    }
    catch (error) {

        errorMessage.value =
            error.message ||
            "Unable to export Data View.";

    }
    finally {

        exportLoading.value =
            false;

    }
}


/* =========================================================
   DOCUMENT / KEYBOARD EVENTS
========================================================= */

function handleDocumentClick(event) {

    const target =
        event.target;


    if (
        !(target instanceof Element)
    ) {
        return;
    }


    if (
        headerFilter.value.open &&
        !target.closest(
            ".dvv-header-filter-popover"
        ) &&
        !target.closest(
            ".dvv-th-filter, .erp-grid-filter"
        )
    ) {

        closeHeaderFilter();

    }


    if (
        columnsOpen.value &&
        !target.closest(
            ".dvv-column-popover"
        ) &&
        !target.closest(
            ".dvv-columns-button"
        )
    ) {

        closeColumns();

    }
}


function handleKeydown(event) {

    if (
        event.key !== "Escape"
    ) {
        return;
    }

    closeHeaderFilter();

    closeColumns();

    if (wipDetailOpen.value) {

        closeWipDetail();

        return;
    }

    if (sideOpen.value) {

        closeSidePanel();

    }
}


function handleStorage(event) {

    if (
        event.key ===
        "jms_filter_date"
    ) {

        sidebarDate.value =
            event.newValue || "";

        page.value = 1;

        loadPpcData();

    }
}


/* =========================================================
   MOUNT
========================================================= */

onMounted(
    async () => {

        document.addEventListener(
            "click",
            handleDocumentClick
        );

        document.addEventListener(
            "keydown",
            handleKeydown
        );

        window.addEventListener(
            "storage",
            handleStorage
        );


        /*
         * Existing shared sidebar date filter calls
         * loadData(). Give it a safe Vue equivalent.
         */
        window.loadData =
            loadPpcData;


        await loadPpcData();

    }
);


onBeforeUnmount(
    () => {

        clearTimeout(
            searchTimer
        );


        document.removeEventListener(
            "click",
            handleDocumentClick
        );


        document.removeEventListener(
            "keydown",
            handleKeydown
        );


        window.removeEventListener(
            "storage",
            handleStorage
        );


        if (previousGlobalLoadData) {

            window.loadData =
                previousGlobalLoadData;

        }
        else {

            delete window.loadData;

        }

    }
);

// NMTG_DATA_VIEW_TABLE_V1

const standardTableRef = ref(null);

const desktopStandardColumns = computed(() => [
    ...baseColumns.value.map(column => ({
        ...column,
        visible: visibleColumns.value.some(
            c => c.key === column.key
        ),
        sortable: !column.noSort,
        filterable: isFilterable(column.key)
    })),
    {
        key: "__nmtg_actions",
        label: "Actions",
        width: 92,
        pinRight: true,
        hideable: false,
        resizable: false,
        searchable: false
    }
]);


// NMTG_MOBILE_COLUMNS_V2

const mobileTableLayout = ref(window.innerWidth <= 768);

function syncMobileTableLayout() {
    mobileTableLayout.value = window.innerWidth <= 768;
}

onMounted(() => {
    window.addEventListener("resize", syncMobileTableLayout);
});

onBeforeUnmount(() => {
    window.removeEventListener("resize", syncMobileTableLayout);
});

// NMTG_SHARED_MOBILE_PROFILE_V1

const standardMobileColumns = computed(() => {

    const columns = ["job_card_no", "wip_status"].map(key => {
        const column = desktopStandardColumns.value.find(
            c => c.key === key
        );

        if (!column)
            throw new Error("Required mobile column missing: " + key);

        return {
            ...column,
            visible: true,
            hideable: false,
            resizable: false,
            width: key === "job_card_no" ? 110 : 150
        };
    });

    columns.push({
        key: "__nmtg_edit",
        label: "Edit",
        width: 44,
        hideable: false,
        resizable: false,
        searchable: false,
        sortable: false,
        filterable: false
    });

    if (canDeleteJobCard) {
        columns.push({
            key: "__nmtg_delete",
            label: "Delete",
            width: 46,
            hideable: false,
            resizable: false,
            searchable: false,
            sortable: false,
            filterable: false
        });
    }

    return columns;
});

const standardSort = computed(() => ({
    key: sortCol.value,
    direction: sortOrder.value
}));

const standardActiveFilters = computed(() =>
    baseColumns.value
        .filter(c => isExcelFilterActive(c.key))
        .map(c => c.key)
);

const standardPreferenceKey = computed(() =>
    "data-view:" + columnStorageKey + ":" + jcView.value + ":cutsize-v2"
);

function standardRowKey(row) {
    return String(row.item_id || "") + ":" +
        String(row.job_card_no || "") + ":" +
        String(row.item_name || "");
}

function standardPageChange(value) {
    if (loading.value) return;

    if (value < page.value) previousPage();
    else if (value > page.value) nextPage();
}

function standardPageSizeChange(value) {
    if (loading.value) return;
    if (!perPageOptions.includes(value)) return;

    perPage.value = value;
    changePerPage();
}

function standardExportColumns() {
    if (mobileTableLayout.value)
        return visibleColumns.value;

    const columns =
        standardTableRef.value?.getVisibleColumns();

    return columns
        ? columns.filter(c => c.key !== "__nmtg_actions")
        : visibleColumns.value;
}

function resetStandardColumns() {
    standardTableRef.value?.resetColumnLayout();
}


// NMTG_NATIVE_PRIORITY_V1

const priorityPending = ref({});
let priorityRefreshNeeded = false;

async function toggleNativePriority(row) {
    const id = Number(row.item_id);

    if (!Number.isSafeInteger(id) || id <= 0) {
        stageToast("Invalid Job Card item ID", "error");
        return;
    }

    if (priorityPending.value[id]) return;

    const next = Number(row.is_priority || 0) ? 0 : 1;

    priorityPending.value[id] = true;

    const controller = new AbortController();

    const timeout = setTimeout(
        () => controller.abort(), 20000
    );

    try {
        const data = await apiJson(
            "/api/job_card_item/priority",
            {
                method: "POST",
                headers: {
                    "Content-Type": "application/json"
                },
                signal: controller.signal,
                body: JSON.stringify({
                    item_id: id,
                    is_priority: next
                })
            }
        );

        const saved = Number(data.is_priority);

        if (saved !== 0 && saved !== 1)
            throw new Error("Invalid priority response");

        row.is_priority = saved;

        for (const item of rows.value) {
            if (Number(item.item_id) === id)
                item.is_priority = saved;
        }

        priorityRefreshNeeded = true;

        stageToast(
            saved ? "Marked as Urgent" : "Marked as Regular",
            "success"
        );

    } catch (error) {
        if (error.name === "AbortError") {
            priorityRefreshNeeded = true;

            stageToast(
                "Request timed out. Refresh to verify priority.",
                "error"
            );
        } else {
            stageToast(
                error.message || "Priority update failed",
                "error"
            );
        }
    } finally {
        clearTimeout(timeout);

        delete priorityPending.value[id];

        if (
            priorityRefreshNeeded &&
            !Object.keys(priorityPending.value).length
        ) {
            priorityRefreshNeeded = false;

            if (activeTab.value === "ppc") {
                void loadPpcData();
            }
        }
    }
}



// NMTG_AUTHORIZED_DELETE_V1

const canDeleteJobCard =
    bootstrap.canDeleteJobCard === true;

const deleteOpen = ref(false);
const deleteTarget = ref("");
const deleteConfirmation = ref("");
const deleteBusy = ref(false);
const deleteError = ref("");

function openJobCardDelete(row) {
    if (!canDeleteJobCard || deleteBusy.value)
        return;

    const jc = String(row.job_card_no ?? "").trim();

    if (!jc) {
        stageToast("Invalid Job Card number", "error");
        return;
    }

    deleteTarget.value = jc;
    deleteConfirmation.value = "";
    deleteError.value = "";
    deleteOpen.value = true;
}

function closeJobCardDelete() {
    if (deleteBusy.value) return;

    deleteOpen.value = false;
    deleteTarget.value = "";
    deleteConfirmation.value = "";
    deleteError.value = "";
}

async function confirmJobCardDelete() {
    if (
        !canDeleteJobCard ||
        deleteBusy.value ||
        !deleteTarget.value ||
        deleteConfirmation.value.trim() !== deleteTarget.value
    ) return;

    deleteBusy.value = true;
    deleteError.value = "";

    try {
        const result = await apiJson(
            "/api/job_card_item/soft_delete",
            {
                method: "POST",
                headers: {
                    "Content-Type": "application/json"
                },
                body: JSON.stringify({
                    job_card_no: deleteTarget.value
                })
            }
        );

        if (result.success !== true)
            throw new Error("Deletion was not confirmed");

        stageToast(
            "Job Card " + deleteTarget.value + " deleted",
            "success"
        );

        deleteOpen.value = false;

        if (activeTab.value === "ppc") {
            page.value = 1;
            void loadPpcData();
        }

    } catch (error) {
        deleteError.value =
            (error.message || "Deletion failed") +
            ". Refresh and verify the record before retrying.";

        deleteConfirmation.value = "";
    } finally {
        deleteBusy.value = false;
    }
}



// NMTG_WIP_DETAIL_TABLE_V1

const wipStandardDetailColumns = [
    {
        key: "job_card_no",
        label: "JC No",
        width: 120
    },
    {
        key: "item_name",
        label: "Item",
        width: 280,
        align: "left"
    },
    {
        key: "changed_by",
        label: "Completed By",
        width: 160
    },
    {
        key: "changed_at_ist",
        label: "Completed At",
        width: 180
    },
    {
        key: "advanced_to",
        label: "Advanced To",
        width: 180
    }
].map(column => ({
    ...column,
    sortable: false,
    filterable: false,
    format: value => text(value)
}));

const wipStandardDetailRows = computed(() =>
    wipDetailRows.value.map((row, index) => ({
        ...row,
        __nmtgWipKey: index + ":" + row.job_card_no
    }))
);



// NMTG_WIP_MATRIX_NATIVE_V1

const wipMatrixRef = ref(null);
const wipProcessSearch = ref("");

const wipHideEmpty = ref(
    localStorage.getItem("jms_wip_matrix_hide_empty") === "1"
);

watch(wipHideEmpty, value => {
    try {
        localStorage.setItem(
            "jms_wip_matrix_hide_empty",
            value ? "1" : "0"
        );
    } catch {}
});

function wipCount(row, process) {
    const count = Number(row[process] || 0);
    return Number.isFinite(count) ? count : 0;
}

const wipProcessStats = computed(() =>
    wipProcesses.value.map((process, index) => ({
        key: "__wip_process_" + index,
        process,
        total: wipRows.value.reduce(
            (sum, row) => sum + wipCount(row, process), 0
        )
    }))
);

const wipVisibleStats = computed(() => {
    const query = wipProcessSearch.value
        .trim().toLowerCase();

    return wipProcessStats.value.filter(stat =>
        (!query || stat.process.toLowerCase().includes(query)) &&
        (!wipHideEmpty.value || stat.total > 0)
    );
});

const wipVisibleTotal = computed(() =>
    wipVisibleStats.value.reduce(
        (sum, stat) => sum + stat.total, 0
    )
);

const wipTopStat = computed(() => {
    let top = null;

    for (const stat of wipVisibleStats.value) {
        if (stat.total > 0 && (!top || stat.total > top.total))
            top = stat;
    }

    return top;
});

const wipPeak = computed(() => {
    let peak = { count: 0, date: null, key: null };

    for (const stat of wipVisibleStats.value) {
        for (const row of wipRows.value) {
            const count = wipCount(row, stat.process);

            if (count > peak.count) {
                peak = {
                    count,
                    date: row.date,
                    key: stat.key
                };
            }
        }
    }

    return peak;
});

const wipStandardColumns = computed(() => [
    {
        key: "date",
        label: "Date",
        width: 130,
        align: "left",
        cellClass: "dvv-wip-date-cell",
        hideable: false
    },
    ...wipVisibleStats.value.map(stat => ({
        ...stat,
        label: stat.process,
        width: 145,
        cellClass: "dvv-wip-number"
    }))
]);

function wipDayTotal(row) {
    return wipVisibleStats.value.reduce(
        (sum, stat) => sum + wipCount(row, stat.process), 0
    );
}

function wipMatrixCellClass(row, column) {
    if (column.key === "date") return "";

    return {
        "wse2-load-cell": wipCount(row, column.process) > 0,
        "wse2-top-process":
            column.key === wipTopStat.value?.key,
        "wse2-peak-cell":
            row.date === wipPeak.value.date &&
            column.key === wipPeak.value.key
    };
}

function wipMatrixCellStyle(row, column) {
    if (column.key === "date" || !wipPeak.value.count)
        return null;

    const count = wipCount(row, column.process);

    return count > 0
        ? {
            "--wse2-load":
                Math.max(
                    8, Math.min(100, count / wipPeak.value.count * 100)
                ) + "%"
        }
        : null;
}

function focusNativeTopProcess() {
    const top = wipTopStat.value;

    if (!top) {
        stageToast("No active process found", "error");
        return;
    }

    const header = wipMatrixRef.value?.querySelector(
        'th[data-key="' + top.key + '"]'
    );

    header?.scrollIntoView({
        behavior: "smooth",
        inline: "center",
        block: "nearest"
    });
}

function exportNativeWipMatrix() {
    function escapeCsv(value) {
        let text = String(value ?? "");

        // Prevent spreadsheet formula injection.
        if (/^[=+@-]/.test(text) && text !== "?")
            text = "'" + text;

        return '"' + text.replace(/"/g, '""') + '"';
    }

    const stats = wipVisibleStats.value;

    const records = [
        ["Date", ...stats.map(stat => stat.process)],
        ...wipRows.value.map(row => [
            formatDate(row.date),
            ...stats.map(stat =>
                wipCount(row, stat.process) || String.fromCharCode(8212)
            )
        ])
    ];

    const csv = records.map(row =>
        row.map(escapeCsv).join(",")
    ).join("\r\n");

    const url = URL.createObjectURL(
        new Blob(["\uFEFF", csv], {
            type: "text/csv;charset=utf-8"
        })
    );

    const link = document.createElement("a");
    link.href = url;
    link.download =
        "wip-summary-" + new Date().toISOString().slice(0, 10) + ".csv";

    document.body.appendChild(link);
    link.click();
    link.remove();

    setTimeout(() => URL.revokeObjectURL(url), 1000);

    stageToast("Visible WIP Summary exported", "success");
}

</script>


<template>

    <main class="dvv-page">


        <!-- =================================================
             HEADER
        ================================================== -->

        <header class="dvv-header">

            <div>

                <div class="dvv-breadcrumb">

                    Data

                    <i class="pi pi-angle-right"></i>

                    Data View

                </div>


                <div class="dvv-title-row">

                    <h1>
                        Data View
                    </h1>


                </div>



            </div>


            <div class="dvv-header-actions">


                <Button
                    label="Refresh"
                    icon="pi pi-refresh"
                    severity="secondary"
                    outlined
                    size="small"
                    :loading="
                        loading ||
                        wipSummaryLoading
                    "
                    @click="refreshCurrent"
                />

            </div>

        </header>


        <!-- =================================================
             TAB BAR
        ================================================== -->

        <nav class="dvv-tabs">

            <button
                type="button"
                :class="{
                    active:
                        activeTab === 'ppc' && jcView !== 'completed'
                }"
                @click="
                    switchJcView('active')
                "
            >

                <i class="pi pi-table"></i>

                PPC

            </button>


            <!-- DVV_COMPLETED_TAB_V1 -->
            <button
                type="button"
                :class="{
                    active:
                        activeTab === 'ppc' && jcView === 'completed'
                }"
                @click="
                    switchJcView('completed')
                "
            >
                <i class="pi pi-check-circle"></i>
                Completed Job Card
            </button>

            <button
                type="button"
                :class="{
                    active:
                        activeTab === 'wip'
                }"
                @click="
                    switchTab('wip')
                "
            >

                <i class="pi pi-chart-bar"></i>

                WIP Summary

            </button>

        </nav>


        <Message
            v-if="errorMessage"
            severity="error"
            :closable="false"
            class="dvv-message"
        >
            {{ errorMessage }}
        </Message>


        <!-- =================================================
             PPC TAB
        ================================================== -->

        <template
            v-if="activeTab === 'ppc'"
        >


            <!-- =============================================
                 TOOLBAR
            ============================================== -->

            <section class="dvv-toolbar">

                <div class="dvv-search-wrap">

                    <i class="pi pi-search"></i>


                    <InputText
                        v-model="search"
                        class="dvv-search"
                        placeholder="Search JC No, SO, customer, item, material, WIP..."
                    />


                    <button
                        v-if="search"
                        type="button"
                        class="dvv-clear-search"
                        title="Clear Search"
                        @click="clearSearch"
                    >
                        <i class="pi pi-times"></i>
                    </button>

                </div>


                <div class="dvv-toolbar-actions">

                    <label class="dvv-auto-toggle" :class="{ 'dvv-active-button': autoOnly }">
                        <input type="checkbox" v-model="autoOnly" />
                        <i class="pi pi-bolt"></i>
                        <span>Auto-created only</span>
                    </label>

                    <Button
                        :label="
                            totalFilterCount
                                ? `Filters (${totalFilterCount})`
                                : 'Filters'
                        "
                        icon="pi pi-filter"
                        severity="secondary"
                        outlined
                        size="small"
                        :class="{
                            'dvv-active-button':
                                filterOpen ||
                                totalFilterCount
                        }"
                        @click="toggleFilters"
                    />


                    <Button
                        label="Columns"
                        icon="pi pi-table"
                        severity="secondary"
                        outlined
                        size="small"
                        class="dvv-columns-button"
                        @click="openColumns"
                    />


                    <Button
                        label="Excel"
                        icon="pi pi-download"
                        severity="secondary"
                        outlined
                        size="small"
                        :loading="exportLoading"
                        @click="exportExcel"
                    />

                </div>

            </section>


            <!-- =============================================
                 ACTIVE GLOBAL DATE
            ============================================== -->

            <div
                v-if="sidebarDate"
                class="dvv-global-date"
            >

                <i class="pi pi-calendar"></i>

                <span>
                    Sidebar date filter:
                </span>

                <strong>
                    {{ formatDate(sidebarDate) }}
                </strong>

            </div>


            <!-- =============================================
                 ADVANCED FILTER PANEL
            ============================================== -->

            <section
                v-if="filterOpen"
                class="dvv-filter-panel"
            >

                <div class="dvv-filter-panel-head">

                    <div>

                        <strong>
                            Filters
                        </strong>

                        <span>
                            Same production filters,
                            compact layout
                        </span>

                    </div>


                    <Button
                        v-if="advancedFilterCount"
                        label="Clear"
                        icon="pi pi-filter-slash"
                        severity="secondary"
                        text
                        size="small"
                        @click="clearAdvancedFilters"
                    />

                </div>


                <div class="dvv-filter-grid">

                    <label>

                        <span>
                            WIP Status
                        </span>

                        <Select
                            v-model="filters.wip"
                            :options="wipOptions"
                            placeholder="All"
                            showClear
                            @change="applyAdvancedFilters"
                        />

                    </label>


                    <label>

                        <span>
                            Final Status
                        </span>

                        <Select
                            v-model="filters.status"
                            :options="
                                statusOptions.length
                                    ? statusOptions
                                    : [
                                        'Pending',
                                        'Completed'
                                    ]
                            "
                            placeholder="All"
                            showClear
                            @change="applyAdvancedFilters"
                        />

                    </label>


                    <label>

                        <span>
                            Delivery From
                        </span>

                        <input
                            v-model="filters.delivery_from"
                            type="date"
                            @change="applyAdvancedFilters"
                        />

                    </label>


                    <label>

                        <span>
                            Delivery To
                        </span>

                        <input
                            v-model="filters.delivery_to"
                            type="date"
                            @change="applyAdvancedFilters"
                        />

                    </label>


                    <label>

                        <span>
                            Overdue
                        </span>

                        <Select
                            v-model="filters.overdue"
                            :options="overdueOptions"
                            optionLabel="label"
                            optionValue="value"
                            @change="applyAdvancedFilters"
                        />

                    </label>


                    <label>

                        <span>
                            Subcontracting
                        </span>

                        <Select
                            v-model="filters.subcontracting"
                            :options="subcontractOptions"
                            optionLabel="label"
                            optionValue="value"
                            @change="applyAdvancedFilters"
                        />

                    </label>


                    <label
                        v-if="
                            supervisorOptions.length
                        "
                    >

                        <span>
                            Supervisor
                        </span>

                        <Select
                            v-model="
                                filters.supervisor_user_id
                            "
                            :options="
                                supervisorSelectOptions
                            "
                            optionLabel="label"
                            optionValue="value"
                            @change="applyAdvancedFilters"
                        />

                    </label>


                    <label
                        v-if="canSeePriority"
                    >

                        <span>
                            Priority
                        </span>

                        <Select
                            v-model="
                                filters.urgent_only
                            "
                            :options="
                                urgentOptions
                            "
                            optionLabel="label"
                            optionValue="value"
                            @change="applyAdvancedFilters"
                        />

                    </label>

                </div>


                <div
                    v-if="excelFilterCount"
                    class="dvv-active-excel-filters"
                >

                    <span>
                        Column Filters:
                    </span>


                    <button
                        v-for="
                            (values, key)
                            in excelFilters
                        "
                        :key="key"
                        type="button"
                        class="dvv-filter-chip"
                    >

                        {{ key }}

                        <strong>
                            {{ values.length }}
                        </strong>

                    </button>


                    <Button
                        label="Clear Column Filters"
                        severity="secondary"
                        text
                        size="small"
                        @click="
                            clearAllHeaderFilters
                        "
                    />

                </div>

            </section>


            <!-- =============================================
                 TABLE CARD
            ============================================== -->

            
<NMTGStandardTable
    ref="standardTableRef"
    :key="jcView"
    :columns="desktopStandardColumns"
    :mobile-columns="standardMobileColumns"
    :rows="rows"
    :row-key="standardRowKey"
    :total="total"
    :page="page"
    :page-size="perPage"
    :page-size-options="perPageOptions"
    :sort="standardSort"
    :active-filters="standardActiveFilters"
    :row-class="rowClass"
    :cell-class-for="cellClass"
    :preference-key="standardPreferenceKey"
     
     
    :loading="loading && !rows.length"
    :busy="loading"
    :client-side="false"
    external-toolbar
    @sort="sortBy"
    @filter="openHeaderFilter"
    @page-change="standardPageChange"
    @page-size-change="standardPageSizeChange"
    @row-click="openDetail"
>
    <template #cell-default="{ row, column }">
        

<!-- URGENT -->

<template v-if="column.key === 'is_priority'">

    <button
        type="button"
        data-native-priority="true"
        class="dv-priority-control"
        :class="Number(row.is_priority || 0)
            ? 'dv-priority-urgent'
            : 'dv-priority-regular'"
        :disabled="!!priorityPending[row.item_id]"
        @click.stop="toggleNativePriority(row)"
    >
        {{ priorityPending[row.item_id]
            ? "Saving..."
            : Number(row.is_priority || 0)
                ? "URGENT"
                : "Mark Urgent" }}
    </button>

</template>

<!-- JC NUMBER -->

                                    <template
                                        v-else-if="
                                            column.key ===
                                            'job_card_no'
                                        "
                                    >

                                        <button
                                            type="button"
                                            class="dvv-jc-link"
                                            @click.stop="
                                                openDetail(
                                                    row
                                                )
                                            "
                                        >
                                            {{
                                                text(
                                                    row.job_card_no
                                                )
                                            }}
                                        </button>

                                    </template>


                                    <!-- WIP STATUS -->

                                    <template
                                        v-else-if="
                                            column.key ===
                                            'wip_status'
                                        "
                                    >

                                        <button
                                            type="button"
                                            class="dvv-wip-pill"
 :title="wipColorTitle(row)"
                                            :class="
                                                wipClass(row.wip_status, row)
                                            "
                                            @click.stop="
                                                openStagePreview(
                                                    row
                                                )
                                            "
                                        >

                                            <span>
                                                {{
                                                    text(
                                                        row.wip_status
                                                    )
                                                }}
                                            </span>


                                            <i
                                                class="pi pi-angle-right"
                                            ></i>

                                        </button>


                                        <span
                                            v-if="
                                                canSeeRmStatus &&
                                                row.rm_hold_reason
                                            "
                                            class="dvv-rm-status"
                                            :class="
                                                String(
                                                    row.rm_hold_reason
                                                ).toLowerCase()
                                            "
                                        >
                                            {{
                                                row.rm_hold_reason
                                            }}
                                        </span>

                                    </template>


                                    <!-- STATUS -->

                                    <template
                                        v-else-if="
                                            column.key ===
                                            'final_status'
                                        "
                                    >

                                        <Tag
                                            :value="
                                                text(
                                                    row.final_status
                                                )
                                            "
                                            :severity="
                                                statusSeverity(
                                                    row.final_status
                                                )
                                            "
                                            rounded
                                            class="dvv-table-tag"
                                        />

                                    </template>


                                    <!-- REMARKS / LONG TEXT -->

                                    <template
                                        v-else-if="
                                            column.key ===
                                                'remarks' ||
                                            column.key ===
                                                'item_name' ||
                                            column.key ===
                                                'customer_name' ||
                                            column.key ===
                                                'material' ||
                                            column.key ===
                                                'last_audit'
                                        "
                                    >

                                        <span
                                            class="dvv-cell-ellipsis"
                                            :title="
                                                text(
                                                    row[
                                                        column.key
                                                    ]
                                                )
                                            "
                                        >
                                            {{
                                                displayValue(
                                                    row,
                                                    column
                                                )
                                            }}
                                        </span>

                                    </template>


                                    <!-- NORMAL -->

                                    <template
                                        v-else
                                    >

                                        {{
                                            displayValue(
                                                row,
                                                column
                                            )
                                        }}

                                    </template>

                                
    </template>

    <template #cell-__nmtg_actions="{ row }">
        <div class="nmtg-actions"
             style="display:flex;gap:4px;justify-content:center"
             @click.stop>
            

                                    <!-- NMTG_ROW_CLICK_DETAIL_V1 -->


                                    <button
                                        type="button"
                                        v-if="nmtgCanOpenEdit(row)" title="Edit Job Card"
                                        @click="
                                            openEditPreview(
                                                row
                                            )
                                        "
                                    >
                                        <i
                                            class="pi pi-pencil"
                                        ></i>
                                    </button>

<button
    v-if="canDeleteJobCard"
    type="button"
    title="Delete Job Card"
    aria-label="Delete Job Card"
    class="nmtg-delete-job-card"
    @click.stop="openJobCardDelete(row)"
>
    <i class="pi pi-trash"></i>
</button>



                                
        </div>
    </template>

<template #cell-__nmtg_edit="{ row }">
    <div class="nmtg-actions" @click.stop>
        <button
                                        type="button"
                                        v-if="nmtgCanOpenEdit(row)" title="Edit Job Card"
                                        @click="
                                            openEditPreview(
                                                row
                                            )
                                        "
                                    >
                                        <i
                                            class="pi pi-pencil"
                                        ></i>
                                    </button>
    </div>
</template>

<template #cell-__nmtg_delete="{ row }">
    <div class="nmtg-actions" @click.stop>
        <button
    v-if="canDeleteJobCard"
    type="button"
    title="Delete Job Card"
    aria-label="Delete Job Card"
    class="nmtg-delete-job-card"
    @click.stop="openJobCardDelete(row)"
>
    <i class="pi pi-trash"></i>
</button>
    </div>
</template>

</NMTGStandardTable>

        </template>


        <!-- =================================================
             WIP SUMMARY
        ================================================== -->

        <template v-else>

            <section class="dvv-wip-toolbar">

                <div>

                    <h2>
                        WIP Summary
                    </h2>

                    <span>
                        Process completions by date.
                        Click any count to see job cards.
                    </span>

                </div>


                <div class="dvv-wip-date-controls">

                    <label>

                        <span>
                            From
                        </span>

                        <input
                            v-model="wipFrom"
                            type="date"
                        />

                    </label>


                    <label>

                        <span>
                            To
                        </span>

                        <input
                            v-model="wipTo"
                            type="date"
                        />

                    </label>


                    <Button
                        label="Apply"
                        icon="pi pi-refresh"
                        size="small"
                        :loading="
                            wipSummaryLoading
                        "
                        @click="
                            loadWipSummary
                        "
                    />

                </div>

            </section>


            <section class="dvv-wip-card">

                <div
                    v-if="
                        wipSummaryLoading &&
                        !wipRows.length
                    "
                    class="dvv-wip-loading"
                >

                    <ProgressSpinner
                        style="
                            width: 36px;
                            height: 36px
                        "
                    />

                    <span>
                        Loading WIP Summary...
                    </span>

                </div>


                <div
                    v-else-if="
                        !wipRows.length
                    "
                    class="dvv-empty dvv-wip-empty"
                >

                    <i class="pi pi-chart-bar"></i>

                    <strong>
                        No WIP summary data
                    </strong>

                    <span>
                        No process completions were
                        found for this date range.
                    </span>

                </div>


                <div
                    v-else
                    class="nmtg-wip-matrix-wrap"
                >

                    

<div class="wse2-toolbar nmtg-native-wip-toolbar">

    <div class="wse2-search">
        <i class="pi pi-search"></i>

        <input
            v-model="wipProcessSearch"
            placeholder="Find process..."
            aria-label="Find process"
        />

        <button
            v-if="wipProcessSearch"
            type="button"
            class="wse2-search-clear visible"
            aria-label="Clear process search"
            @click="wipProcessSearch = ''">
            <i class="pi pi-times"></i>
        </button>
    </div>

    <button
        type="button"
        class="wse2-action"
        :class="{ active: wipHideEmpty }"
        :aria-pressed="wipHideEmpty"
        @click="wipHideEmpty = !wipHideEmpty">
        <i class="pi pi-eye-slash"></i>
        Hide Empty
    </button>

    <button
        type="button"
        class="wse2-action"
        @click="focusNativeTopProcess">
        <i class="pi pi-crosshairs"></i>
        Focus Top Process
    </button>

    <button
        type="button"
        class="wse2-action"
        @click="exportNativeWipMatrix">
        <i class="pi pi-download"></i>
        Export
    </button>

    <div class="wse2-stats">
        <div>
            <span>Processes</span>
            <strong>
                {{ wipVisibleStats.length }}/{{ wipProcessStats.length }}
            </strong>
        </div>

        <div>
            <span>Total Completions</span>
            <strong>{{ wipVisibleTotal }}</strong>
        </div>

        <div class="wse2-top-stat">
            <span>Top Process</span>
            <strong>
                {{ wipTopStat
                    ? wipTopStat.process + ' (' + wipTopStat.total + ')'
                    : '?' }}
            </strong>
        </div>
    </div>
</div>

<div ref="wipMatrixRef" class="nmtg-native-wip-matrix">

    <NMTGStandardTable
        :columns="wipStandardColumns"
        :rows="wipRows"
        row-key="date"
        :pagination="false"
        :column-controls="false"
        :client-side="false"
        :cell-class-for="wipMatrixCellClass"
        :cell-style-for="wipMatrixCellStyle"
        external-toolbar
    >
        <template #header-default="{ column }">
            <div :class="{
                'nmtg-wip-top-header':
                    column.key === wipTopStat?.key
            }">
                {{ column.label }}

                <div
                    v-if="column.key !== 'date'"
                    class="wse2-process-total">
                    {{ column.total }} total
                </div>
            </div>
        </template>

        <template #cell-date="{ row }">
            <div>{{ formatDate(row.date) }}</div>
            <div class="wse2-day-total">
                {{ wipDayTotal(row) }} total
            </div>
        </template>

        <template #cell-default="{ row, column }">

            <button
                v-if="wipCount(row, column.process) > 0"
                type="button"
                class="nmtg-wip-count"
                :title="column.process + ' - ' + formatDate(row.date)"
                @click.stop="openWipDetail(
                    row.date,
                    column.process,
                    wipCount(row, column.process)
                )">
                {{ wipCount(row, column.process) }}
            </button>

            <span v-else class="nmtg-wip-zero">&mdash;</span>

        </template>
    </NMTGStandardTable>

</div>



                </div>

            </section>

        </template>


        <!-- =================================================
             COLUMN CHOOSER
        ================================================== -->

        <div
            v-if="columnsOpen"
            class="dvv-column-popover"
            :style="{
                top:
                    columnsPosition.top +
                    'px',
                left:
                    columnsPosition.left +
                    'px'
            }"
            @click.stop
        >

            <div class="dvv-popover-head">

                <strong>
                    Columns
                </strong>

                <button
                    type="button"
                    @click="
                        closeColumns
                    "
                >
                    <i class="pi pi-times"></i>
                </button>

            </div>


            <button type="button"
        class="dvv-link-button"
        @click="resetStandardColumns">
        Reset column order and width
    </button>

    <div class="dvv-column-list">

                <label
                    v-for="
                        column
                        in baseColumns
                    "
                    :key="column.key"
                >

                    <input
                        type="checkbox"
                        :checked="
                            draftColumnVisible(
                                column.key
                            )
                        "
                        @change="
                            toggleDraftColumn(
                                column.key,
                                $event.target
                                    .checked
                            )
                        "
                    />

                    <span>
                        {{ column.label }}
                    </span>

                </label>

            </div>


            <div class="dvv-popover-actions">

                <button
                    type="button"
                    class="dvv-link-button"
                    @click="
                        showAllColumns
                    "
                >
                    Show All
                </button>


                <div>

                    <Button
                        label="Cancel"
                        severity="secondary"
                        text
                        size="small"
                        @click="
                            closeColumns
                        "
                    />


                    <Button
                        label="Apply"
                        size="small"
                        @click="
                            applyColumns
                        "
                    />

                </div>

            </div>

        </div>


        <!-- =================================================
             EXCEL HEADER FILTER POPOVER
        ================================================== -->

        <div
            v-if="headerFilter.open"
            class="dvv-header-filter-popover"
            :style="{
                top:
                    headerFilter.top +
                    'px',
                left:
                    headerFilter.left +
                    'px'
            }"
            @click.stop
        >

            <div class="dvv-popover-head">

                <div>

                    <strong>
                        {{ headerFilter.label }}
                    </strong>

                    <span>
                        Filter values
                    </span>

                </div>


                <button
                    type="button"
                    @click="
                        closeHeaderFilter
                    "
                >

                    <i class="pi pi-times"></i>

                </button>

            </div>


            <!-- Sorting remains in the column header -->


            <div class="dvv-filter-search">

                <i class="pi pi-search"></i>

                <input
                    v-model="
                        headerFilter.search
                    "
                    type="text"
                    placeholder="Search values..."
                />

            </div>


            <div
                v-if="
                    headerFilter.loading
                "
                class="dvv-filter-loading"
            >

                <ProgressSpinner
                    style="
                        width: 28px;
                        height: 28px
                    "
                />

            </div>


            <template v-else>

                <div class="dvv-filter-select-actions">

                    <button
                        type="button"
                        @click="
                            selectAllHeaderValues
                        "
                    >
                        Select All
                    </button>

                    <button
                        type="button"
                        @click="
                            clearHeaderValuesDraft
                        "
                    >
                        Deselect All
                    </button>

                </div>


                <div class="dvv-filter-values">

                    <label
                        v-for="
                            option
                            in visibleHeaderFilterOptions
                        "
                        :key="
                            String(option)
                        "
                    >

                        <input
                            type="checkbox"
                            :checked="
                                headerFilter.draft
                                    .includes(
                                        String(option)
                                    )
                            "
                            @change="
                                toggleHeaderFilterValue(
                                    option,
                                    $event.target
                                        .checked
                                )
                            "
                        />

                        <span>

                            {{
                                option === ''
                                    ? '(Blanks)'
                                    : option
                            }}

                        </span>

                    </label>


                    <div
                        v-if="
                            !visibleHeaderFilterOptions
                                .length
                        "
                        class="dvv-filter-no-values"
                    >
                        No matching values.
                    </div>

                </div>


                <div
                    v-if="
                        headerFilter.message
                    "
                    class="dvv-filter-message"
                >
                    {{
                        headerFilter.message
                    }}
                </div>


                <div class="dvv-popover-actions">

                    <button
                        type="button"
                        class="dvv-link-button danger"
                        @click="
                            clearCurrentHeaderFilter
                        "
                    >
                        Clear Filter
                    </button>


                    <div>

                        <Button
                            label="Cancel"
                            severity="secondary"
                            text
                            size="small"
                            @click="
                                closeHeaderFilter
                            "
                        />


                        <Button
                            label="Apply"
                            size="small"
                            @click="
                                applyHeaderFilter
                            "
                        />

                    </div>

                </div>

            </template>

        </div>


        <!-- =================================================
             RIGHT DETAIL DRAWER
        ================================================== -->

        <div
            v-if="sideOpen"
            class="dvv-drawer-backdrop"
            @click.self="
                closeSidePanel
            "
        >

            <aside class="dvv-drawer">

                <header class="dvv-drawer-head">

                    <div>

                        <span>
                            {{ sideTitle }}
                        </span>

                        <strong>
                            {{
                                text(
                                    sideRow
                                        ?.job_card_no
                                )
                            }}
                        </strong>

                    </div>


                    <Button
                        icon="pi pi-times"
                        severity="secondary"
                        text
                        rounded
                        aria-label="Close"
                        @click="
                            closeSidePanel
                        "
                    />

                </header>


                <div class="dvv-drawer-body">


                    <!-- =====================================
                         BASIC DETAIL
                    ====================================== -->

                    <template
                        v-if="
                            sideMode ===
                            'detail'
                        "
                    >

                        <div v-if="mobileTableLayout && canSeePriority && sideRow"
          class="nmtg-mobile-priority">

        <button
            type="button"
            class="dv-priority-control"
            :class="Number(sideRow.is_priority || 0)
                ? 'dv-priority-urgent'
                : 'dv-priority-regular'"
            :disabled="!!priorityPending[sideRow.item_id]"
            @click.stop="toggleNativePriority(sideRow)"
        >
            {{ priorityPending[sideRow.item_id]
                ? "Saving..."
                : Number(sideRow.is_priority || 0)
                    ? "Mark as Regular"
                    : "Mark as Urgent" }}
        </button>

    </div>

    <div class="dvv-detail-title">

                            <div>

                                <h2>
                                    {{
                                        text(
                                            sideRow
                                                ?.item_name
                                        )
                                    }}
                                </h2>

                                <span>
                                    {{
                                        text(
                                            sideRow
                                                ?.customer_name
                                        )
                                    }}
                                </span>

                            </div>


                            <Tag
                                :value="
                                    text(
                                        sideRow
                                            ?.final_status
                                    )
                                "
                                :severity="
                                    statusSeverity(
                                        sideRow
                                            ?.final_status
                                    )
                                "
                                rounded
                            />

                        </div>


                        <div class="dvv-detail-grid">

                            <div>
                                <span>SO No</span>
                                <strong>
                                    {{
                                        text(
                                            sideRow
                                                ?.so_no
                                        )
                                    }}
                                </strong>
                            </div>


                            <div>
                                <span>WO No</span>
                                <strong>
                                    {{
                                        text(
                                            sideRow
                                                ?.work_order_no
                                        )
                                    }}
                                </strong>
                            </div>


                            <div>
                                <span>Parent Code</span>
                                <strong>
                                    {{
                                        text(
                                            sideRow
                                                ?.parent_code
                                        )
                                    }}
                                </strong>
                            </div>


                            <div>
                                <span>Child Code</span>
                                <strong>
                                    {{
                                        text(
                                            sideRow
                                                ?.child_code
                                        )
                                    }}
                                </strong>
                            </div>


                            <div>
                                <span>SO Qty</span>
                                <strong>
                                    {{
                                        text(
                                            sideRow
                                                ?.so_qty
                                        )
                                    }}
                                </strong>
                            </div>


                            <div>
                                <span>Actual Qty</span>
                                <strong>
                                    {{
                                        text(
                                            sideRow
                                                ?.actual_qty
                                        )
                                    }}
                                </strong>
                            </div>


                            <div>
                                <span>Delivery</span>
                                <strong>
                                    {{
                                        formatDate(
                                            sideRow
                                                ?.delivery_date
                                        )
                                    }}
                                </strong>
                            </div>


                            <div>
                                <span>Remaining Days</span>
                                <strong>
                                    {{
                                        text(
                                            sideRow
                                                ?.remaining_days
                                        )
                                    }}
                                </strong>
                            </div>

                        </div>


                        <section class="dvv-detail-section">

                            <div class="dvv-section-label">
                                Current WIP
                            </div>


                            <button
                                type="button"
                                class="dvv-detail-wip"
                                @click="
                                    openStagePreview(
                                        sideRow
                                    )
                                "
                            >

                                <span
                                    class="dvv-wip-pill"
 :title="wipColorTitle(sideRow)"
                                    :class="
                                        wipClass(sideRow?.wip_status, sideRow)
                                    "
                                >
                                    {{
                                        text(
                                            sideRow
                                                ?.wip_status
                                        )
                                    }}
                                </span>


                                <i
                                    class="pi pi-angle-right"
                                ></i>

                            </button>

                        </section>


                        <section class="dvv-detail-section">

                            <div class="dvv-section-label">
                                Material
                            </div>

                            <p>
                                {{
                                    text(
                                        sideRow
                                            ?.material
                                    )
                                }}
                            </p>

                        </section>


                        <section class="dvv-detail-section">

                            <div class="dvv-section-label">
                                Remarks
                            </div>

                            <p>
                                {{
                                    text(
                                        sideRow
                                            ?.remarks
                                    )
                                }}
                            </p>

                        </section>


                        <section
                            v-if="
                                sideRow
                                    ?.last_audit
                            "
                            class="dvv-detail-section"
                        >

                            <div class="dvv-section-label">
                                Last Updated
                            </div>

                            <p>
                                {{
                                    sideRow
                                        .last_audit
                                }}
                            </p>

                        </section>

                    </template>


                    <!-- =====================================
                         EDIT PREVIEW
                    ====================================== -->

                    <template
                        v-else-if="
                            sideMode ===
                            'edit'
                        "
                    >



                        

<!-- NMTG_NATIVE_JOB_CARD_EDIT_V1 -->

<form
    class="nmtg-native-edit"
    @submit.prevent="nmtgSaveJobCard"
>

    <div class="dvv-preview-form">

        <label
            v-for="field in nmtgEditVisibleFields"
            :key="field.key"
            :class="{ wide: field.wide }"
        >

            <span>{{ field.label }}</span>

            <input
                v-model="nmtgEditForm[field.key]"
                :type="field.numeric ? 'number' : 'text'"
                :step="field.numeric ? 'any' : undefined"
                :min="field.numeric ? 0 : undefined"
                :readonly="!nmtgEditCan(field.key)"
                :disabled="nmtgEditBusy"
                :class="{
                    'nmtg-edit-allowed':
                        nmtgEditCan(field.key)
                }"
            />

        </label>

        <label
            v-if="nmtgEditDispatch()"
            class="wide"
        >

            <span>Delivery Date</span>

            <input
                v-model="nmtgEditForm.delivery_date"
                type="date"
                class="nmtg-edit-allowed"
                :disabled="nmtgEditBusy"
            />

        </label>

        <label
            v-if="nmtgEditDateChanged"
            class="wide nmtg-dd-change-reason"
        >

            <span>Delivery Date Change Reason *</span>

            <small>
                {{ nmtgEditOriginal?.delivery_date || '-' }}
                &rarr;
                {{ nmtgEditForm.delivery_date }}
            </small>

            <textarea
                v-model="nmtgEditReason"
                rows="3"
                required
                class="nmtg-edit-allowed"
                :disabled="nmtgEditBusy"
                placeholder="Enter reason for changing delivery date"
            ></textarea>

        </label>

        <label
            v-if="!nmtgEditDispatchOnly(nmtgEditOriginal)"
            class="wide nmtg-edit-subcontract"
        >

            <input
                v-model="nmtgEditForm.is_subcontract"
                type="checkbox"
                :disabled="
                    nmtgEditBusy ||
                    !nmtgEditCanVendor()
                "
            />

            <span>Subcontracted Process</span>

        </label>

<div
            v-if="
                nmtgEditForm.is_subcontract &&
                !nmtgEditDispatchOnly(nmtgEditOriginal)
            "
            class="wide"
        >

            <span>Vendor Name</span>

            

<div
    class="nmtg-stage-picker nmtg-edit-vendor-picker"
    @click.stop
    @keydown.esc.stop.prevent="closeEditVendorPicker"
>

    <button
        type="button"
        class="nmtg-stage-picker-trigger"
        :aria-expanded="editVendorOpen"
        :disabled="
            !nmtgEditCanVendor() ||
            nmtgEditBusy ||
            editVendorLoading ||
            !editVendorOptions.length
        "
        @click="toggleEditVendorPicker"
    >

        <span :class="{
            'nmtg-picker-placeholder':
                !nmtgEditForm.vendor_name
        }">

            {{
                editVendorLoading
                    ? 'Loading subcontractors...'
                    : nmtgEditForm.vendor_name ||
                      'Select subcontractor'
            }}

        </span>

        <i :class="editVendorOpen
            ? 'pi pi-chevron-up'
            : 'pi pi-chevron-down'">
        </i>

    </button>

    <div
        v-if="editVendorOpen"
        class="nmtg-stage-picker-panel"
    >

        <div class="nmtg-stage-picker-search">

            <i class="pi pi-search"></i>

            <input
                ref="editVendorSearchRef"
                v-model="editVendorQuery"
                type="search"
                placeholder="Search subcontractors..."
                aria-label="Search subcontractors"
                autocomplete="off"
            />

        </div>

        <div class="nmtg-stage-picker-options">

            <button
                v-for="name in editFilteredVendors"
                :key="name"
                type="button"
                class="nmtg-stage-picker-option"
                :class="{
                    selected:
                        nmtgEditForm.vendor_name === name
                }"
                :disabled="nmtgEditBusy"
                :aria-pressed="
                    nmtgEditForm.vendor_name === name
                "
                @click="selectEditVendor(name)"
            >

                <span>{{ name }}</span>

                <i
                    v-if="nmtgEditForm.vendor_name === name"
                    class="pi pi-check"
                ></i>

            </button>

            <div
                v-if="!editFilteredVendors.length"
                class="nmtg-stage-picker-empty"
            >
                No matching subcontractors.
            </div>

        </div>

    </div>

    <small
        v-if="editVendorError"
        class="nmtg-stage-sub-error"
    >
        {{ editVendorError }}
    </small>

    <button
        v-if="editVendorError && nmtgEditCanVendor()"
        type="button"
        class="nmtg-stage-vendor-retry"
        :disabled="nmtgEditBusy"
        @click="loadEditVendors"
    >
        Retry loading subcontractors
    </button>

</div>



        </div>

<label
            v-if="!nmtgEditDispatchOnly(nmtgEditOriginal)"
            class="wide"
        >

            <span>Remarks</span>

            <textarea
                v-model="nmtgEditForm.remarks"
                rows="4"
                :readonly="!nmtgEditCan('remarks')"
                :disabled="nmtgEditBusy"
                :class="{
                    'nmtg-edit-allowed':
                        nmtgEditCan('remarks')
                }"
            ></textarea>

        </label>

        

        

    </div>

    <p
        v-if="nmtgEditError"
        class="nmtg-native-edit-error"
        role="alert"
    >
        {{ nmtgEditError }}
    </p>

    <div class="nmtg-native-edit-actions">

        <button
            type="button"
            :disabled="nmtgEditBusy"
            class="nmtg-edit-cancel"
            @click="closeSidePanel"
        >
            Cancel
        </button>

        <button
            type="submit"
            class="nmtg-edit-save"
            :disabled="
                nmtgEditBusy ||
                !nmtgEditHasChanges
            "
        >

            <i :class="nmtgEditBusy
                ? 'pi pi-spin pi-spinner'
                : 'pi pi-save'"></i>

            {{ nmtgEditBusy
                ? 'Saving...'
                : 'Save Changes' }}

        </button>

    </div>

</form>



                    </template>


                    <!-- =====================================
                         STAGE PREVIEW
                    ====================================== -->

                    <template
                        v-else-if="
                            sideMode ===
                            'stage'
                        "
                    >

                        <div
                            v-if="
                                stageLoading
                            "
                            class="dvv-drawer-loading"
                        >

                            <ProgressSpinner
                                style="
                                    width: 34px;
                                    height: 34px
                                "
                            />

                            <span>
                                Loading current stage...
                            </span>

                        </div>


                        <template v-else>

                            <div class="dvv-sd-item">
                                <strong>{{ text(sideRow?.item_name) }}</strong>
                                <div class="dvv-sd-meta">
                                    <div><span>JC No</span><b>{{ text(sideRow?.job_card_no) }}</b></div>
                                    <div><span>Material</span><b>{{ text(sideRow?.material) }}</b></div>
                                    <div><span>SO No</span><b>{{ text(sideRow?.so_no) }}</b></div>
                                    <div><span>Days in Stage</span><b>{{ text(sideRow?.wip_stage_days) }}</b></div>
                                </div>
                            </div>

                            <div class="dvv-sf-row">
                                <label class="dvv-sf">
                                    <span>Planned Qty</span>
                                    <input type="text" :value="stagePlanned == null ? '' : stagePlanned" readonly />
                                </label>
                                <label class="dvv-sf">
                                    <span>Actual Qty</span>
                                    <input type="text" inputmode="numeric" v-model="stageForm.actual" />
                                </label>
                            </div>

                            <div v-if="stageIsRm" class="dvv-sf-rm">
                                <span>Raw Material Status</span>
                                <div>
                                    <button type="button" :class="{ on: stageForm.rm === 'testing' }"
                                        @click="stageForm.rm = stageForm.rm === 'testing' ? '' : 'testing'">Testing</button>
                                    <button type="button" :class="{ on: stageForm.rm === 'shortage' }"
                                        @click="stageForm.rm = stageForm.rm === 'shortage' ? '' : 'shortage'">Shortage</button>
                                </div>
                            </div>

                            <label class="dvv-sf">
                                <span>Stage change remark, optional</span>
                                <textarea rows="2" v-model="stageForm.remark" placeholder="Why is this moving?"></textarea>
                            </label>

                            <label class="dvv-sf-toggle">
                                <input type="checkbox" v-model="stageForm.sub" />
                                <span>Send next stage to subcontracting</span>
                            </label>

                            <div v-if="stageForm.sub" class="dvv-sf-sub">
                                <div class="dvv-sf">
                                    <span>Vendor</span>
                                    

    

    

<div
    class="nmtg-stage-picker"
    @click.stop
    @keydown.esc.stop.prevent="nmtgCloseVendorPicker"
>

    <button
        ref="nmtgVendorTriggerRef"
        type="button"
        class="nmtg-stage-picker-trigger"
        :aria-expanded="nmtgVendorOpen"
        :disabled="
            stageSaving ||
            nmtgStageVendorLoading ||
            !nmtgStageVendors.length
        "
        @click="nmtgToggleVendorPicker"
    >

        <span :class="{
            'nmtg-picker-placeholder': !stageForm.vendor
        }">

            {{
                nmtgStageVendorLoading
                    ? 'Loading subcontractors...'
                    : stageForm.vendor ||
                      'Select subcontractor'
            }}

        </span>

        <i :class="nmtgVendorOpen
            ? 'pi pi-chevron-up'
            : 'pi pi-chevron-down'">
        </i>

    </button>

    <div
        v-if="nmtgVendorOpen"
        class="nmtg-stage-picker-panel"
    >

        <div class="nmtg-stage-picker-search">

            <i class="pi pi-search"></i>

            <input
                ref="nmtgVendorSearchRef"
                v-model="nmtgVendorQuery"
                type="search"
                placeholder="Search subcontractors..."
                aria-label="Search subcontractors"
                autocomplete="off"
            />

        </div>

        <div
            class="nmtg-stage-picker-options"
            role="group"
            aria-label="Subcontractors"
        >

            <button
                v-for="name in nmtgVendorOptions"
                :key="name"
                type="button"
                class="nmtg-stage-picker-option"
                :class="{
                    selected: stageForm.vendor === name
                }"
                :aria-pressed="stageForm.vendor === name"
                :disabled="stageSaving"
                @click="nmtgSelectStageVendor(name)"
            >

                <span>{{ name }}</span>

                <i
                    v-if="stageForm.vendor === name"
                    class="pi pi-check"
                ></i>

            </button>

            <div
                v-if="!nmtgVendorOptions.length"
                class="nmtg-stage-picker-empty"
            >
                No matching subcontractors.
            </div>

        </div>

    </div>

</div>





    <small
        v-if="nmtgStageVendorError"
        class="nmtg-stage-sub-error"
    >
        {{ nmtgStageVendorError }}
    </small>

    <button
        v-if="nmtgStageVendorError"
        type="button"
        class="nmtg-stage-vendor-retry"
        :disabled="stageSaving"
        @click="nmtgLoadStageVendors"
    >
        Retry loading subcontractors
    </button>


                                </div>
                                <label class="dvv-sf">
                                    <span>Default Lead Days</span>
                                    

    <div class="nmtg-stage-auto-value">

        <strong>
            {{ nmtgStageLeadDays === null
                ? 'Not configured'
                : nmtgStageLeadDays + ' days' }}
        </strong>

        <small>From next process default days</small>

    </div>

    <small
        v-if="nmtgStageLeadDays === null"
        class="nmtg-stage-sub-error"
    >
        Configure the default lead days for
        {{ previewNextProcess }} before subcontracting.
    </small>


                                </label>
                                <div
        v-if="stageExpected"
        class="nmtg-stage-auto-value nmtg-stage-expected"
    >
        <small>Expected Completion Date</small>
        <strong>
            <i class="pi pi-calendar"></i>
            {{ stageExpected }}
        </strong>
        <small>Automatically calculated</small>
    </div>
                            </div>

                            <div class="dvv-rail-label">Processes</div>
                            <div class="dvv-rail">
                                <div v-for="(pname, i) in stageProcesses" :key="i" class="dvv-rail-step" :class="stageRailClass(i)">
                                    <span class="dvv-rail-n">P{{ i + 1 }}</span>
                                    <span class="dvv-rail-name">{{ pname }}</span>
                                    <span v-if="i === stageIdx" class="dvv-rail-tag">now</span>
                                    <span v-else-if="i === stageIdx + 1" class="dvv-rail-tag">next</span>
                                </div>
                            </div>

                            <button type="button" class="dvv-advance" :class="{ confirm: stageConfirm }"
                                :disabled="
        !previewNextProcess ||
        stageSaving ||
        (stageForm.sub && !nmtgStageSubcontractReady)
    " @click="submitStageChange">
                                <i :class="stageConfirm ? 'pi pi-exclamation-triangle' : 'pi pi-arrow-right'"></i>
                                <span v-if="stageSaving">Working...</span>
                                <span v-else-if="stageConfirm">Tap again to confirm</span>
                                <span v-else>Advance to {{ previewNextProcess || "no further stage" }}</span>
                            </button>

                            <button v-if="stageConfirm" type="button" class="dvv-advance-cancel" @click="stageConfirm = false">
                                Cancel
                            </button>



                        </template>

                    </template>


                    <!-- =====================================
                         PRIORITY PREVIEW
                    ====================================== -->

                    <template
                        v-else-if="
                            sideMode ===
                            'priority'
                        "
                    >

                        <div class="dvv-priority-preview">

                            <div
                                class="dvv-priority-large"
                                :class="{
                                    active:
                                        Number(
                                            sideRow
                                                ?.is_priority ||
                                            0
                                        )
                                }"
                            >

                                <i
                                    :class="
                                        Number(
                                            sideRow
                                                ?.is_priority ||
                                            0
                                        )
                                            ? 'pi pi-star-fill'
                                            : 'pi pi-star'
                                    "
                                ></i>

                            </div>


                            <h2>
                                {{
                                    Number(
                                        sideRow
                                            ?.is_priority ||
                                        0
                                    )
                                        ? 'Urgent Job Card'
                                        : 'Normal Priority'
                                }}
                            </h2>


                            <p>
                                Priority changing remains
                                on the original Data View
                                until this Vue screen is
                                approved.
                            </p>


                            <Button
                                label="Open Original Data View"
                                icon="pi pi-external-link"
                                @click="
                                    openOriginalPage
                                "
                            />

                        </div>

                    </template>

                </div>

            </aside>

        </div>


        <!-- =================================================
             WIP DETAIL MODAL
        ================================================== -->

        <div
            v-if="wipDetailOpen"
            class="dvv-modal-backdrop"
            @click.self="
                closeWipDetail
            "
        >

            <section class="dvv-wip-modal">

                <header>

                    <div>

                        <span>
                            Completed Process
                        </span>

                        <h2>
                            {{
                                wipDetailProcess
                            }}
                        </h2>

                        <p>
                            {{
                                formatDate(
                                    wipDetailDate
                                )
                            }}
                        </p>

                    </div>


                    <Button
                        icon="pi pi-times"
                        severity="secondary"
                        text
                        rounded
                        @click="
                            closeWipDetail
                        "
                    />

                </header>


                <div
                    v-if="
                        wipDetailLoading
                    "
                    class="dvv-modal-loading"
                >

                    <ProgressSpinner
                        style="
                            width: 34px;
                            height: 34px
                        "
                    />

                    Loading completed job cards...

                </div>


                <div
                    v-else
                    class="dvv-wip-detail-body"
                >

                    <div class="dvv-wip-detail-count">

                        <strong>
                            {{
                                wipDetailRows.length
                            }}
                        </strong>

                        record<span
                            v-if="
                                wipDetailRows.length !==
                                1
                            "
                        >s</span>

                    </div>


                    <div class="dvv-wip-detail-table-wrap">

                        

<NMTGStandardTable
    :columns="wipStandardDetailColumns"
    :rows="wipStandardDetailRows"
    row-key="__nmtgWipKey"
    :pagination="false"
    :column-controls="false"
    :client-side="false"
    external-toolbar
>
    <template #cell-job_card_no="{ row }">
        <button
            type="button"
            class="dvv-jc-link"
            @click.stop="
                search = row.job_card_no;
                closeWipDetail();
                switchTab('ppc');
            "
        >
            {{ text(row.job_card_no) }}
        </button>
    </template>
</NMTGStandardTable>



                    </div>

                </div>

            </section>

        </div>


        <!-- =================================================
             PILOT FOOTNOTE
        ================================================== -->

    

<Dialog
    :visible="deleteOpen"
    modal
    header="Delete Job Card"
    :closable="!deleteBusy"
    :closeOnEscape="!deleteBusy"
    :dismissableMask="false"
    :style="{
        width: '460px',
        maxWidth: 'calc(100vw - 24px)'
    }"
    @update:visible="value => {
        if (!value) closeJobCardDelete()
    }"
>
    <div style="font-family:IBM Plex Sans,sans-serif;font-size:14px">

        <p style="font-size:16px;font-weight:600">
            Job Card: {{ deleteTarget }}
        </p>

        <p class="nmtg-delete-warning" style="color:#b91c1c;line-height:1.5">
            This permanently deletes the entire Job Card
            and associated records. This action cannot be undone.
        </p>

        <label style="display:block;margin:16px 0 8px">
            Enter the Job Card number to confirm deletion.
        </label>

        <InputText
            v-model="deleteConfirmation"
            :disabled="deleteBusy"
            placeholder="Enter Job Card number"
            autocomplete="off"
            style="width:100%;font-size:14px"
        />

        <p v-if="deleteError" style="color:#b91c1c">
            {{ deleteError }}
        </p>

    </div>

    <template #footer>
        <Button
            label="Cancel"
            severity="secondary"
            outlined
            :disabled="deleteBusy"
            @click="closeJobCardDelete"
        />

        <Button
            label="Delete"
            severity="danger"
            icon="pi pi-trash"
            :loading="deleteBusy"
            :disabled="
                deleteBusy ||
                deleteConfirmation.trim() !== deleteTarget
            "
            @click="confirmJobCardDelete"
        />
    </template>
</Dialog>

</main>

</template>
