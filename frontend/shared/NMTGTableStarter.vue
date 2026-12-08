<!-- NMTG_STANDARD_TABLE_STARTER_V1
  Copy this wrapper's usage pattern; do not copy the shared table library.
  The parent owns data fetching and server-side state.
-->
<script setup>
import NMTGStandardTable from "./NMTGStandardTable.vue";

defineProps({
  title: { type: String, required: true },
  columns: { type: Array, required: true },
  rows: { type: Array, default: () => [] },
  rowKey: { type: [String, Function], required: true },
  preferenceKey: { type: String, required: true },
  clientSide: { type: Boolean, default: false },
  total: { type: Number, default: undefined },
  page: { type: Number, default: 1 },
  pageSize: { type: Number, default: 25 },
  loading: { type: Boolean, default: false },
  error: { type: String, default: "" },
  sort: { type: Object, default: null },
  activeFilters: { type: Array, default: () => [] },
  mobileColumns: { type: Array, default: null }
});

defineEmits([
  "sort",
  "filter",
  "page-change",
  "page-size-change",
  "row-click"
]);
</script>

<template>
  <NMTGStandardTable
    :title="title"
    :columns="columns"
    :rows="rows"
    :row-key="rowKey"
    :preference-key="preferenceKey"
    :client-side="clientSide"
    :total="total"
    :page="page"
    :page-size="pageSize"
    :loading="loading"
    :error="error"
    :sort="sort"
    :active-filters="activeFilters"
    :mobile-columns="mobileColumns"
    show-table-info
    @sort="$emit('sort', $event)"
    @filter="(...args) => $emit('filter', ...args)"
    @page-change="$emit('page-change', $event)"
    @page-size-change="$emit('page-size-change', $event)"
    @row-click="$emit('row-click', $event)"
  >
    <template #toolbar><slot name="toolbar" /></template>
    <template #cell-default="slotProps">
      <slot name="cell-default" v-bind="slotProps" />
    </template>
  </NMTGStandardTable>
</template>
