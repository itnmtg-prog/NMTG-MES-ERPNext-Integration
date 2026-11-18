<template>

  <div class="ps-root">

    <div
      v-if="!jobCardNo"
      class="ps-idle"
    >
      Fetch a job card first
    </div>


    <div
      v-else-if="loading"
      class="ps-idle"
    >
      Loading the route...
    </div>


    <div
      v-else-if="error"
      class="ps-error"
    >
      {{ error }}
    </div>


    <div v-else class="ps-body">

      <input
        v-model="search"
        class="ps-search"
        type="text"
        placeholder="Search a process"
      >

      <div class="ps-list">

        <div
          v-if="routeRows.length"
          class="ps-group"
        >
          On this job card
        </div>

        <button
          v-for="row in routeRows"
          :key="'r-' + row.position + row.process_name"
          type="button"
          class="ps-item"
          :class="{
            picked: picked === row.process_name,
            blocked: !row.selectable
          }"
          :disabled="!row.selectable"
          @click="choose(row.process_name, 'route')"
        >

          <span class="ps-pos">{{ row.position }}</span>

          <span class="ps-name">{{ row.process_name }}</span>

          <span
            v-if="Number(row.stage_qty) > 0"
            class="ps-qty"
          >
            {{ row.stage_qty }} pcs
          </span>

          <span class="ps-state" :class="row.state">
            {{ stateLabel(row) }}
          </span>

        </button>


        <div
          v-if="addRows.length"
          class="ps-group"
        >
          Add to route
        </div>

        <button
          v-for="name in addRows"
          :key="'a-' + name"
          type="button"
          class="ps-item"
          :class="{ picked: picked === name }"
          @click="choose(name, 'add')"
        >

          <span class="ps-pos">+</span>

          <span class="ps-name">{{ name }}</span>

          <span class="ps-state pending">not on route</span>

        </button>


        <div
          v-if="!routeRows.length && !addRows.length"
          class="ps-idle"
        >
          No process is available to you on this job card.
        </div>

      </div>

    </div>

  </div>

</template>


<script setup>

import { computed, ref, watch } from "vue";
import { api } from "../api.js";


const props = defineProps({
  jobCardNo: {
    type: String,
    default: ""
  }
});


const emit = defineEmits(["picked"]);


const loading = ref(false);
const error = ref("");
const search = ref("");
const picked = ref("");
const route = ref([]);
const addOptions = ref([]);
const currentProcess = ref("");


function matches(name) {
  const q = search.value.trim().toLowerCase();

  if (!q) {
    return true;
  }

  return String(name || "").toLowerCase().indexOf(q) >= 0;
}


const routeRows = computed(function () {
  return route.value.filter(function (row) {
    return matches(row.process_name);
  });
});


const addRows = computed(function () {
  return addOptions.value.filter(matches);
});


function stateLabel(row) {
  if (row.is_subcontract) {
    return "subcontract";
  }

  if (row.state === "completed") {
    return "done";
  }

  if (row.state === "current") {
    return "current";
  }

  return "pending";
}


function choose(name, kind) {
  picked.value = name;

  const row = route.value.find(function (item) {
    return item.process_name === name;
  });

  emit("picked", {
    process_name: name,
    kind: kind,
    on_route: Boolean(row),
    stage_qty: row ? Number(row.stage_qty || 0) : 0,
    current_process: currentProcess.value
  });
}


async function load() {
  picked.value = "";
  route.value = [];
  addOptions.value = [];
  error.value = "";

  emit("picked", null);

  if (!props.jobCardNo) {
    return;
  }

  loading.value = true;

  try {
    const data = await api.processOptions(props.jobCardNo);

    route.value = Array.isArray(data.route)
      ? data.route
      : [];

    addOptions.value = Array.isArray(data.add_options)
      ? data.add_options
      : [];

    currentProcess.value = String(
      data.current_process || data.wip_status || ""
    );

  } catch (e) {
    error.value = e.message;

  } finally {
    loading.value = false;
  }
}


watch(
  function () { return props.jobCardNo; },
  function () { load(); },
  { immediate: true }
);

</script>


<style scoped>

.ps-root { min-width: 0; }

.ps-idle,
.ps-error {
  padding: 10px 2px;
  font-size: 9px;
  color: #94a1ad;
}

.ps-error { color: #d63c3c; }

.ps-search {
  box-sizing: border-box;
  width: 100%;
  height: 32px;
  margin-bottom: 7px;
  padding: 0 10px;
  color: #27343e;
  background: #ffffff;
  border: 1px solid #d8e0e6;
  border-radius: 6px;
  outline: 0;
  font-family: inherit;
  font-size: 10px;
}

.ps-search:focus {
  border-color: #4a97e8;
  box-shadow: 0 0 0 3px rgba(45, 135, 226, .1);
}

.ps-list {
  max-height: 232px;
  overflow-y: auto;
  border: 1px solid #e3e8ec;
  border-radius: 7px;
  background: #ffffff;
}

.ps-group {
  padding: 7px 10px 5px;
  color: #8a97a2;
  background: #f7f9fb;
  border-bottom: 1px solid #eef2f5;
  font-size: 7px;
  font-weight: 700;
  letter-spacing: .7px;
  text-transform: uppercase;
}

.ps-item {
  width: 100%;
  display: grid;
  grid-template-columns: 24px minmax(0, 1fr) auto auto;
  align-items: center;
  gap: 8px;
  padding: 9px 10px;
  color: #2b3640;
  background: transparent;
  border: 0;
  border-bottom: 1px solid #f1f4f6;
  font-family: inherit;
  font-size: 10px;
  text-align: left;
  cursor: pointer;
}

.ps-item:hover:not(:disabled) { background: #f4f8fd; }

.ps-item.picked {
  color: #0f4ea0;
  background: #e8f2fe;
  font-weight: 650;
}

.ps-item.blocked {
  color: #a9b4bd;
  cursor: not-allowed;
}

.ps-pos {
  color: #8a97a2;
  font-size: 8px;
  font-weight: 700;
  text-align: center;
}

.ps-name {
  overflow: hidden;
  white-space: nowrap;
  text-overflow: ellipsis;
}

.ps-qty {
  padding: 2px 6px;
  color: #166a45;
  background: #e8f7ef;
  border-radius: 4px;
  font-size: 8px;
  font-weight: 700;
}

.ps-state {
  padding: 2px 6px;
  border-radius: 4px;
  font-size: 7px;
  font-weight: 700;
  letter-spacing: .3px;
  text-transform: uppercase;
}

.ps-state.completed { color: #6b7883; background: #eef1f4; }
.ps-state.current { color: #0f4ea0; background: #e3eefc; }
.ps-state.pending { color: #8a6d1f; background: #fdf4e3; }

</style>