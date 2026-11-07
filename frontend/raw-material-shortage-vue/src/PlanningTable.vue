<template>

  <div class="dv-planning-table">

    <!-- ======================================================
         SEARCH / ACTION TOOLBAR
         Same structure as Data View Vue
         ====================================================== -->

    <div class="dv-table-toolbar-card">

      <div class="dv-table-toolbar">

        <div class="dv-global-search">

          <i
            class="fa fa-search"
            aria-hidden="true"
          ></i>


          <input
            v-model="search"
            type="text"
            :placeholder="searchPlaceholder"
            autocomplete="off"
          >


          <button
            v-if="search"
            type="button"
            class="dv-search-clear"
            title="Clear Search"
            @click="search = ''"
          >

            <i
              class="fa fa-times"
              aria-hidden="true"
            ></i>

          </button>

        </div>


        <div class="dv-toolbar-actions">

          <div class="dv-column-menu-wrap">

            <button
              type="button"
              class="dv-toolbar-btn"
              @click.stop="toggleColumnMenu"
            >

              <i
                class="fa fa-columns"
                aria-hidden="true"
              ></i>

              Columns

            </button>


            <div
              v-if="columnMenuOpen"
              class="dv-column-menu"
              @click.stop
            >

              <div class="dv-column-menu-head">

                <strong>
                  Visible Columns
                </strong>

                <span>
                  {{ visibleColumns.length }}
                  of
                  {{ columns.length }}
                </span>

              </div>


              <label
                v-for="column in columns"
                :key="column.key"
                class="dv-column-option"
              >

                <input
                  type="checkbox"
                  :checked="isColumnVisible(column.key)"
                  @change="
                    toggleColumn(
                      column.key,
                      $event.target.checked
                    )
                  "
                >

                <span>
                  {{ column.label }}
                </span>

              </label>


              <div class="dv-column-menu-footer">

                <button
                  type="button"
                  @click="showAllColumns"
                >
                  Show All
                </button>

              </div>

            </div>

          </div>


          <button
            type="button"
            class="dv-toolbar-btn"
            @click="exportCsv"
          >

            <i
              class="fa fa-download"
              aria-hidden="true"
            ></i>

            Export CSV

          </button>

        </div>

      </div>

    </div>


    <!-- ======================================================
         TABLE CARD
         Same hierarchy as Data View Vue
         ====================================================== -->

    <section class="dv-record-card">

      <div class="dv-record-head">

        <div class="dv-record-head-left">

          <strong>
            {{ resolvedTitle }}
          </strong>


          <span>
            {{ filteredSortedRows.length }}
            {{ countLabel }}
          </span>

        </div>


        <div class="dv-record-head-right">

          <span>
            {{ visibleColumns.length }}
            columns visible
          </span>

          <span class="dv-head-hint">
            Click column heading to sort
          </span>

        </div>

      </div>


      <!-- ====================================================
           TABLE
           ==================================================== -->

      <div class="dv-table-viewport">

        <table
          class="dv-data-table"
          :style="tableStyle"
        >

          <colgroup>

            <col
              v-for="column in visibleColumns"
              :key="column.key"
              :style="getColumnStyle(column)"
            >

          </colgroup>


          <thead>

            <tr>

              <th
                v-for="column in visibleColumns"
                :key="column.key"
                :class="
                  'align-'
                  +
                  (
                    column.align
                    ||
                    'left'
                  )
                "
                @click="toggleSort(column)"
              >

                <div class="dv-th-content">

                  <span class="dv-th-label">
                    {{ column.label }}
                  </span>


                  <span
                    v-if="
                      column.sortable
                      !==
                      false
                    "
                    class="dv-sort-icon"
                    :class="{
                      active:
                        sortKey
                        ===
                        column.key
                    }"
                  >

                    <i
                      :class="
                        sortIcon(
                          column
                        )
                      "
                      aria-hidden="true"
                    ></i>

                  </span>


                  <button
                    type="button"
                    class="dv-filter-btn"
                    :class="{
                      active:
                        isFiltered(
                          column.key
                        )
                    }"
                    title="Filter"
                    @click.stop="
                      openFilter(
                        column,
                        $event
                      )
                    "
                  >

                    <i
                      class="fa fa-filter"
                      aria-hidden="true"
                    ></i>

                  </button>

                </div>


                <span
                  class="dv-column-resizer"
                  title="Drag to resize"
                  @mousedown.stop.prevent="
                    startResize(
                      column,
                      $event
                    )
                  "
                  @dblclick.stop.prevent="
                    resetColumn(
                      column
                    )
                  "
                ></span>

              </th>

            </tr>

          </thead>


          <tbody>

            <tr
              v-for="(row, index) in visibleRows"
              :key="
                row.is_total
                  ? 'total'
                  : row.material
                    + '-'
                    + index
              "
              :class="{
                'dv-total-row':
                  row.is_total
              }"
            >

              <td
                v-for="column in visibleColumns"
                :key="column.key"
                :class="[
                  'align-'
                  +
                  (
                    column.align
                    ||
                    'left'
                  ),

                  {
                    'dv-material-cell':
                      column.key
                      ===
                      'material',

                    'dv-numeric-cell':
                      column.numeric,

                    'dv-shortage-cell':
                      purchase
                      &&
                      column.key
                      ===
                      'shortage_display'
                      &&
                      row.has_shortage
                      &&
                      !row.is_total,

                    'dv-no-shortage-cell':
                      purchase
                      &&
                      column.key
                      ===
                      'shortage_display'
                      &&
                      !row.has_shortage
                      &&
                      !row.is_total
                  }
                ]"
              >

                <!-- ==========================================
                     ERP STOCK
                     ========================================== -->

                <template
                  v-if="
                    purchase
                    &&
                    column.key
                    ===
                    'erp_stock_display'
                  "
                >

                  <div
                    v-if="!row.is_total"
                    class="dv-inline-edit"
                  >

                    <strong>
                      {{
                        row.erp_stock_display
                        ||
                        row.erp_stock
                        ||
                        "0"
                      }}
                    </strong>


                    <button
                      v-if="
                        canEdit
                        &&
                        row.stock_editable
                      "
                      type="button"
                      title="Edit ERP Stock"
                      @click.stop="
                        emit(
                          'edit',
                          row,
                          'stock'
                        )
                      "
                    >

                      <i
                        class="fa fa-pencil"
                        aria-hidden="true"
                      ></i>

                    </button>

                  </div>

                </template>


                <!-- ==========================================
                     REMARK
                     ========================================== -->

                <template
                  v-else-if="
                    purchase
                    &&
                    column.key
                    ===
                    'planning_remark'
                  "
                >

                  <div
                    v-if="!row.is_total"
                    class="dv-inline-remark"
                  >

                    <span
                      :class="{
                        empty:
                          !row.planning_remark
                      }"
                      :title="
                        row.planning_remark
                        ||
                        'Add remark'
                      "
                    >

                      {{
                        row.planning_remark
                        ||
                        "Add remark"
                      }}

                    </span>


                    <button
                      v-if="
                        canEdit
                        &&
                        row.stock_editable
                      "
                      type="button"
                      title="Edit Remark"
                      @click.stop="
                        emit(
                          'edit',
                          row,
                          'remark'
                        )
                      "
                    >

                      <i
                        class="fa fa-pencil"
                        aria-hidden="true"
                      ></i>

                    </button>

                  </div>

                </template>


                <!-- ==========================================
                     CHANGE HISTORY
                     ========================================== -->

                <template
                  v-else-if="
                    purchase
                    &&
                    column.key
                    ===
                    'erp_stock_edit_display'
                  "
                >

                  <div
                    v-if="
                      !row.is_total
                      &&
                      row.erp_stock_edit
                    "
                    class="dv-change-history"
                  >

                    <strong>

                      {{
                        row.erp_stock_edit.old_stock
                      }}

                      ->

                      {{
                        row.erp_stock_edit.new_stock
                      }}

                    </strong>


                    <span
                      :class="{
                        positive:
                          row.erp_stock_edit.change_positive,

                        negative:
                          row.erp_stock_edit.change_negative
                      }"
                    >

                      {{
                        row.erp_stock_edit.change_display
                      }}

                    </span>


                    <small>
                      {{
                        row.erp_stock_edit.edited_by_name
                        ||
                        "-"
                      }}
                    </small>


                    <small>
                      {{
                        row.erp_stock_edit.edited_at_display
                        ||
                        "-"
                      }}
                    </small>

                  </div>


                  <span
                    v-else-if="!row.is_total"
                    class="dv-muted"
                  >
                    -
                  </span>

                </template>


                <!-- ==========================================
                     NORMAL CELL
                     ========================================== -->

                <template v-else>

                  {{
                    displayValue(
                      row,
                      column
                    )
                  }}

                </template>

              </td>

            </tr>


            <tr v-if="visibleRows.length === 0">

              <td
                :colspan="visibleColumns.length"
                class="dv-empty-row"
              >

                <i
                  class="fa fa-search"
                  aria-hidden="true"
                ></i>

                No matching material found.

              </td>

            </tr>

          </tbody>

        </table>

      </div>


      <!-- ====================================================
           FOOTER / PAGINATION
           Same structure as Data View Vue
           ==================================================== -->

      <footer class="dv-table-footer">

        <div class="dv-showing">

          <template
            v-if="filteredSortedRows.length"
          >

            Showing

            <strong>
              {{ rowStart }}
              -
              {{ rowEnd }}
            </strong>

            of

            <strong>
              {{ filteredSortedRows.length }}
            </strong>

          </template>


          <template v-else>
            No records
          </template>

        </div>


        <div class="dv-pagination">

          <label>
            Rows
          </label>


          <select
            v-model.number="perPage"
          >

            <option :value="25">
              25
            </option>

            <option :value="50">
              50
            </option>

            <option :value="100">
              100
            </option>

            <option :value="200">
              200
            </option>

          </select>


          <button
            type="button"
            class="dv-page-btn"
            :disabled="currentPage <= 1"
            title="Previous Page"
            @click="
              goPage(
                currentPage - 1
              )
            "
          >

            <i
              class="fa fa-chevron-left"
              aria-hidden="true"
            ></i>

          </button>


          <span class="dv-page-status">

            Page
            {{ currentPage }}
            of
            {{ totalPages }}

          </span>


          <button
            type="button"
            class="dv-page-btn"
            :disabled="
              currentPage
              >=
              totalPages
            "
            title="Next Page"
            @click="
              goPage(
                currentPage + 1
              )
            "
          >

            <i
              class="fa fa-chevron-right"
              aria-hidden="true"
            ></i>

          </button>

        </div>

      </footer>

    </section>


    <!-- ======================================================
         EXCEL STYLE FILTER
         ====================================================== -->

    <Teleport to="body">

      <div
        v-if="filterColumn"
        class="dv-excel-filter"
        :style="filterPosition"
        @click.stop
      >

        <div class="dv-excel-filter-head">

          <strong>
            {{ filterColumn.label }}
          </strong>

          <button
            type="button"
            @click="closeFilter"
          >

            <i
              class="fa fa-times"
              aria-hidden="true"
            ></i>

          </button>

        </div>


        <div class="dv-excel-filter-search">

          <i
            class="fa fa-search"
            aria-hidden="true"
          ></i>

          <input
            v-model="filterSearch"
            type="text"
            placeholder="Search values..."
            autocomplete="off"
          >

        </div>


        <div class="dv-excel-filter-quick">

          <button
            type="button"
            @click="selectAllFilterValues"
          >
            Select All
          </button>


          <button
            type="button"
            @click="clearAllFilterValues"
          >
            Clear All
          </button>

        </div>


        <div class="dv-excel-filter-values">

          <label
            v-for="value in menuValues"
            :key="value"
          >

            <input
              type="checkbox"
              :checked="
                draftValues.includes(
                  value
                )
              "
              @change="
                toggleDraft(
                  value,
                  $event.target.checked
                )
              "
            >

            <span :title="value">
              {{ value }}
            </span>

          </label>


          <div
            v-if="menuValues.length === 0"
            class="dv-filter-empty"
          >
            No values found.
          </div>

        </div>


        <div class="dv-excel-filter-footer">

          <button
            type="button"
            class="secondary"
            @click="resetFilter"
          >
            Reset
          </button>


          <button
            type="button"
            class="primary"
            @click="applyFilter"
          >
            Apply
          </button>

        </div>

      </div>

    </Teleport>

  </div>

</template>


<script setup>

import {
  computed,
  onBeforeUnmount,
  onMounted,
  reactive,
  ref,
  watch
} from "vue";


const props =
  defineProps({
    tableId: {
      type:
        String,

      required:
        true
    },

    title: {
      type:
        String,

      default:
        ""
    },

    columns: {
      type:
        Array,

      required:
        true
    },

    rows: {
      type:
        Array,

      default:
        function () {
          return [];
        }
    },

    searchPlaceholder: {
      type:
        String,

      default:
        "Search..."
    },

    countLabel: {
      type:
        String,

      default:
        "records"
    },

    purchase: {
      type:
        Boolean,

      default:
        false
    },

    canEdit: {
      type:
        Boolean,

      default:
        false
    }
  });


const emit =
  defineEmits([
    "edit"
  ]);


const search =
  ref("");


const perPage =
  ref(50);


const currentPage =
  ref(1);


const sortKey =
  ref("");


const sortDirection =
  ref("asc");


const filterState =
  reactive({});


const filterColumn =
  ref(null);


const filterSearch =
  ref("");


const draftValues =
  ref([]);


const filterPosition =
  reactive({
    top:
      "0px",

    left:
      "0px"
  });


const columnMenuOpen =
  ref(false);


const hiddenColumns =
  ref([]);


const widths =
  reactive({});


const widthStorageKey =
  "rmDataViewWidths_"
  +
  props.tableId;


const columnStorageKey =
  "rmDataViewColumns_"
  +
  props.tableId;


let resizeCleanup =
  null;


const resolvedTitle =
  computed(
    function () {

      if (props.title) {

        return props.title;
      }


      if (
        props.tableId.includes(
          "cutting"
        )
      ) {

        return "Cutting Pending";
      }


      if (
        props.tableId.includes(
          "rawMaterial"
        )
      ) {

        return "Purchase Planning";
      }


      return "Raw Material Planning";

    }
  );


const visibleColumns =
  computed(
    function () {

      return props.columns.filter(
        function (column) {

          return !hiddenColumns
            .value
            .includes(
              column.key
            );

        }
      );

    }
  );


const normalRows =
  computed(
    function () {

      return props.rows.filter(
        function (row) {

          return !row.is_total;
        }
      );

    }
  );


const totalRow =
  computed(
    function () {

      return props.rows.find(
        function (row) {

          return Boolean(
            row.is_total
          );

        }
      )
      ||
      null;

    }
  );


function cleanValue(
  value
) {

  const text =
    String(
      value ?? ""
    )
      .replace(
        /\s+/g,
        " "
      )
      .trim();


  return (
    text
    ||
    "(Blank)"
  );
}


function displayValue(
  row,
  column
) {

  if (
    row.is_total
    &&
    (
      column.key
      ===
      "days_in_stage"
      ||
      column.key
      ===
      "sr"
    )
  ) {

    return "";
  }


  const value =
    row[
      column.key
    ];


  if (
    value === null
    ||
    value === undefined
  ) {

    return "";
  }


  return value;
}


function filterValue(
  row,
  column
) {

  if (
    column.key
    ===
    "erp_stock_edit_display"
  ) {

    return cleanValue(
      row.erp_stock_edit_display
    );
  }


  return cleanValue(
    displayValue(
      row,
      column
    )
  );
}


function rowMatchesFilter(
  row
) {

  for (
    const column
    of props.columns
  ) {

    const selected =
      filterState[
        column.key
      ];


    if (
      !Array.isArray(selected)
      ||
      selected.length === 0
    ) {

      continue;
    }


    const value =
      filterValue(
        row,
        column
      );


    if (
      !selected.includes(
        value
      )
    ) {

      return false;
    }
  }


  return true;
}


function rowMatchesSearch(
  row
) {

  const query =
    String(
      search.value || ""
    )
      .trim()
      .toLowerCase();


  if (!query) {

    return true;
  }


  const haystack =
    props.columns.map(
      function (column) {

        return filterValue(
          row,
          column
        );

      }
    )
      .join(" ")
      .toLowerCase();


  return haystack.includes(
    query
  );
}


const filteredRows =
  computed(
    function () {

      return normalRows.value.filter(
        function (row) {

          return (
            rowMatchesFilter(
              row
            )
            &&
            rowMatchesSearch(
              row
            )
          );

        }
      );

    }
  );


function sortComparable(
  value
) {

  const raw =
    String(
      value ?? ""
    )
      .replace(
        /,/g,
        ""
      )
      .trim();


  if (
    raw !== ""
    &&
    /^-?\d+(\.\d+)?$/.test(
      raw
    )
  ) {

    return {
      type:
        "number",

      value:
        Number(raw)
    };
  }


  return {
    type:
      "text",

    value:
      raw.toLowerCase()
  };
}


const filteredSortedRows =
  computed(
    function () {

      const rows =
        [...filteredRows.value];


      if (!sortKey.value) {

        return rows;
      }


      const column =
        props.columns.find(
          function (item) {

            return item.key
            ===
            sortKey.value;

          }
        );


      if (!column) {

        return rows;
      }


      rows.sort(
        function (
          left,
          right
        ) {

          const a =
            sortComparable(
              displayValue(
                left,
                column
              )
            );


          const b =
            sortComparable(
              displayValue(
                right,
                column
              )
            );


          let result =
            0;


          if (
            a.type ===
            "number"
            &&
            b.type ===
            "number"
          ) {

            result =
              a.value - b.value;

          } else {

            result =
              String(
                a.value
              ).localeCompare(
                String(
                  b.value
                ),
                undefined,
                {
                  numeric:
                    true,

                  sensitivity:
                    "base"
                }
              );
          }


          return (
            sortDirection.value
            ===
            "desc"
          )
            ? -result
            : result;

        }
      );


      return rows;

    }
  );


const totalPages =
  computed(
    function () {

      return Math.max(
        1,
        Math.ceil(
          filteredSortedRows
            .value
            .length
          /
          perPage.value
        )
      );

    }
  );


const paginatedRows =
  computed(
    function () {

      const start =
        (
          currentPage.value - 1
        )
        *
        perPage.value;


      return filteredSortedRows
        .value
        .slice(
          start,
          start + perPage.value
        );

    }
  );


const visibleRows =
  computed(
    function () {

      if (
        currentPage.value === 1
        &&
        totalRow.value
      ) {

        return [
          totalRow.value,
          ...paginatedRows.value
        ];
      }


      return paginatedRows.value;

    }
  );


const rowStart =
  computed(
    function () {

      if (
        filteredSortedRows
          .value
          .length === 0
      ) {

        return 0;
      }


      return (
        (
          currentPage.value - 1
        )
        *
        perPage.value
      )
      +
      1;

    }
  );


const rowEnd =
  computed(
    function () {

      return Math.min(
        currentPage.value
        *
        perPage.value,

        filteredSortedRows
          .value
          .length
      );

    }
  );


function goPage(
  page
) {

  const target =
    Math.max(
      1,
      Math.min(
        Number(page) || 1,
        totalPages.value
      )
    );


  currentPage.value =
    target;
}


function toggleSort(
  column
) {

  if (
    column.sortable
    ===
    false
  ) {

    return;
  }


  if (
    sortKey.value
    ===
    column.key
  ) {

    sortDirection.value =
      (
        sortDirection.value
        ===
        "asc"
      )
        ? "desc"
        : "asc";

  } else {

    sortKey.value =
      column.key;


    sortDirection.value =
      "asc";
  }


  currentPage.value =
    1;
}


function sortIcon(
  column
) {

  if (
    sortKey.value
    !==
    column.key
  ) {

    return "fa fa-sort";
  }


  return (
    sortDirection.value
    ===
    "asc"
  )
    ? "fa fa-sort-asc"
    : "fa fa-sort-desc";
}


function allFilterValues(
  column
) {

  const values =
    new Set();


  normalRows.value.forEach(
    function (row) {

      values.add(
        filterValue(
          row,
          column
        )
      );

    }
  );


  return Array.from(
    values
  ).sort(
    function (
      left,
      right
    ) {

      return left.localeCompare(
        right,
        undefined,
        {
          numeric:
            true,

          sensitivity:
            "base"
        }
      );

    }
  );
}


const menuValues =
  computed(
    function () {

      if (!filterColumn.value) {

        return [];
      }


      const values =
        allFilterValues(
          filterColumn.value
        );


      const query =
        String(
          filterSearch.value || ""
        )
          .trim()
          .toLowerCase();


      if (!query) {

        return values;
      }


      return values.filter(
        function (value) {

          return value
            .toLowerCase()
            .includes(
              query
            );

        }
      );

    }
  );


function isFiltered(
  key
) {

  return (
    Array.isArray(
      filterState[key]
    )
    &&
    filterState[key].length > 0
  );
}


function openFilter(
  column,
  event
) {

  columnMenuOpen.value =
    false;


  filterColumn.value =
    column;


  filterSearch.value =
    "";


  const all =
    allFilterValues(
      column
    );


  const existing =
    filterState[
      column.key
    ];


  draftValues.value =
    Array.isArray(existing)
      ? [...existing]
      : [...all];


  const rect =
    event.currentTarget
      .getBoundingClientRect();


  const width =
    300;


  let left =
    rect.left;


  if (
    left + width
    >
    window.innerWidth - 12
  ) {

    left =
      window.innerWidth
      -
      width
      -
      12;
  }


  left =
    Math.max(
      12,
      left
    );


  let top =
    rect.bottom + 7;


  if (
    top + 410
    >
    window.innerHeight
  ) {

    top =
      Math.max(
        12,
        rect.top - 415
      );
  }


  filterPosition.left =
    left + "px";


  filterPosition.top =
    top + "px";
}


function closeFilter() {

  filterColumn.value =
    null;


  filterSearch.value =
    "";


  draftValues.value =
    [];
}


function toggleDraft(
  value,
  checked
) {

  const next =
    [...draftValues.value];


  const index =
    next.indexOf(
      value
    );


  if (
    checked
    &&
    index < 0
  ) {

    next.push(
      value
    );
  }


  if (
    !checked
    &&
    index >= 0
  ) {

    next.splice(
      index,
      1
    );
  }


  draftValues.value =
    next;
}


function selectAllFilterValues() {

  if (!filterColumn.value) {

    return;
  }


  draftValues.value =
    allFilterValues(
      filterColumn.value
    );
}


function clearAllFilterValues() {

  draftValues.value =
    [];
}


function applyFilter() {

  if (!filterColumn.value) {

    return;
  }


  const column =
    filterColumn.value;


  const all =
    allFilterValues(
      column
    );


  if (
    draftValues.value.length
    ===
    all.length
  ) {

    delete filterState[
      column.key
    ];

  } else {

    filterState[
      column.key
    ] =
      [...draftValues.value];
  }


  currentPage.value =
    1;


  closeFilter();
}


function resetFilter() {

  if (
    filterColumn.value
  ) {

    delete filterState[
      filterColumn.value.key
    ];
  }


  currentPage.value =
    1;


  closeFilter();
}


function toggleColumnMenu() {

  closeFilter();


  columnMenuOpen.value =
    !columnMenuOpen.value;
}


function isColumnVisible(
  key
) {

  return !hiddenColumns
    .value
    .includes(
      key
    );
}


function toggleColumn(
  key,
  checked
) {

  const hidden =
    [...hiddenColumns.value];


  const index =
    hidden.indexOf(
      key
    );


  if (
    checked
    &&
    index >= 0
  ) {

    hidden.splice(
      index,
      1
    );
  }


  if (
    !checked
    &&
    index < 0
  ) {

    if (
      visibleColumns
        .value
        .length <= 1
    ) {

      return;
    }


    hidden.push(
      key
    );
  }


  hiddenColumns.value =
    hidden;


  saveColumnState();
}


function showAllColumns() {

  hiddenColumns.value =
    [];


  saveColumnState();
}


function saveColumnState() {

  try {

    localStorage.setItem(
      columnStorageKey,
      JSON.stringify(
        hiddenColumns.value
      )
    );

  } catch (_) {

  }
}


function loadColumnState() {

  try {

    const raw =
      localStorage.getItem(
        columnStorageKey
      );


    if (!raw) {

      return;
    }


    const saved =
      JSON.parse(
        raw
      );


    if (
      Array.isArray(saved)
    ) {

      hiddenColumns.value =
        saved.filter(
          function (key) {

            return props.columns.some(
              function (column) {

                return column.key
                ===
                key;

              }
            );

          }
        );
    }

  } catch (_) {

  }
}


function getWidth(
  column
) {

  const stored =
    Number(
      widths[
        column.key
      ]
    );


  if (
    Number.isFinite(stored)
    &&
    stored >= 70
  ) {

    return stored;
  }


  return Number(
    column.width || 140
  );
}


function getColumnStyle(
  column
) {

  const width =
    getWidth(
      column
    );


  return {
    width:
      width + "px",

    minWidth:
      width + "px",

    maxWidth:
      width + "px"
  };
}


const tableStyle =
  computed(
    function () {

      const width =
        visibleColumns.value.reduce(
          function (
            total,
            column
          ) {

            return (
              total
              +
              getWidth(
                column
              )
            );

          },
          0
        );


      return {
        width:
          Math.max(
            width,
            1050
          )
          +
          "px",

        minWidth:
          "100%"
      };

    }
  );


function saveWidths() {

  try {

    localStorage.setItem(
      widthStorageKey,
      JSON.stringify(
        widths
      )
    );

  } catch (_) {

  }
}


function loadWidths() {

  try {

    const raw =
      localStorage.getItem(
        widthStorageKey
      );


    if (!raw) {

      return;
    }


    const saved =
      JSON.parse(
        raw
      );


    if (
      saved
      &&
      typeof saved ===
      "object"
    ) {

      Object.assign(
        widths,
        saved
      );
    }

  } catch (_) {

  }
}


function startResize(
  column,
  event
) {

  const startX =
    event.clientX;


  const startWidth =
    getWidth(
      column
    );


  document.body.classList.add(
    "dv-column-resizing"
  );


  function onMove(
    moveEvent
  ) {

    widths[
      column.key
    ] =
      Math.max(
        70,
        startWidth
        +
        (
          moveEvent.clientX
          -
          startX
        )
      );
  }


  function onUp() {

    document.body.classList.remove(
      "dv-column-resizing"
    );


    document.removeEventListener(
      "mousemove",
      onMove
    );


    document.removeEventListener(
      "mouseup",
      onUp
    );


    saveWidths();


    resizeCleanup =
      null;
  }


  resizeCleanup =
    onUp;


  document.addEventListener(
    "mousemove",
    onMove
  );


  document.addEventListener(
    "mouseup",
    onUp
  );
}


function resetColumn(
  column
) {

  delete widths[
    column.key
  ];


  saveWidths();
}


function csvEscape(
  value
) {

  const text =
    String(
      value ?? ""
    );


  return (
    '"'
    +
    text.replace(
      /"/g,
      '""'
    )
    +
    '"'
  );
}


function exportCsv() {

  const columns =
    visibleColumns.value;


  const lines =
    [];


  lines.push(
    columns.map(
      function (column) {

        return csvEscape(
          column.label
        );

      }
    ).join(",")
  );


  filteredSortedRows.value.forEach(
    function (row) {

      lines.push(
        columns.map(
          function (column) {

            return csvEscape(
              filterValue(
                row,
                column
              )
            );

          }
        ).join(",")
      );

    }
  );


  const csv =
    lines.join(
      "\r\n"
    );


  const blob =
    new Blob(
      [csv],
      {
        type:
          "text/csv;charset=utf-8"
      }
    );


  const url =
    URL.createObjectURL(
      blob
    );


  const link =
    document.createElement(
      "a"
    );


  link.href =
    url;


  link.download =
    resolvedTitle.value
      .toLowerCase()
      .replace(
        /[^a-z0-9]+/g,
        "_"
      )
    +
    ".csv";


  document.body.appendChild(
    link
  );


  link.click();


  link.remove();


  URL.revokeObjectURL(
    url
  );
}


function documentClick() {

  columnMenuOpen.value =
    false;


  closeFilter();
}


function documentKeydown(
  event
) {

  if (
    event.key
    ===
    "Escape"
  ) {

    columnMenuOpen.value =
      false;


    closeFilter();
  }
}


watch(
  search,
  function () {

    currentPage.value =
      1;
  }
);


watch(
  perPage,
  function () {

    currentPage.value =
      1;
  }
);


watch(
  totalPages,
  function (
    pages
  ) {

    if (
      currentPage.value
      >
      pages
    ) {

      currentPage.value =
        pages;
    }
  }
);


onMounted(
  function () {

    loadWidths();


    loadColumnState();


    document.addEventListener(
      "click",
      documentClick
    );


    document.addEventListener(
      "keydown",
      documentKeydown
    );

  }
);


onBeforeUnmount(
  function () {

    document.removeEventListener(
      "click",
      documentClick
    );


    document.removeEventListener(
      "keydown",
      documentKeydown
    );


    if (resizeCleanup) {

      resizeCleanup();
    }

  }
);

</script>