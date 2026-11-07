<template>

  <div class="lg-root">

    <div class="lg-bar">

      <div class="lg-status" :class="statusKind">
        {{ statusText }}
      </div>

      <div class="lg-bar-right">

        <span class="lg-total">
          Total {{ totalMinutes }} min
        </span>

        <button
          type="button"
          class="lg-save"
          :disabled="!runId || saving"
          @click="save"
        >
          {{ saving ? "Saving..." : "Save Losses" }}
        </button>

      </div>

    </div>


    <div
      v-if="!runId"
      class="lg-empty"
    >
      <strong>No active job on this machine</strong>
      <span>Start a job card to record losses.</span>
    </div>


    <div
      v-else
      ref="gridRef"
      class="lg-grid"
    >

      <label
        v-for="(item, index) in master"
        :key="item.loss_code"
        class="lg-cell"
        :class="{ filled: Number(values[item.loss_code]) > 0 }"
      >

        <span class="lg-code">
          {{ item.loss_code }}
        </span>

        <span class="lg-name">
          {{ item.loss_name }}
        </span>

        <span class="lg-input">

          <input
            :ref="el => setInputRef(el, index)"
            v-model="values[item.loss_code]"
            type="number"
            min="0"
            step="1"
            inputmode="numeric"
            placeholder=""
            @keydown="onKey($event, index)"
          >

          <em>min</em>

        </span>

      </label>

    </div>

  </div>

</template>


<script setup>

import {
  computed,
  nextTick,
  onBeforeUnmount,
  onMounted,
  reactive,
  ref,
  watch
} from "vue";

import { api } from "../api.js";


const props = defineProps({
  runId: {
    type: [Number, null],
    default: null
  }
});


const master = ref([]);
const values = reactive({});
const inputs = ref([]);
const gridRef = ref(null);
const cols = ref(3);
const saving = ref(false);
const statusText = ref("Loading loss master...");
const statusKind = ref("info");


const totalMinutes = computed(function () {
  let sum = 0;

  Object.keys(values).forEach(function (code) {
    const n = Number(values[code]);
    if (!isNaN(n) && n > 0) {
      sum += n;
    }
  });

  return Math.round(sum * 10) / 10;
});


function setInputRef(el, index) {
  if (el) {
    inputs.value[index] = el;
  }
}


function focusIndex(index) {
  const list = inputs.value;

  if (!list.length) {
    return;
  }

  const target = Math.max(0, Math.min(list.length - 1, index));
  const el = list[target];

  if (el) {
    el.focus();
    el.select();
  }
}


function onKey(event, index) {
  const key = event.key;

  if (key === "Enter" || key === "ArrowDown") {
    event.preventDefault();
    focusIndex(
      key === "Enter" ? index + 1 : index + cols.value
    );
    return;
  }

  if (key === "ArrowUp") {
    event.preventDefault();
    focusIndex(index - cols.value);
    return;
  }

  if (key === "ArrowRight") {
    event.preventDefault();
    focusIndex(index + 1);
    return;
  }

  if (key === "ArrowLeft") {
    event.preventDefault();
    focusIndex(index - 1);
  }
}


function recalcCols() {
  const host = gridRef.value;

  if (!host) {
    return;
  }

  const cells = Array.prototype.slice.call(
    host.querySelectorAll(".lg-cell")
  );

  if (!cells.length) {
    cols.value = 1;
    return;
  }

  const top = cells[0].offsetTop;
  let count = 0;

  for (let i = 0; i < cells.length; i++) {
    if (cells[i].offsetTop === top) {
      count += 1;
    } else {
      break;
    }
  }

  cols.value = Math.max(1, count);
}


async function loadMaster() {
  try {
    const data = await api.lossMaster();

    master.value = Array.isArray(data.losses)
      ? data.losses
      : [];

    master.value.forEach(function (item) {
      if (!(item.loss_code in values)) {
        values[item.loss_code] = "";
      }
    });

    statusText.value = props.runId
      ? "Ready"
      : "No active job";

    statusKind.value = "info";

    await nextTick();
    recalcCols();

  } catch (error) {
    statusText.value = error.message;
    statusKind.value = "error";
  }
}


async function loadExisting() {
  master.value.forEach(function (item) {
    values[item.loss_code] = "";
  });

  if (!props.runId) {
    statusText.value = "No active job";
    statusKind.value = "info";
    return;
  }

  try {
    const data = await api.runLosses(props.runId);

    (data.losses || []).forEach(function (row) {
      const code = String(row.loss_code || "").trim();
      const mins = Number(row.loss_minutes || 0);

      if (code && mins > 0) {
        values[code] = mins;
      }
    });

    statusText.value = "Ready";
    statusKind.value = "info";

  } catch (error) {
    statusText.value = error.message;
    statusKind.value = "error";
  }
}


async function save() {
  if (!props.runId || saving.value) {
    return false;
  }

  saving.value = true;
  statusText.value = "Saving...";
  statusKind.value = "info";

  try {
    const payload = master.value.map(function (item) {
      const raw = values[item.loss_code];
      const n = Number(raw);

      return {
        loss_code: item.loss_code,
        loss_minutes: (!raw && raw !== 0) || isNaN(n) || n < 0
          ? 0
          : n
      };
    });

    await api.saveRunLosses(props.runId, payload);

    statusText.value = "Saved";
    statusKind.value = "ok";

    return true;

  } catch (error) {
    statusText.value = error.message;
    statusKind.value = "error";
    return false;

  } finally {
    saving.value = false;
  }
}


watch(
  function () { return props.runId; },
  function () { loadExisting(); }
);


let resizeHandler = null;


onMounted(async function () {
  await loadMaster();
  await loadExisting();

  resizeHandler = function () { recalcCols(); };
  window.addEventListener("resize", resizeHandler);
});


onBeforeUnmount(function () {
  if (resizeHandler) {
    window.removeEventListener("resize", resizeHandler);
  }
});


defineExpose({ save });

</script>


<style scoped>

.lg-root {
  min-height: 250px;
}

.lg-bar {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 12px;
  margin-bottom: 10px;
}

.lg-status {
  font-size: 9px;
  font-weight: 600;
  color: #7d8993;
}

.lg-status.ok { color: #168252; }
.lg-status.error { color: #d63c3c; }

.lg-bar-right {
  display: flex;
  align-items: center;
  gap: 10px;
}

.lg-total {
  font-size: 9px;
  font-weight: 700;
  color: #4b5a66;
}

.lg-save {
  min-height: 32px;
  padding: 0 14px;
  color: #ffffff;
  background: #1769d2;
  border: 0;
  border-radius: 6px;
  font-family: inherit;
  font-size: 9px;
  font-weight: 700;
  cursor: pointer;
}

.lg-save:disabled {
  background: #aab6c0;
  cursor: not-allowed;
}

.lg-grid {
  display: grid;
  grid-template-columns: repeat(auto-fill, minmax(270px, 1fr));
  gap: 8px;
}

.lg-cell {
  display: grid;
  grid-template-columns: 30px minmax(0, 1fr) 96px;
  align-items: center;
  gap: 8px;
  padding: 8px 10px;
  background: #f9fafb;
  border: 1px solid #e0e6eb;
  border-radius: 8px;
}

.lg-cell.filled {
  background: #fff8ec;
  border-color: #f0d9ad;
}

.lg-code {
  font-size: 9px;
  font-weight: 700;
  color: #1769d2;
}

.lg-name {
  overflow: hidden;
  font-size: 9px;
  line-height: 1.35;
  color: #4b5a66;
}

.lg-input {
  display: flex;
  align-items: center;
  gap: 5px;
}

.lg-input input {
  box-sizing: border-box;
  width: 100%;
  height: 32px;
  padding: 0 8px;
  color: #27343e;
  background: #ffffff;
  border: 1px solid #d8e0e6;
  border-radius: 6px;
  outline: 0;
  font-family: inherit;
  font-size: 11px;
  font-weight: 600;
  text-align: right;
}

.lg-input input:focus {
  border-color: #4a97e8;
  box-shadow: 0 0 0 3px rgba(45, 135, 226, .1);
}

.lg-input em {
  color: #96a2ab;
  font-size: 8px;
  font-style: normal;
}

.lg-empty {
  min-height: 220px;
  display: flex;
  flex-direction: column;
  align-items: center;
  justify-content: center;
  gap: 6px;
  color: #99a5ae;
  border: 1px dashed #d9e1e7;
  border-radius: 9px;
  background: #fafbfc;
}

.lg-empty strong {
  color: #65737e;
  font-size: 10px;
}

.lg-empty span {
  font-size: 8px;
}

</style>