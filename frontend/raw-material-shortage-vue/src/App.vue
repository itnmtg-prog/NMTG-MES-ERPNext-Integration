<template>

  <div class="rmv-page">

    <header class="rmv-topbar">

      <div class="rmv-breadcrumb">

        <a
          href="/welcome"
          title="Home"
        >

          <i
            class="fa fa-home"
            aria-hidden="true"
          ></i>

        </a>

        <span>/</span>

        <strong>
          Material Planning
        </strong>

      </div>

    </header>


    <div class="rmv-titlebar">

      <div>

        <span class="rmv-eyebrow">
          PPC / MATERIAL CONTROL
        </span>

        <h1>
          Material Planning
        </h1>

        <p>
          Raw Material, Cutting and Purchase requirements in one planning workspace.
        </p>

      </div>


      <button
        type="button"
        class="rmv-btn secondary"
        :disabled="loading"
        @click="loadData"
      >

        <i
          :class="
            loading
              ? 'fa fa-spinner fa-spin'
              : 'fa fa-refresh'
          "
          aria-hidden="true"
        ></i>

        Refresh

      </button>

    </div>


    <nav class="rmv-tabs">

      <button
        v-for="tab in tabs"
        :key="tab.key"
        type="button"
        :class="{
          active:
            activeTab === tab.key
        }"
        @click="activateTab(tab.key)"
      >

        <i
          :class="tab.icon"
          aria-hidden="true"
        ></i>

        <span>
          {{ tab.label }}
        </span>

        <strong>
          {{ tab.count }}
        </strong>

      </button>

    </nav>


    <div
      v-if="loading"
      class="rmv-loading"
    >

      <i
        class="fa fa-spinner fa-spin"
        aria-hidden="true"
      ></i>

      Loading Material Planning...

    </div>


    <template v-else>

      <!-- RAW MATERIAL -->

      <section
        v-if="activeTab === 'raw'"
        class="rmv-panel"
      >

        <div class="rmv-panel-head">

          <div>

            <span>
              CURRENT STAGE
            </span>

            <h2>
              Raw Material Planning
            </h2>

            <p>
              Raw Material requirement for Job Cards currently at Raw Material stage.
            </p>

          </div>


          <div class="rmv-date-chip">

            <i
              class="fa fa-calendar"
              aria-hidden="true"
            ></i>

            {{ data.shortage_date || "-" }}

          </div>

        </div>


        <PlanningTable
          table-id="rawPlanningTableVue"
          :columns="rawColumns"
          :rows="data.rm_stage_rows"
          search-placeholder="Search Raw Material..."
          count-label="materials"
        />

      </section>


      <!-- CUTTING -->

      <section
        v-if="activeTab === 'cutting'"
        class="rmv-panel"
      >

        <div class="rmv-panel-head">

          <div>

            <span>
              CUTTING STAGE
            </span>

            <h2>
              Cutting Pending
            </h2>

            <p>
              Material requirement for Job Cards currently waiting at Cutting.
            </p>

          </div>


          <div class="rmv-actions">

            <div class="rmv-date-chip">

              <i
                class="fa fa-calendar"
                aria-hidden="true"
              ></i>

              {{ data.cutting_date || "-" }}

            </div>


            <a
              v-if="data.permissions.can_export"
              href="/raw-material-shortage/cutting-pending/export-excel"
              class="rmv-btn dark"
            >

              <i
                class="fa fa-download"
                aria-hidden="true"
              ></i>

              Excel

            </a>

          </div>

        </div>


        <PlanningTable
          table-id="cuttingPendingTableVue"
          :columns="cuttingColumns"
          :rows="data.cutting_rows"
          search-placeholder="Search Cutting material..."
          count-label="materials"
        />

      </section>


      <!-- PURCHASE -->

      <section
        v-if="activeTab === 'purchase'"
        class="rmv-panel"
      >

        <div class="rmv-panel-head">

          <div>

            <span>
              PURCHASE REQUIREMENT
            </span>

            <h2>
              Purchase Planning
            </h2>

            <p>
              Current Raw Material requirement less current ERP stock.
            </p>

          </div>


          <div class="rmv-actions">

            <input
              ref="stockFile"
              type="file"
              accept=".xls"
              hidden
              @change="uploadStock"
            >


            <button
              v-if="data.permissions.can_manage_stock"
              type="button"
              class="rmv-btn green"
              :disabled="busy"
              @click="chooseStock"
            >

              <i
                class="fa fa-upload"
                aria-hidden="true"
              ></i>

              Upload ERP Stock

            </button>


            <button
              v-if="
                data.permissions.can_manage_stock
                &&
                data.active_stock_upload
              "
              type="button"
              class="rmv-btn danger"
              :disabled="busy"
              @click="clearStock"
            >

              <i
                class="fa fa-eraser"
                aria-hidden="true"
              ></i>

              Clear ERP Stock

            </button>


            <a
              v-if="data.permissions.can_export"
              href="/raw-material-shortage/export-excel"
              class="rmv-btn dark"
            >

              <i
                class="fa fa-download"
                aria-hidden="true"
              ></i>

              Excel

            </a>

          </div>

        </div>


        <div
          v-if="data.active_stock_upload"
          class="rmv-stock-card"
        >

          <div class="rmv-stock-icon">

            <i
              class="fa fa-database"
              aria-hidden="true"
            ></i>

          </div>


          <div class="rmv-stock-name">

            <span>
              ACTIVE ERP STOCK
            </span>

            <strong>
              {{
                data.active_stock_upload.original_filename
                ||
                "ERP Stock"
              }}
            </strong>

          </div>


          <div class="rmv-stock-stats">

            <div>

              <span>
                ROWS
              </span>

              <strong>
                {{
                  data.active_stock_upload.row_count
                  ||
                  0
                }}
              </strong>

            </div>


            <div>

              <span>
                UPLOADED
              </span>

              <strong>
                {{
                  data.active_stock_upload.uploaded_at_display
                  ||
                  "-"
                }}
              </strong>

            </div>


            <div>

              <span>
                BY
              </span>

              <strong>
                {{
                  data.active_stock_upload.uploaded_by_name
                  ||
                  "-"
                }}
              </strong>

            </div>

          </div>

        </div>


        <div
          v-else
          class="rmv-stock-card empty"
        >

          <div class="rmv-stock-icon">

            <i
              class="fa fa-database"
              aria-hidden="true"
            ></i>

          </div>


          <div class="rmv-stock-name">

            <span>
              ERP STOCK
            </span>

            <strong>
              No active ERP stock snapshot
            </strong>

          </div>

        </div>


        <PlanningTable
          table-id="rawMaterialTableVue"
          :columns="purchaseColumns"
          :rows="data.shortage_rows"
          search-placeholder="Search Purchase Planning material..."
          count-label="materials"
          purchase
          :can-edit="data.permissions.can_edit_planning"
          @edit="openEdit"
        />

      </section>

    </template>


    <!-- EDIT MODAL -->

    <div
      v-if="editor.open"
      class="rmv-modal-overlay"
      @mousedown.self="closeEdit"
    >

      <div class="rmv-modal">

        <div class="rmv-modal-head">

          <div>

            <span>
              PURCHASE PLANNING
            </span>

            <h3>
              Edit Planning Fields
            </h3>

          </div>


          <button
            type="button"
            @click="closeEdit"
          >

            <i
              class="fa fa-times"
              aria-hidden="true"
            ></i>

          </button>

        </div>


        <div class="rmv-modal-body">

          <div class="rmv-field">

            <label>
              Raw Material
            </label>

            <input
              :value="editor.material"
              type="text"
              readonly
            >

          </div>


          <div class="rmv-modal-grid">

            <div class="rmv-field">

              <label>
                UOM
              </label>

              <input
                :value="editor.uom"
                type="text"
                readonly
              >

            </div>


            <div class="rmv-field">

              <label>
                ERP Stock
              </label>

              <input
                ref="stockEdit"
                v-model="editor.erp_stock"
                type="number"
                step="0.0001"
                autocomplete="off"
              >

            </div>

          </div>


          <div class="rmv-field">

            <label>
              Remark
            </label>

            <textarea
              ref="remarkEdit"
              v-model="editor.planning_remark"
              rows="5"
              maxlength="1000"
              placeholder="Enter remark..."
            ></textarea>

          </div>


          <div
            v-if="editor.error"
            class="rmv-error"
          >

            <i
              class="fa fa-exclamation-circle"
              aria-hidden="true"
            ></i>

            {{ editor.error }}

          </div>

        </div>


        <div class="rmv-modal-footer">

          <button
            type="button"
            class="rmv-btn secondary"
            :disabled="editor.saving"
            @click="closeEdit"
          >
            Cancel
          </button>


          <button
            type="button"
            class="rmv-btn primary"
            :disabled="editor.saving"
            @click="saveEdit"
          >

            <i
              :class="
                editor.saving
                  ? 'fa fa-spinner fa-spin'
                  : 'fa fa-check'
              "
              aria-hidden="true"
            ></i>

            {{
              editor.saving
                ? "Saving..."
                : "Save Changes"
            }}

          </button>

        </div>

      </div>

    </div>


    <div
      v-if="busy"
      class="rmv-busy"
    >

      <div>

        <i
          class="fa fa-spinner fa-spin"
          aria-hidden="true"
        ></i>

        <strong>
          {{ busyMessage }}
        </strong>

        <span>
          Please wait...
        </span>

      </div>

    </div>


    <transition name="rmv-toast">

      <div
        v-if="toast.visible"
        class="rmv-toast"
        :class="toast.type"
      >

        <i
          :class="
            toast.type === 'error'
              ? 'fa fa-exclamation-circle'
              : 'fa fa-check-circle'
          "
          aria-hidden="true"
        ></i>

        {{ toast.message }}

      </div>

    </transition>

  </div>

</template>


<script setup>

import {
  computed,
  nextTick,
  onMounted,
  reactive,
  ref
} from "vue";

import PlanningTable from "./PlanningTable.vue";

import {
  loadPlanningData,
  postExistingAction
} from "./api.js";


const TAB_KEY =
  "rawMaterialShortageVueTabV1";


const loading =
  ref(true);


const busy =
  ref(false);


const busyMessage =
  ref("Working...");


const stockFile =
  ref(null);


const stockEdit =
  ref(null);


const remarkEdit =
  ref(null);


const activeTab =
  ref(
    sessionStorage.getItem(
      TAB_KEY
    )
    ||
    "raw"
  );


const data =
  reactive({
    rm_stage_rows:
      [],

    cutting_rows:
      [],

    shortage_rows:
      [],

    cutting_date:
      "",

    shortage_date:
      "",

    active_stock_upload:
      null,

    permissions: {
      can_manage_stock:
        false,

      can_edit_planning:
        false,

      can_export:
        false
    }
  });


const editor =
  reactive({
    open:
      false,

    saving:
      false,

    focus:
      "stock",

    material:
      "",

    uom:
      "",

    erp_stock:
      "",

    planning_remark:
      "",

    original_stock:
      "",

    original_remark:
      "",

    error:
      ""
  });


const toast =
  reactive({
    visible:
      false,

    message:
      "",

    type:
      "success"
  });


let toastTimer =
  null;


const rawColumns = [
  {
    key:
      "material",

    label:
      "Raw Material-Pending",

    width:
      320
  },
  {
    key:
      "uom",

    label:
      "UOM",

    width:
      95,

    align:
      "center"
  },
  {
    key:
      "required_display",

    label:
      "RM Required",

    width:
      165,

    align:
      "right",

    numeric:
      true
  },
  {
    key:
      "erp_stock_display",

    label:
      "ERP Stock",

    width:
      145,

    align:
      "right",

    numeric:
      true
  },
  {
    key:
      "item_count_display",

    label:
      "Items",

    width:
      110,

    align:
      "right",

    numeric:
      true
  },
  {
    key:
      "input_qty_display",

    label:
      "Qty (Nos.)",

    width:
      130,

    align:
      "right",

    numeric:
      true
  },
  {
    key:
      "jc_plan_display",

    label:
      "JC Plan",

    width:
      190
  },
  {
    key:
      "days_in_stage",

    label:
      "Days in Stage",

    width:
      130,

    align:
      "center",

    numeric:
      true
  }
];


const cuttingColumns = [
  {
    key:
      "material",

    label:
      "Cutting-Pending",

    width:
      320
  },
  {
    key:
      "uom",

    label:
      "UOM",

    width:
      95,

    align:
      "center"
  },
  {
    key:
      "cutting_required_display",

    label:
      "Cutting Required",

    width:
      175,

    align:
      "right",

    numeric:
      true
  },
  {
    key:
      "erp_stock_display",

    label:
      "ERP Stock",

    width:
      145,

    align:
      "right",

    numeric:
      true
  },
  {
    key:
      "item_count_display",

    label:
      "Items",

    width:
      110,

    align:
      "right",

    numeric:
      true
  },
  {
    key:
      "input_qty_display",

    label:
      "Qty (Nos.)",

    width:
      130,

    align:
      "right",

    numeric:
      true
  },
  {
    key:
      "jc_plan_display",

    label:
      "JC Plan",

    width:
      190
  },
  {
    key:
      "days_in_stage",

    label:
      "Days in Stage",

    width:
      130,

    align:
      "center",

    numeric:
      true
  }
];


const purchaseColumns = [
  {
    key:
      "sr",

    label:
      "Sr.",

    width:
      70,

    align:
      "center"
  },
  {
    key:
      "material",

    label:
      "Raw Material",

    width:
      340
  },
  {
    key:
      "days_in_stage",

    label:
      "Days",

    width:
      90,

    align:
      "center",

    numeric:
      true
  },
  {
    key:
      "uom",

    label:
      "UOM",

    width:
      90,

    align:
      "center"
  },
  {
    key:
      "required_display",

    label:
      "RM Requirement",

    width:
      170,

    align:
      "right",

    numeric:
      true
  },
  {
    key:
      "erp_stock_display",

    label:
      "ERP Stock",

    width:
      150,

    align:
      "right",

    numeric:
      true
  },
  {
    key:
      "shortage_display",

    label:
      "Purchase Shortage",

    width:
      180,

    align:
      "right",

    numeric:
      true
  },
  {
    key:
      "purchase_weight_display",

    label:
      "Purchase Weight (Kg)",

    width:
      190,

    align:
      "right",

    numeric:
      true
  },
  {
    key:
      "planning_remark",

    label:
      "Remark",

    width:
      310
  },
  {
    key:
      "erp_stock_edit_display",

    label:
      "Changed By",

    width:
      220,

    align:
      "center"
  }
];


const tabs =
  computed(
    function () {

      return [
        {
          key:
            "raw",

          label:
            "Raw Material Planning",

          icon:
            "fa fa-cubes",

          count:
            data.rm_stage_rows.filter(
              function (row) {

                return !row.is_total;
              }
            ).length
        },
        {
          key:
            "cutting",

          label:
            "Cutting Pending",

          icon:
            "fa fa-scissors",

          count:
            data.cutting_rows.filter(
              function (row) {

                return !row.is_total;
              }
            ).length
        },
        {
          key:
            "purchase",

          label:
            "Purchase Planning",

          icon:
            "fa fa-shopping-cart",

          count:
            data.shortage_rows.filter(
              function (row) {

                return !row.is_total;
              }
            ).length
        }
      ];

    }
  );


function activateTab(
  key
) {

  activeTab.value =
    key;


  try {

    sessionStorage.setItem(
      TAB_KEY,
      key
    );

  } catch (_) {

  }
}


function showToast(
  message,
  type = "success"
) {

  if (
    typeof window.showToast
    ===
    "function"
  ) {

    window.showToast(
      message,
      type
    );

    return;
  }


  window.clearTimeout(
    toastTimer
  );


  toast.message =
    message;


  toast.type =
    type;


  toast.visible =
    true;


  toastTimer =
    window.setTimeout(
      function () {

        toast.visible =
          false;

      },
      4000
    );
}


async function loadData() {

  loading.value =
    true;


  try {

    const response =
      await loadPlanningData();


    if (!response?.success) {

      throw new Error(
        response?.error
        ||
        "Unable to load Material Planning."
      );
    }


    data.rm_stage_rows =
      Array.isArray(
        response.rm_stage_rows
      )
        ? response.rm_stage_rows
        : [];


    data.cutting_rows =
      Array.isArray(
        response.cutting_rows
      )
        ? response.cutting_rows
        : [];


    data.shortage_rows =
      Array.isArray(
        response.shortage_rows
      )
        ? response.shortage_rows
        : [];


    data.cutting_date =
      response.cutting_date
      ||
      "";


    data.shortage_date =
      response.shortage_date
      ||
      "";


    data.active_stock_upload =
      response.active_stock_upload
      ||
      null;


    data.permissions =
      response.permissions
      ||
      data.permissions;

  } catch (error) {

    showToast(
      error?.message
      ||
      "Unable to load Material Planning.",
      "error"
    );

  } finally {

    loading.value =
      false;
  }
}


function chooseStock() {

  if (!stockFile.value) {

    return;
  }


  stockFile.value.value =
    "";


  stockFile.value.click();
}


function readRedirectResult(
  response,
  statusName,
  messageName,
  successMessage
) {

  try {

    const url =
      new URL(
        response.url
      );


    const status =
      url.searchParams.get(
        statusName
      );


    const message =
      url.searchParams.get(
        messageName
      );


    if (
      status ===
      "error"
    ) {

      return {
        success:
          false,

        message:
          message
          ||
          "Action failed."
      };
    }


    return {
      success:
        true,

      message:
        message
        ||
        successMessage
    };

  } catch (_) {

    return {
      success:
        true,

      message:
        successMessage
    };
  }
}


async function uploadStock(
  event
) {

  const file =
    event.target.files?.[0];


  if (!file) {

    return;
  }


  if (
    !file.name
      .toLowerCase()
      .endsWith(
        ".xls"
      )
  ) {

    showToast(
      "Only ERP .xls stock files are supported.",
      "error"
    );

    return;
  }


  const form =
    new FormData();


  form.append(
    "stock_file",
    file
  );


  busy.value =
    true;


  busyMessage.value =
    "Uploading ERP Stock";


  try {

    const response =
      await postExistingAction(
        "/raw-material-shortage/upload-stock",
        form
      );


    const result =
      readRedirectResult(
        response,
        "stock_upload",
        "stock_message",
        "ERP Stock uploaded successfully."
      );


    if (!result.success) {

      throw new Error(
        result.message
      );
    }


    showToast(
      result.message,
      "success"
    );


    await loadData();

  } catch (error) {

    showToast(
      error?.message
      ||
      "ERP Stock upload failed.",
      "error"
    );

  } finally {

    busy.value =
      false;


    if (stockFile.value) {

      stockFile.value.value =
        "";
    }
  }
}


async function clearStock() {

  const confirmed =
    window.confirm(
      "Clear current ERP Stock? Existing upload history and planning remarks will be retained."
    );


  if (!confirmed) {

    return;
  }


  busy.value =
    true;


  busyMessage.value =
    "Clearing ERP Stock";


  try {

    const response =
      await postExistingAction(
        "/raw-material-shortage/clear-stock",
        new FormData()
      );


    const result =
      readRedirectResult(
        response,
        "stock_clear",
        "stock_clear_message",
        "ERP Stock cleared."
      );


    if (!result.success) {

      throw new Error(
        result.message
      );
    }


    showToast(
      result.message,
      "success"
    );


    await loadData();

  } catch (error) {

    showToast(
      error?.message
      ||
      "Unable to clear ERP Stock.",
      "error"
    );

  } finally {

    busy.value =
      false;
  }
}


function openEdit(
  row,
  focus
) {

  editor.material =
    row.material
    ||
    "";


  editor.uom =
    row.uom
    ||
    "";


  editor.erp_stock =
    String(
      row.erp_stock_base
      ??
      row.erp_stock
      ??
      "0"
    );


  editor.planning_remark =
    row.planning_remark
    ||
    "";


  editor.original_stock =
    editor.erp_stock;


  editor.original_remark =
    editor.planning_remark;


  editor.focus =
    focus
    ||
    "stock";


  editor.error =
    "";


  editor.open =
    true;


  nextTick(
    function () {

      if (
        editor.focus
        ===
        "remark"
      ) {

        remarkEdit.value?.focus();

      } else {

        stockEdit.value?.focus();

        stockEdit.value?.select();
      }

    }
  );
}


function closeEdit() {

  if (editor.saving) {

    return;
  }


  editor.open =
    false;


  editor.error =
    "";
}


async function saveEdit() {

  const stock =
    String(
      editor.erp_stock
      ??
      ""
    ).trim();


  const remark =
    String(
      editor.planning_remark
      ??
      ""
    ).trim();


  if (!stock) {

    editor.error =
      "ERP Stock cannot be blank.";


    stockEdit.value?.focus();

    return;
  }


  const numeric =
    Number(
      stock
    );


  if (
    !Number.isFinite(
      numeric
    )
  ) {

    editor.error =
      "ERP Stock must be numeric.";


    stockEdit.value?.focus();

    return;
  }


  if (
    stock
    ===
    editor.original_stock
    &&
    remark
    ===
    editor.original_remark
  ) {

    closeEdit();

    return;
  }


  editor.saving =
    true;


  editor.error =
    "";


  const form =
    new FormData();


  form.append(
    "material",
    editor.material
  );


  form.append(
    "uom",
    editor.uom
  );


  form.append(
    "erp_stock",
    stock
  );


  form.append(
    "planning_remark",
    remark
  );


  try {

    const response =
      await postExistingAction(
        "/raw-material-shortage/update-planning-row",
        form
      );


    const result =
      readRedirectResult(
        response,
        "planning_update",
        "planning_message",
        "Planning row saved."
      );


    if (!result.success) {

      throw new Error(
        result.message
      );
    }


    editor.open =
      false;


    showToast(
      result.message,
      "success"
    );


    await loadData();

  } catch (error) {

    editor.error =
      error?.message
      ||
      "Unable to save planning row.";

  } finally {

    editor.saving =
      false;
  }
}


onMounted(
  function () {

    if (
      ![
        "raw",
        "cutting",
        "purchase"
      ].includes(
        activeTab.value
      )
    ) {

      activeTab.value =
        "raw";
    }


    loadData();

  }
);

</script>


<style>

.rmv-page {

    --rmv-bg:
        #f5f7fa;

    --rmv-surface:
        #ffffff;

    --rmv-text:
        #1d2730;

    --rmv-muted:
        #687681;

    --rmv-border:
        #d7dfe6;

    --rmv-header:
        #173f6b;

    --rmv-header-hover:
        #214f82;

    box-sizing:
        border-box;

    width:
        100%;

    max-width:
        1500px;

    min-height:
        100vh;

    margin:
        0 auto;

    padding:
        0 32px 40px;

    background:
        var(--rmv-bg);

    color:
        var(--rmv-text);

    font-family:
        "IBM Plex Sans",
        Arial,
        sans-serif;
}


.rmv-topbar {

    height:
        70px;

    display:
        flex;

    align-items:
        center;

    margin:
        0 -32px 22px;

    padding:
        0 32px;

    background:
        #ffffff;

    border-bottom:
        1px solid var(--rmv-border);
}


.rmv-breadcrumb {

    display:
        flex;

    align-items:
        center;

    gap:
        12px;

    color:
        #76838e;

    font-size:
        15px;

    font-weight:
        650;
}


.rmv-breadcrumb a {

    color:
        #6b7884;

    font-size:
        16px;
}


.rmv-breadcrumb strong {

    color:
        #202a33;

    font-size:
        15px;

    font-weight:
        800;
}


.rmv-titlebar {

    display:
        flex;

    align-items:
        flex-end;

    justify-content:
        space-between;

    gap:
        24px;

    margin-bottom:
        20px;
}


.rmv-eyebrow {

    display:
        block;

    margin-bottom:
        5px;

    color:
        #7a8792;

    font-size:
        11px;

    font-weight:
        800;

    letter-spacing:
        .8px;
}


.rmv-titlebar h1 {

    margin:
        0;

    color:
        #18222b;

    font-size:
        30px;

    line-height:
        1.15;

    font-weight:
        800;
}


.rmv-titlebar p {

    margin:
        7px 0 0;

    color:
        var(--rmv-muted);

    font-size:
        14px;

    font-weight:
        550;
}


.rmv-btn {

    min-height:
        40px;

    display:
        inline-flex;

    align-items:
        center;

    justify-content:
        center;

    gap:
        8px;

    padding:
        0 15px;

    border:
        1px solid var(--rmv-border);

    border-radius:
        7px;

    font-family:
        inherit;

    font-size:
        13px;

    font-weight:
        750;

    cursor:
        pointer;

    text-decoration:
        none;
}


.rmv-btn.secondary {

    color:
        #46535e;

    background:
        #ffffff;
}


.rmv-btn.dark,
.rmv-btn.primary {

    color:
        #ffffff;

    background:
        #173f6b;

    border-color:
        #173f6b;
}


.rmv-btn.green {

    color:
        #ffffff;

    background:
        #198754;

    border-color:
        #198754;
}


.rmv-btn.danger {

    color:
        #a62d25;

    background:
        #ffffff;

    border-color:
        #e0aaa5;
}


.rmv-btn:disabled {

    opacity:
        .55;

    cursor:
        default;
}


.rmv-tabs {

    display:
        flex;

    align-items:
        flex-end;

    gap:
        7px;

    margin-bottom:
        18px;

    border-bottom:
        1px solid #d3dce4;
}


.rmv-tabs button {

    min-height:
        50px;

    display:
        inline-flex;

    align-items:
        center;

    gap:
        9px;

    padding:
        0 18px;

    color:
        #64717c;

    background:
        transparent;

    border:
        0;

    border-bottom:
        3px solid transparent;

    font-family:
        inherit;

    font-size:
        15px;

    font-weight:
        750;

    cursor:
        pointer;
}


.rmv-tabs button strong {

    min-width:
        24px;

    height:
        24px;

    display:
        inline-flex;

    align-items:
        center;

    justify-content:
        center;

    padding:
        0 6px;

    color:
        #61707b;

    background:
        #e9edf0;

    border-radius:
        999px;

    font-size:
        12px;

    font-weight:
        800;
}


.rmv-tabs button.active {

    color:
        #173f6b;

    border-bottom-color:
        #173f6b;
}


.rmv-tabs button.active strong {

    color:
        #ffffff;

    background:
        #173f6b;
}


.rmv-panel {

    min-width:
        0;
}


.rmv-panel-head {

    min-height:
        76px;

    display:
        flex;

    align-items:
        center;

    justify-content:
        space-between;

    gap:
        24px;

    margin-bottom:
        10px;
}


.rmv-panel-head > div:first-child > span {

    display:
        block;

    margin-bottom:
        3px;

    color:
        #85919b;

    font-size:
        10px;

    font-weight:
        800;

    letter-spacing:
        .7px;
}


.rmv-panel-head h2 {

    margin:
        0;

    color:
        #202a33;

    font-size:
        22px;

    font-weight:
        800;
}


.rmv-panel-head p {

    margin:
        5px 0 0;

    color:
        #687681;

    font-size:
        13px;

    font-weight:
        550;
}


.rmv-actions {

    display:
        flex;

    align-items:
        center;

    justify-content:
        flex-end;

    gap:
        8px;

    flex-wrap:
        wrap;
}


.rmv-date-chip {

    min-height:
        40px;

    display:
        inline-flex;

    align-items:
        center;

    gap:
        8px;

    padding:
        0 12px;

    color:
        #45535e;

    background:
        #ffffff;

    border:
        1px solid var(--rmv-border);

    border-radius:
        7px;

    font-size:
        13px;

    font-weight:
        700;
}


.rmv-stock-card {

    display:
        flex;

    align-items:
        center;

    gap:
        13px;

    margin-bottom:
        14px;

    padding:
        14px 16px;

    background:
        #edf6fd;

    border:
        1px solid #d2e3f0;

    border-radius:
        8px;
}


.rmv-stock-card.empty {

    background:
        #f7f8fa;

    border-color:
        #dce3e8;
}


.rmv-stock-icon {

    width:
        40px;

    height:
        40px;

    display:
        flex;

    align-items:
        center;

    justify-content:
        center;

    flex:
        0 0 auto;

    color:
        #173f6b;

    background:
        #ffffff;

    border:
        1px solid #d6e1e9;

    border-radius:
        7px;

    font-size:
        17px;
}


.rmv-stock-name {

    min-width:
        0;

    flex:
        1 1 auto;
}


.rmv-stock-name span,
.rmv-stock-stats span {

    display:
        block;

    color:
        #75838e;

    font-size:
        10px;

    font-weight:
        800;

    letter-spacing:
        .45px;
}


.rmv-stock-name strong {

    display:
        block;

    margin-top:
        3px;

    overflow:
        hidden;

    color:
        #24313a;

    font-size:
        14px;

    font-weight:
        800;

    white-space:
        nowrap;

    text-overflow:
        ellipsis;
}


.rmv-stock-stats {

    display:
        flex;

    gap:
        30px;
}


.rmv-stock-stats strong {

    display:
        block;

    margin-top:
        3px;

    color:
        #27343d;

    font-size:
        13px;

    font-weight:
        750;
}


.rmv-loading {

    min-height:
        300px;

    display:
        flex;

    align-items:
        center;

    justify-content:
        center;

    gap:
        10px;

    color:
        #56646f;

    font-size:
        15px;

    font-weight:
        750;
}


/* ============================================================
   TABLE COMPONENT GLOBAL STYLES
   ============================================================ */

.rmv-table-toolbar {

    min-height:
        52px;

    display:
        flex;

    align-items:
        center;

    justify-content:
        space-between;

    gap:
        16px;

    margin-bottom:
        9px;
}


.rmv-search {

    position:
        relative;

    width:
        min(450px, 55vw);
}


.rmv-search > i {

    position:
        absolute;

    top:
        50%;

    left:
        13px;

    transform:
        translateY(-50%);

    color:
        #80909c;

    font-size:
        13px;
}


.rmv-search input {

    box-sizing:
        border-box;

    width:
        100%;

    height:
        42px;

    padding:
        0 42px 0 38px;

    color:
        #27343d;

    background:
        #ffffff;

    border:
        1px solid #cbd5dd;

    border-radius:
        7px;

    outline:
        none;

    font-family:
        inherit;

    font-size:
        14px;

    font-weight:
        650;
}


.rmv-search input:focus {

    border-color:
        #779bb9;

    box-shadow:
        0 0 0 3px rgba(23,63,107,.07);
}


.rmv-search button {

    position:
        absolute;

    top:
        50%;

    right:
        7px;

    width:
        28px;

    height:
        28px;

    display:
        flex;

    align-items:
        center;

    justify-content:
        center;

    transform:
        translateY(-50%);

    color:
        #75828d;

    background:
        transparent;

    border:
        0;

    cursor:
        pointer;
}


.rmv-row-count {

    color:
        #71808b;

    font-size:
        13px;

    font-weight:
        650;
}


.rmv-row-count strong {

    color:
        #24313a;

    font-size:
        16px;

    font-weight:
        800;
}


.rmv-table-viewport {

    position:
        relative;

    width:
        100%;

    min-height:
        280px;

    max-height:
        calc(100vh - 300px);

    overflow:
        auto;

    background:
        #ffffff;

    border:
        1px solid #d7dfe6;

    border-radius:
        8px;

    box-shadow:
        0 1px 5px rgba(20,35,48,.06);
}


.rmv-table {

    table-layout:
        fixed;

    border-collapse:
        separate;

    border-spacing:
        0;

    background:
        #ffffff;
}


.rmv-table thead {

    position:
        sticky;

    top:
        0;

    z-index:
        20;
}


.rmv-table th {

    position:
        relative;

    height:
        49px;

    padding:
        0 13px;

    color:
        #ffffff;

    background:
        #173f6b;

    border-right:
        1px solid rgba(255,255,255,.17);

    vertical-align:
        middle;

    font-size:
        12px;

    font-weight:
        800;

    letter-spacing:
        .35px;

    text-transform:
        uppercase;

    white-space:
        nowrap;

    box-sizing:
        border-box;
}


.rmv-table th:hover {

    background:
        #214f82;
}


.rmv-th-inner {

    min-width:
        0;

    display:
        flex;

    align-items:
        center;

    gap:
        6px;
}


.rmv-th-inner > span {

    min-width:
        0;

    overflow:
        hidden;

    text-overflow:
        ellipsis;
}


.rmv-column-filter {

    width:
        22px;

    height:
        22px;

    flex:
        0 0 auto;

    display:
        inline-flex;

    align-items:
        center;

    justify-content:
        center;

    padding:
        0;

    color:
        #173f6b;

    background:
        #ffffff;

    border:
        1px solid rgba(255,255,255,.6);

    border-radius:
        4px;

    font-size:
        11px;

    cursor:
        pointer;
}


.rmv-column-filter.active {

    background:
        #facc15;

    border-color:
        #fde68a;
}


.rmv-resizer {

    position:
        absolute;

    z-index:
        30;

    top:
        0;

    right:
        0;

    width:
        9px;

    height:
        100%;

    cursor:
        col-resize;
}


.rmv-resizer:hover {

    background:
        linear-gradient(
            to right,
            transparent 4px,
            rgba(255,255,255,.8) 4px,
            rgba(255,255,255,.8) 5px,
            transparent 5px
        );
}


body.rmv-resizing,
body.rmv-resizing * {

    cursor:
        col-resize !important;

    user-select:
        none !important;
}


.rmv-table td {

    height:
        50px;

    padding:
        10px 13px;

    overflow:
        hidden;

    color:
        #26323b;

    background:
        #ffffff;

    border-right:
        1px solid #d9e1e7;

    border-bottom:
        1px solid #e0e6eb;

    vertical-align:
        middle;

    white-space:
        nowrap;

    text-overflow:
        ellipsis;

    font-size:
        14px;

    font-weight:
        600;

    line-height:
        1.35;

    box-sizing:
        border-box;
}


.rmv-table tbody tr:nth-child(even) td {

    background:
        #f8fafb;
}


.rmv-table tbody tr:hover td {

    background:
        #edf5fc;
}


.rmv-table tr.total td {

    color:
        #18232c;

    background:
        #edf1f4 !important;

    font-weight:
        800;

    border-bottom:
        2px solid #cbd5dc;
}


.rmv-table td.material {

    white-space:
        normal;

    font-size:
        14px;

    font-weight:
        750;
}


.rmv-table td.numeric {

    font-variant-numeric:
        tabular-nums;

    font-weight:
        750;
}


.rmv-table td.shortage {

    color:
        #854d0e;

    background:
        #fef9c3 !important;

    font-weight:
        800;
}


.rmv-table td.noShortage {

    color:
        #15803d;

    font-weight:
        800;
}


.align-right {

    text-align:
        right;
}


.align-center {

    text-align:
        center;
}


.align-left {

    text-align:
        left;
}


.rmv-edit-cell {

    display:
        flex;

    align-items:
        center;

    justify-content:
        flex-end;

    gap:
        7px;
}


.rmv-edit-cell strong {

    font-size:
        14px;

    font-weight:
        800;
}


.rmv-edit-cell button,
.rmv-remark-cell button {

    width:
        27px;

    height:
        27px;

    flex:
        0 0 auto;

    display:
        inline-flex;

    align-items:
        center;

    justify-content:
        center;

    color:
        #637482;

    background:
        #ffffff;

    border:
        1px solid #d2dbe2;

    border-radius:
        5px;

    cursor:
        pointer;
}


.rmv-remark-cell {

    display:
        flex;

    align-items:
        center;

    gap:
        7px;

    min-width:
        0;
}


.rmv-remark-cell > span {

    min-width:
        0;

    flex:
        1;

    overflow:
        hidden;

    text-overflow:
        ellipsis;

    white-space:
        nowrap;

    font-size:
        14px;

    font-weight:
        600;
}


.rmv-remark-cell span.empty {

    color:
        #929da6;

    font-style:
        italic;
}


.rmv-history {

    display:
        flex;

    flex-direction:
        column;

    gap:
        1px;

    align-items:
        center;

    justify-content:
        center;
}


.rmv-history strong {

    font-size:
        12px;

    font-weight:
        800;
}


.rmv-history span {

    font-size:
        12px;

    font-weight:
        800;
}


.rmv-history span.positive {

    color:
        #16803f;
}


.rmv-history span.negative {

    color:
        #c23030;
}


.rmv-history small {

    max-width:
        100%;

    overflow:
        hidden;

    color:
        #66747f;

    font-size:
        11px;

    font-weight:
        600;

    white-space:
        nowrap;

    text-overflow:
        ellipsis;
}


.rmv-muted {

    color:
        #929da6;
}


.rmv-empty {

    height:
        100px !important;

    text-align:
        center !important;

    color:
        #778590 !important;

    font-size:
        14px !important;

    font-weight:
        650 !important;
}


/* FILTER */

.rmv-filter-menu {

    position:
        fixed;

    z-index:
        50000;

    width:
        300px;

    max-height:
        390px;

    display:
        flex;

    flex-direction:
        column;

    padding:
        11px;

    color:
        #26323b;

    background:
        #ffffff;

    border:
        1px solid #d3dce3;

    border-radius:
        8px;

    box-shadow:
        0 16px 38px rgba(17,31,43,.18);

    font-family:
        "IBM Plex Sans",
        Arial,
        sans-serif;

    box-sizing:
        border-box;
}


.rmv-filter-title {

    padding:
        2px 2px 9px;

    color:
        #173f6b;

    border-bottom:
        1px solid #e1e6ea;

    font-size:
        13px;

    font-weight:
        800;
}


.rmv-filter-search {

    width:
        100%;

    height:
        37px;

    margin:
        9px 0 7px;

    padding:
        0 10px;

    border:
        1px solid #cad4dc;

    border-radius:
        6px;

    outline:
        none;

    font-family:
        inherit;

    font-size:
        13px;

    font-weight:
        600;

    box-sizing:
        border-box;
}


.rmv-filter-actions {

    display:
        flex;

    gap:
        6px;

    margin-bottom:
        7px;
}


.rmv-filter-actions button {

    flex:
        1;

    min-height:
        31px;

    color:
        #495762;

    background:
        #f5f7f9;

    border:
        1px solid #d6dee5;

    border-radius:
        5px;

    font-family:
        inherit;

    font-size:
        12px;

    font-weight:
        700;

    cursor:
        pointer;
}


.rmv-filter-values {

    min-height:
        80px;

    max-height:
        190px;

    overflow-y:
        auto;

    padding:
        4px;

    border:
        1px solid #dce3e8;

    border-radius:
        6px;
}


.rmv-filter-values label {

    min-height:
        30px;

    display:
        flex;

    align-items:
        center;

    gap:
        7px;

    padding:
        3px 6px;

    border-radius:
        4px;

    font-size:
        12px;

    font-weight:
        600;

    cursor:
        pointer;
}


.rmv-filter-values label:hover {

    background:
        #eff5f9;
}


.rmv-filter-values label span {

    min-width:
        0;

    overflow:
        hidden;

    white-space:
        nowrap;

    text-overflow:
        ellipsis;
}


.rmv-filter-empty {

    padding:
        16px 8px;

    color:
        #7c8993;

    text-align:
        center;

    font-size:
        12px;
}


.rmv-filter-footer {

    display:
        flex;

    gap:
        7px;

    margin-top:
        8px;

    padding-top:
        8px;

    border-top:
        1px solid #e0e6eb;
}


.rmv-filter-footer button {

    flex:
        1;

    min-height:
        35px;

    border-radius:
        5px;

    font-family:
        inherit;

    font-size:
        12px;

    font-weight:
        800;

    cursor:
        pointer;
}


.rmv-filter-footer button.secondary {

    color:
        #4e5b65;

    background:
        #ffffff;

    border:
        1px solid #d4dde4;
}


.rmv-filter-footer button.primary {

    color:
        #ffffff;

    background:
        #173f6b;

    border:
        1px solid #173f6b;
}


/* MODAL */

.rmv-modal-overlay {

    position:
        fixed;

    z-index:
        30000;

    inset:
        0;

    display:
        flex;

    align-items:
        center;

    justify-content:
        center;

    padding:
        18px;

    background:
        rgba(15,25,34,.48);
}


.rmv-modal {

    width:
        min(650px, 96vw);

    max-height:
        90vh;

    overflow:
        auto;

    background:
        #ffffff;

    border:
        1px solid #d6dee5;

    border-radius:
        10px;

    box-shadow:
        0 25px 70px rgba(15,28,40,.25);
}


.rmv-modal-head {

    min-height:
        74px;

    display:
        flex;

    align-items:
        center;

    justify-content:
        space-between;

    padding:
        0 22px;

    border-bottom:
        1px solid #e0e6eb;
}


.rmv-modal-head span {

    display:
        block;

    margin-bottom:
        2px;

    color:
        #7c8993;

    font-size:
        10px;

    font-weight:
        800;

    letter-spacing:
        .6px;
}


.rmv-modal-head h3 {

    margin:
        0;

    color:
        #202a33;

    font-size:
        20px;

    font-weight:
        800;
}


.rmv-modal-head button {

    width:
        35px;

    height:
        35px;

    display:
        flex;

    align-items:
        center;

    justify-content:
        center;

    color:
        #64727d;

    background:
        #f3f5f7;

    border:
        0;

    border-radius:
        6px;

    cursor:
        pointer;
}


.rmv-modal-body {

    padding:
        22px;
}


.rmv-modal-grid {

    display:
        grid;

    grid-template-columns:
        1fr 1fr;

    gap:
        15px;
}


.rmv-field {

    margin-bottom:
        16px;
}


.rmv-field label {

    display:
        block;

    margin-bottom:
        6px;

    color:
        #53616c;

    font-size:
        13px;

    font-weight:
        750;
}


.rmv-field input,
.rmv-field textarea {

    box-sizing:
        border-box;

    width:
        100%;

    padding:
        9px 11px;

    color:
        #25313a;

    background:
        #ffffff;

    border:
        1px solid #c9d4dc;

    border-radius:
        6px;

    outline:
        none;

    font-family:
        inherit;

    font-size:
        15px;

    font-weight:
        600;
}


.rmv-field input {

    height:
        42px;
}


.rmv-field textarea {

    min-height:
        125px;

    line-height:
        1.45;

    resize:
        vertical;
}


.rmv-field input[readonly] {

    color:
        #6b7781;

    background:
        #f4f6f8;
}


.rmv-field input:focus,
.rmv-field textarea:focus {

    border-color:
        #7198b8;

    box-shadow:
        0 0 0 3px rgba(23,63,107,.08);
}


.rmv-error {

    display:
        flex;

    align-items:
        center;

    gap:
        7px;

    padding:
        10px 12px;

    color:
        #a52f2f;

    background:
        #fff2f2;

    border:
        1px solid #ebcaca;

    border-radius:
        6px;

    font-size:
        13px;

    font-weight:
        650;
}


.rmv-modal-footer {

    min-height:
        68px;

    display:
        flex;

    align-items:
        center;

    justify-content:
        flex-end;

    gap:
        8px;

    padding:
        0 22px;

    background:
        #fafbfc;

    border-top:
        1px solid #e0e6eb;
}


/* BUSY */

.rmv-busy {

    position:
        fixed;

    z-index:
        40000;

    inset:
        0;

    display:
        flex;

    align-items:
        center;

    justify-content:
        center;

    background:
        rgba(15,24,32,.45);
}


.rmv-busy > div {

    min-width:
        310px;

    display:
        flex;

    flex-direction:
        column;

    align-items:
        center;

    gap:
        7px;

    padding:
        28px 32px;

    background:
        #ffffff;

    border-radius:
        10px;

    box-shadow:
        0 20px 60px rgba(13,27,38,.23);
}


.rmv-busy i {

    margin-bottom:
        5px;

    color:
        #173f6b;

    font-size:
        29px;
}


.rmv-busy strong {

    color:
        #25313a;

    font-size:
        16px;

    font-weight:
        800;
}


.rmv-busy span {

    color:
        #7b8790;

    font-size:
        13px;

    font-weight:
        600;
}


/* TOAST */

.rmv-toast {

    position:
        fixed;

    z-index:
        50000;

    top:
        18px;

    right:
        18px;

    max-width:
        420px;

    display:
        flex;

    align-items:
        center;

    gap:
        9px;

    padding:
        12px 14px;

    color:
        #23603d;

    background:
        #edf9f2;

    border:
        1px solid #c9e5d5;

    border-radius:
        7px;

    box-shadow:
        0 12px 34px rgba(20,40,30,.15);

    font-size:
        13px;

    font-weight:
        700;
}


.rmv-toast.error {

    color:
        #913333;

    background:
        #fff2f2;

    border-color:
        #eecaca;
}


.rmv-toast-enter-active,
.rmv-toast-leave-active {

    transition:
        opacity .15s ease,
        transform .15s ease;
}


.rmv-toast-enter-from,
.rmv-toast-leave-to {

    opacity:
        0;

    transform:
        translateY(-6px);
}


/* RESPONSIVE */

@media (max-width: 1000px) {

    .rmv-panel-head {

        align-items:
            flex-start;

        flex-direction:
            column;
    }


    .rmv-actions {

        justify-content:
            flex-start;
    }


    .rmv-stock-card {

        flex-wrap:
            wrap;
    }


    .rmv-stock-stats {

        width:
            100%;

        padding-left:
            53px;
    }
}


@media (max-width: 760px) {

    .rmv-page {

        padding:
            0 14px 30px;
    }


    .rmv-topbar {

        margin:
            0 -14px 18px;

        padding:
            0 16px;
    }


    .rmv-titlebar {

        align-items:
            flex-start;

        flex-direction:
            column;
    }


    .rmv-tabs {

        overflow-x:
            auto;
    }


    .rmv-tabs button {

        flex:
            0 0 auto;
    }


    .rmv-table-toolbar {

        align-items:
            flex-start;

        flex-direction:
            column;
    }


    .rmv-search {

        width:
            100%;
    }


    .rmv-modal-grid {

        grid-template-columns:
            1fr;
    }


    .rmv-stock-stats {

        padding-left:
            0;

        flex-wrap:
            wrap;
    }
}


/* MATERIAL_PLANNING_PAGE5_VUE_TABLE_V1_END */
/* MATERIAL_PLANNING_DATA_VIEW_TABLE_V2_START */

/* ============================================================
   MATERIAL PLANNING VUE
   DATA VIEW / PAGE5-VUE TABLE SYSTEM

   Material Planning uses its own data and actions.
   Table layout follows Data View Vue.
   ============================================================ */


/* ------------------------------------------------------------
   Shared design tokens
   ------------------------------------------------------------ */

.rmv-page {

    --dv-table-surface:
        #ffffff;

    --dv-table-surface-2:
        #f7f9fb;

    --dv-table-header:
        #f2f4f7;

    --dv-table-border:
        #dce3ea;

    --dv-table-border-strong:
        #cfd8e1;

    --dv-table-text:
        #4b5967;

    --dv-table-text-strong:
        #202a33;

    --dv-table-muted:
        #7c8996;

    --dv-table-blue:
        #0b83f6;

    --dv-table-blue-soft:
        #edf6ff;

    --dv-table-hover:
        #edf4fa;

    --dv-table-urgent:
        #fff0f0;
}


/* ------------------------------------------------------------
   Toolbar card
   ------------------------------------------------------------ */

.dv-table-toolbar-card {

    margin:
        0 0 9px !important;

    padding:
        8px !important;

    background:
        var(--dv-table-surface) !important;

    border:
        1px solid var(--dv-table-border) !important;

    border-radius:
        8px !important;

    box-shadow:
        0 1px 3px rgba(23, 38, 52, .03) !important;
}


.dv-table-toolbar {

    display:
        flex !important;

    align-items:
        center !important;

    justify-content:
        space-between !important;

    gap:
        12px !important;
}


.dv-global-search {

    position:
        relative !important;

    width:
        min(665px, 65%) !important;
}


.dv-global-search > i {

    position:
        absolute !important;

    top:
        50% !important;

    left:
        12px !important;

    transform:
        translateY(-50%) !important;

    color:
        #8493a1 !important;

    font-size:
        12px !important;

    pointer-events:
        none !important;
}


.dv-global-search input {

    box-sizing:
        border-box !important;

    width:
        100% !important;

    height:
        38px !important;

    padding:
        0 39px 0 36px !important;

    color:
        var(--dv-table-text-strong) !important;

    background:
        #ffffff !important;

    border:
        1px solid #cfd9e2 !important;

    border-radius:
        6px !important;

    box-shadow:
        none !important;

    outline:
        0 !important;

    font-family:
        inherit !important;

    font-size:
        13px !important;

    font-weight:
        600 !important;
}


.dv-global-search input::placeholder {

    color:
        #8997a5 !important;

    font-weight:
        500 !important;
}


.dv-global-search input:focus {

    border-color:
        #78aee0 !important;

    box-shadow:
        0 0 0 2px rgba(11, 131, 246, .08) !important;
}


.dv-search-clear {

    position:
        absolute !important;

    top:
        50% !important;

    right:
        6px !important;

    width:
        27px !important;

    height:
        27px !important;

    display:
        flex !important;

    align-items:
        center !important;

    justify-content:
        center !important;

    transform:
        translateY(-50%) !important;

    color:
        #83909d !important;

    background:
        transparent !important;

    border:
        0 !important;

    border-radius:
        4px !important;

    cursor:
        pointer !important;
}


.dv-toolbar-actions {

    display:
        flex !important;

    align-items:
        center !important;

    gap:
        7px !important;
}


.dv-toolbar-btn {

    min-height:
        36px !important;

    display:
        inline-flex !important;

    align-items:
        center !important;

    justify-content:
        center !important;

    gap:
        7px !important;

    padding:
        0 12px !important;

    color:
        #59697a !important;

    background:
        #ffffff !important;

    border:
        1px solid #d5dee7 !important;

    border-radius:
        6px !important;

    box-shadow:
        none !important;

    font-family:
        inherit !important;

    font-size:
        12px !important;

    font-weight:
        650 !important;

    cursor:
        pointer !important;

    white-space:
        nowrap !important;
}


.dv-toolbar-btn:hover {

    color:
        #25394c !important;

    background:
        #f7f9fb !important;

    border-color:
        #c6d2dc !important;
}


/* ------------------------------------------------------------
   Column chooser
   ------------------------------------------------------------ */

.dv-column-menu-wrap {

    position:
        relative !important;
}


.dv-column-menu {

    position:
        absolute !important;

    z-index:
        1000 !important;

    top:
        calc(100% + 6px) !important;

    right:
        0 !important;

    width:
        260px !important;

    max-height:
        390px !important;

    overflow-y:
        auto !important;

    padding:
        8px !important;

    background:
        #ffffff !important;

    border:
        1px solid #d5dee7 !important;

    border-radius:
        7px !important;

    box-shadow:
        0 12px 30px rgba(25, 42, 58, .14) !important;
}


.dv-column-menu-head {

    display:
        flex !important;

    align-items:
        center !important;

    justify-content:
        space-between !important;

    padding:
        6px 7px 9px !important;

    border-bottom:
        1px solid #e4e9ee !important;
}


.dv-column-menu-head strong {

    color:
        #2d3945 !important;

    font-size:
        12px !important;

    font-weight:
        750 !important;
}


.dv-column-menu-head span {

    color:
        #81909d !important;

    font-size:
        10px !important;

    font-weight:
        600 !important;
}


.dv-column-option {

    min-height:
        31px !important;

    display:
        flex !important;

    align-items:
        center !important;

    gap:
        8px !important;

    padding:
        3px 7px !important;

    color:
        #4d5c69 !important;

    border-radius:
        4px !important;

    font-size:
        12px !important;

    font-weight:
        600 !important;

    cursor:
        pointer !important;
}


.dv-column-option:hover {

    background:
        #f2f6f9 !important;
}


.dv-column-menu-footer {

    margin-top:
        5px !important;

    padding:
        7px 5px 2px !important;

    border-top:
        1px solid #e4e9ee !important;
}


.dv-column-menu-footer button {

    min-height:
        29px !important;

    padding:
        0 9px !important;

    color:
        #506171 !important;

    background:
        #ffffff !important;

    border:
        1px solid #d7e0e7 !important;

    border-radius:
        5px !important;

    font-size:
        11px !important;

    font-weight:
        650 !important;

    cursor:
        pointer !important;
}


/* ------------------------------------------------------------
   Main table card
   Same architecture as Page5-Vue
   ------------------------------------------------------------ */

.dv-record-card {

    overflow:
        hidden !important;

    background:
        var(--dv-table-surface) !important;

    border:
        1px solid var(--dv-table-border) !important;

    border-radius:
        8px !important;

    box-shadow:
        0 1px 4px rgba(24, 38, 52, .04) !important;
}


/* ------------------------------------------------------------
   Records header
   ------------------------------------------------------------ */

.dv-record-head {

    min-height:
        50px !important;

    display:
        flex !important;

    align-items:
        center !important;

    justify-content:
        space-between !important;

    gap:
        18px !important;

    padding:
        0 12px !important;

    background:
        #ffffff !important;

    border-bottom:
        1px solid var(--dv-table-border) !important;
}


.dv-record-head-left {

    display:
        flex !important;

    align-items:
        baseline !important;

    gap:
        7px !important;
}


.dv-record-head-left strong {

    color:
        #27323c !important;

    font-size:
        13px !important;

    font-weight:
        800 !important;
}


.dv-record-head-left span {

    color:
        #8794a0 !important;

    font-size:
        10px !important;

    font-weight:
        600 !important;
}


.dv-record-head-right {

    display:
        flex !important;

    align-items:
        center !important;

    gap:
        17px !important;

    color:
        #84919d !important;

    font-size:
        10px !important;

    font-weight:
        550 !important;
}


.dv-head-hint {

    color:
        #8e99a4 !important;
}


/* ------------------------------------------------------------
   Scroll viewport
   ------------------------------------------------------------ */

.dv-table-viewport {

    position:
        relative !important;

    width:
        100% !important;

    max-width:
        100% !important;

    min-width:
        0 !important;

    min-height:
        270px !important;

    max-height:
        480px !important;

    overflow:
        auto !important;

    background:
        #ffffff !important;

    border:
        0 !important;

    border-radius:
        0 !important;

    box-shadow:
        none !important;

    scrollbar-width:
        auto !important;
}


.dv-table-viewport::-webkit-scrollbar {

    width:
        11px !important;

    height:
        11px !important;
}


.dv-table-viewport::-webkit-scrollbar-track {

    background:
        #f3f5f7 !important;
}


.dv-table-viewport::-webkit-scrollbar-thumb {

    background:
        #c3cbd3 !important;

    border:
        3px solid #f3f5f7 !important;

    border-radius:
        999px !important;
}


/* ------------------------------------------------------------
   Data table
   ------------------------------------------------------------ */

.dv-data-table {

    table-layout:
        fixed !important;

    border-collapse:
        separate !important;

    border-spacing:
        0 !important;

    max-width:
        none !important;

    margin:
        0 !important;

    background:
        #ffffff !important;
}


.dv-data-table th,
.dv-data-table td {

    box-sizing:
        border-box !important;

    overflow:
        hidden !important;

    text-overflow:
        ellipsis !important;
}


/* ------------------------------------------------------------
   Header
   IMPORTANT: Light Page5-Vue header.
   No dark navy Material Planning header.
   ------------------------------------------------------------ */

.dv-data-table thead {

    position:
        sticky !important;

    top:
        0 !important;

    z-index:
        25 !important;
}


.dv-data-table thead th {

    position:
        relative !important;

    height:
        40px !important;

    padding:
        0 9px !important;

    color:
        #526170 !important;

    background:
        #f2f4f7 !important;

    border-top:
        0 !important;

    border-left:
        0 !important;

    border-right:
        1px solid #dbe2e8 !important;

    border-bottom:
        1px solid #d7dfe6 !important;

    vertical-align:
        middle !important;

    white-space:
        nowrap !important;

    font-size:
        11px !important;

    font-weight:
        750 !important;

    line-height:
        1.15 !important;

    text-transform:
        none !important;

    letter-spacing:
        0 !important;

    cursor:
        pointer !important;

    user-select:
        none !important;
}


.dv-data-table thead th:last-child {

    border-right:
        0 !important;
}


.dv-data-table thead th:hover {

    background:
        #eaf0f5 !important;

    color:
        #2f4050 !important;
}


.dv-th-content {

    min-width:
        0 !important;

    display:
        flex !important;

    align-items:
        center !important;

    gap:
        6px !important;
}


.dv-th-label {

    min-width:
        0 !important;

    overflow:
        hidden !important;

    text-overflow:
        ellipsis !important;
}


.dv-data-table th.align-right
.dv-th-content {

    justify-content:
        flex-end !important;
}


.dv-data-table th.align-center
.dv-th-content {

    justify-content:
        center !important;
}


/* ------------------------------------------------------------
   Sort
   ------------------------------------------------------------ */

.dv-sort-icon {

    flex:
        0 0 auto !important;

    color:
        #9ca8b3 !important;

    font-size:
        9px !important;
}


.dv-sort-icon.active {

    color:
        #52728e !important;
}


/* ------------------------------------------------------------
   Filter icon
   Same subtle header control as Page5
   ------------------------------------------------------------ */

.dv-filter-btn {

    width:
        18px !important;

    height:
        18px !important;

    min-width:
        18px !important;

    flex:
        0 0 18px !important;

    display:
        inline-flex !important;

    align-items:
        center !important;

    justify-content:
        center !important;

    margin:
        0 !important;

    padding:
        0 !important;

    color:
        #8c9aa6 !important;

    background:
        transparent !important;

    border:
        0 !important;

    border-radius:
        3px !important;

    box-shadow:
        none !important;

    font-size:
        9px !important;

    cursor:
        pointer !important;
}


.dv-filter-btn:hover {

    color:
        #4c6b86 !important;

    background:
        #dde8f1 !important;
}


.dv-filter-btn.active {

    color:
        #0b72d7 !important;

    background:
        #dceeff !important;
}


/* ------------------------------------------------------------
   Column resize handle
   ------------------------------------------------------------ */

.dv-column-resizer {

    position:
        absolute !important;

    z-index:
        40 !important;

    top:
        0 !important;

    right:
        -3px !important;

    width:
        7px !important;

    height:
        100% !important;

    cursor:
        col-resize !important;

    background:
        transparent !important;

    user-select:
        none !important;
}


.dv-column-resizer:hover {

    background:
        rgba(93, 119, 142, .22) !important;
}


body.dv-column-resizing,
body.dv-column-resizing * {

    cursor:
        col-resize !important;

    user-select:
        none !important;
}


/* ------------------------------------------------------------
   Body rows
   Slightly bigger/bolder than Data View by user request
   ------------------------------------------------------------ */

.dv-data-table tbody td {

    height:
        44px !important;

    padding:
        8px 9px !important;

    color:
        #536170 !important;

    background:
        #ffffff !important;

    border-top:
        0 !important;

    border-left:
        0 !important;

    border-right:
        1px solid #dce3e9 !important;

    border-bottom:
        1px solid #dce3e9 !important;

    vertical-align:
        middle !important;

    white-space:
        nowrap !important;

    font-size:
        13px !important;

    font-weight:
        600 !important;

    line-height:
        1.25 !important;
}


.dv-data-table tbody td:last-child {

    border-right:
        0 !important;
}


.dv-data-table tbody tr:nth-child(even) td {

    background:
        #f7f9fb !important;
}


.dv-data-table tbody tr:hover td {

    background:
        #edf4fa !important;
}


/* ------------------------------------------------------------
   Material name
   ------------------------------------------------------------ */

.dv-material-cell {

    color:
        #273541 !important;

    font-size:
        13px !important;

    font-weight:
        750 !important;
}


/* ------------------------------------------------------------
   Numbers
   ------------------------------------------------------------ */

.dv-numeric-cell {

    color:
        #344351 !important;

    font-variant-numeric:
        tabular-nums !important;

    font-size:
        13px !important;

    font-weight:
        700 !important;
}


/* ------------------------------------------------------------
   Total row
   ------------------------------------------------------------ */

.dv-data-table tbody
.dv-total-row td {

    color:
        #26333d !important;

    background:
        #eef2f5 !important;

    border-bottom:
        1px solid #d3dce3 !important;

    font-weight:
        800 !important;
}


.dv-data-table tbody
.dv-total-row:hover td {

    background:
        #e8edf1 !important;
}


/* ------------------------------------------------------------
   Purchase shortage
   ------------------------------------------------------------ */

.dv-data-table tbody
td.dv-shortage-cell {

    color:
        #9a4b08 !important;

    background:
        #fff4c7 !important;

    font-weight:
        800 !important;
}


.dv-data-table tbody tr:nth-child(even)
td.dv-shortage-cell {

    background:
        #fff1bc !important;
}


.dv-data-table tbody tr:hover
td.dv-shortage-cell {

    background:
        #ffeaa3 !important;
}


.dv-no-shortage-cell {

    color:
        #198754 !important;

    font-weight:
        750 !important;
}


/* ------------------------------------------------------------
   Inline edit
   ------------------------------------------------------------ */

.dv-inline-edit {

    min-width:
        0 !important;

    display:
        flex !important;

    align-items:
        center !important;

    justify-content:
        flex-end !important;

    gap:
        5px !important;
}


.dv-inline-edit strong {

    overflow:
        hidden !important;

    text-overflow:
        ellipsis !important;

    font-size:
        13px !important;

    font-weight:
        750 !important;
}


.dv-inline-edit button,
.dv-inline-remark button {

    width:
        24px !important;

    height:
        24px !important;

    min-width:
        24px !important;

    display:
        inline-flex !important;

    align-items:
        center !important;

    justify-content:
        center !important;

    padding:
        0 !important;

    color:
        #82909c !important;

    background:
        #ffffff !important;

    border:
        1px solid #d9e1e8 !important;

    border-radius:
        5px !important;

    box-shadow:
        none !important;

    font-size:
        10px !important;

    cursor:
        pointer !important;
}


.dv-inline-edit button:hover,
.dv-inline-remark button:hover {

    color:
        #0b7be5 !important;

    background:
        #edf6ff !important;

    border-color:
        #bfdaef !important;
}


.dv-inline-remark {

    min-width:
        0 !important;

    display:
        flex !important;

    align-items:
        center !important;

    gap:
        5px !important;
}


.dv-inline-remark > span {

    min-width:
        0 !important;

    flex:
        1 1 auto !important;

    overflow:
        hidden !important;

    text-overflow:
        ellipsis !important;

    white-space:
        nowrap !important;
}


.dv-inline-remark > span.empty {

    color:
        #9aa5af !important;

    font-style:
        italic !important;

    font-weight:
        550 !important;
}


/* ------------------------------------------------------------
   Change history
   ------------------------------------------------------------ */

.dv-change-history {

    display:
        flex !important;

    flex-direction:
        column !important;

    align-items:
        center !important;

    justify-content:
        center !important;

    gap:
        1px !important;

    line-height:
        1.1 !important;
}


.dv-change-history strong {

    font-size:
        11px !important;

    font-weight:
        750 !important;
}


.dv-change-history span {

    font-size:
        11px !important;

    font-weight:
        750 !important;
}


.dv-change-history span.positive {

    color:
        #16803f !important;
}


.dv-change-history span.negative {

    color:
        #c03636 !important;
}


.dv-change-history small {

    max-width:
        100% !important;

    overflow:
        hidden !important;

    color:
        #778590 !important;

    font-size:
        10px !important;

    font-weight:
        550 !important;

    text-overflow:
        ellipsis !important;

    white-space:
        nowrap !important;
}


.dv-muted {

    color:
        #9ba5ae !important;
}


/* ------------------------------------------------------------
   Empty state
   ------------------------------------------------------------ */

.dv-empty-row {

    height:
        115px !important;

    color:
        #84919c !important;

    text-align:
        center !important;

    font-size:
        13px !important;

    font-weight:
        600 !important;
}


/* ------------------------------------------------------------
   Footer
   Exact Data View style concept
   ------------------------------------------------------------ */

.dv-table-footer {

    min-height:
        60px !important;

    display:
        flex !important;

    align-items:
        center !important;

    justify-content:
        space-between !important;

    gap:
        18px !important;

    padding:
        0 11px !important;

    background:
        #ffffff !important;

    border-top:
        1px solid var(--dv-table-border) !important;
}


.dv-showing {

    color:
        #83909c !important;

    font-size:
        10px !important;

    font-weight:
        550 !important;
}


.dv-showing strong {

    color:
        #596875 !important;

    font-weight:
        750 !important;
}


.dv-pagination {

    display:
        flex !important;

    align-items:
        center !important;

    gap:
        8px !important;
}


.dv-pagination label {

    color:
        #8995a0 !important;

    font-size:
        10px !important;

    font-weight:
        550 !important;
}


.dv-pagination select {

    height:
        36px !important;

    min-width:
        70px !important;

    padding:
        0 29px 0 10px !important;

    color:
        #536270 !important;

    background:
        #ffffff !important;

    border:
        1px solid #d7e0e7 !important;

    border-radius:
        6px !important;

    outline:
        none !important;

    font-family:
        inherit !important;

    font-size:
        12px !important;

    font-weight:
        650 !important;
}


.dv-page-status {

    min-width:
        75px !important;

    color:
        #7a8793 !important;

    text-align:
        center !important;

    font-size:
        10px !important;

    font-weight:
        550 !important;
}


.dv-page-btn {

    width:
        36px !important;

    height:
        36px !important;

    display:
        inline-flex !important;

    align-items:
        center !important;

    justify-content:
        center !important;

    color:
        #5f7080 !important;

    background:
        #ffffff !important;

    border:
        1px solid #d8e1e8 !important;

    border-radius:
        6px !important;

    box-shadow:
        none !important;

    cursor:
        pointer !important;
}


.dv-page-btn:hover:not(:disabled) {

    color:
        #0b7be5 !important;

    background:
        #f5f9fc !important;

    border-color:
        #c5d8e8 !important;
}


.dv-page-btn:disabled {

    color:
        #c1c9d0 !important;

    background:
        #fafbfc !important;

    cursor:
        default !important;
}


/* ------------------------------------------------------------
   Excel filter popup
   ------------------------------------------------------------ */

.dv-excel-filter {

    position:
        fixed !important;

    z-index:
        50000 !important;

    width:
        300px !important;

    max-height:
        410px !important;

    display:
        flex !important;

    flex-direction:
        column !important;

    padding:
        9px !important;

    color:
        #34424e !important;

    background:
        #ffffff !important;

    border:
        1px solid #d5dee6 !important;

    border-radius:
        7px !important;

    box-shadow:
        0 14px 34px rgba(24, 39, 54, .17) !important;

    box-sizing:
        border-box !important;

    font-family:
        "IBM Plex Sans",
        Arial,
        sans-serif !important;
}


.dv-excel-filter-head {

    min-height:
        34px !important;

    display:
        flex !important;

    align-items:
        center !important;

    justify-content:
        space-between !important;

    gap:
        10px !important;

    padding:
        0 3px 7px !important;

    border-bottom:
        1px solid #e3e8ed !important;
}


.dv-excel-filter-head strong {

    overflow:
        hidden !important;

    color:
        #34424e !important;

    font-size:
        12px !important;

    font-weight:
        750 !important;

    white-space:
        nowrap !important;

    text-overflow:
        ellipsis !important;
}


.dv-excel-filter-head button {

    width:
        25px !important;

    height:
        25px !important;

    display:
        inline-flex !important;

    align-items:
        center !important;

    justify-content:
        center !important;

    color:
        #82909b !important;

    background:
        transparent !important;

    border:
        0 !important;

    border-radius:
        4px !important;

    cursor:
        pointer !important;
}


.dv-excel-filter-search {

    position:
        relative !important;

    margin:
        8px 0 7px !important;
}


.dv-excel-filter-search i {

    position:
        absolute !important;

    top:
        50% !important;

    left:
        10px !important;

    transform:
        translateY(-50%) !important;

    color:
        #8a97a3 !important;

    font-size:
        10px !important;
}


.dv-excel-filter-search input {

    box-sizing:
        border-box !important;

    width:
        100% !important;

    height:
        34px !important;

    padding:
        0 9px 0 30px !important;

    border:
        1px solid #d2dbe3 !important;

    border-radius:
        5px !important;

    outline:
        0 !important;

    font-family:
        inherit !important;

    font-size:
        12px !important;

    font-weight:
        550 !important;
}


.dv-excel-filter-quick {

    display:
        flex !important;

    gap:
        6px !important;

    margin-bottom:
        7px !important;
}


.dv-excel-filter-quick button {

    flex:
        1 1 0 !important;

    min-height:
        29px !important;

    color:
        #5d6c78 !important;

    background:
        #f7f9fb !important;

    border:
        1px solid #d8e0e7 !important;

    border-radius:
        5px !important;

    font-family:
        inherit !important;

    font-size:
        10px !important;

    font-weight:
        650 !important;

    cursor:
        pointer !important;
}


.dv-excel-filter-values {

    min-height:
        90px !important;

    max-height:
        205px !important;

    overflow-y:
        auto !important;

    padding:
        4px !important;

    border:
        1px solid #dfe5ea !important;

    border-radius:
        5px !important;

    background:
        #ffffff !important;
}


.dv-excel-filter-values label {

    min-height:
        29px !important;

    display:
        flex !important;

    align-items:
        center !important;

    gap:
        7px !important;

    padding:
        3px 6px !important;

    color:
        #4f5e6b !important;

    border-radius:
        4px !important;

    font-size:
        11px !important;

    font-weight:
        550 !important;

    cursor:
        pointer !important;
}


.dv-excel-filter-values label:hover {

    background:
        #edf4fa !important;
}


.dv-excel-filter-values label span {

    min-width:
        0 !important;

    flex:
        1 1 auto !important;

    overflow:
        hidden !important;

    text-overflow:
        ellipsis !important;

    white-space:
        nowrap !important;
}


.dv-filter-empty {

    padding:
        18px 7px !important;

    color:
        #87949f !important;

    text-align:
        center !important;

    font-size:
        11px !important;
}


.dv-excel-filter-footer {

    display:
        flex !important;

    gap:
        7px !important;

    margin-top:
        8px !important;

    padding-top:
        8px !important;

    border-top:
        1px solid #e3e8ed !important;
}


.dv-excel-filter-footer button {

    flex:
        1 1 0 !important;

    min-height:
        32px !important;

    border-radius:
        5px !important;

    font-family:
        inherit !important;

    font-size:
        11px !important;

    font-weight:
        700 !important;

    cursor:
        pointer !important;
}


.dv-excel-filter-footer .secondary {

    color:
        #566672 !important;

    background:
        #ffffff !important;

    border:
        1px solid #d7e0e7 !important;
}


.dv-excel-filter-footer .primary {

    color:
        #ffffff !important;

    background:
        #2490ef !important;

    border:
        1px solid #2490ef !important;
}


/* ------------------------------------------------------------
   IMPORTANT:
   Kill old Material Planning table visual rules
   ------------------------------------------------------------ */

.rmv-page .rmv-table-toolbar {

    display:
        none !important;
}


.rmv-page .rmv-table-viewport {

    display:
        none !important;
}


/* ------------------------------------------------------------
   Material Planning top-level typography stays stronger
   ------------------------------------------------------------ */

.rmv-titlebar h1 {

    font-size:
        30px !important;

    font-weight:
        800 !important;
}


.rmv-titlebar p {

    font-size:
        14px !important;

    font-weight:
        600 !important;
}


.rmv-tabs button {

    font-size:
        14px !important;

    font-weight:
        750 !important;
}


/* ------------------------------------------------------------
   Responsive
   ------------------------------------------------------------ */

@media (max-width: 900px) {

    .dv-table-toolbar {

        align-items:
            stretch !important;

        flex-direction:
            column !important;
    }


    .dv-global-search {

        width:
            100% !important;
    }


    .dv-toolbar-actions {

        justify-content:
            flex-end !important;
    }


    .dv-record-head {

        align-items:
            flex-start !important;

        flex-direction:
            column !important;

        gap:
            5px !important;

        padding:
            10px 12px !important;
    }


    .dv-record-head-right {

        width:
            100% !important;

        justify-content:
            space-between !important;
    }


    .dv-table-footer {

        align-items:
            flex-start !important;

        flex-direction:
            column !important;

        padding:
            10px 11px !important;
    }


    .dv-pagination {

        width:
            100% !important;

        justify-content:
            flex-end !important;
    }

}


/* MATERIAL_PLANNING_DATA_VIEW_TABLE_V2_END */</style>