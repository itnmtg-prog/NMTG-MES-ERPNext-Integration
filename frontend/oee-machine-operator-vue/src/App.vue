<template>

  <div class="mes-command-page">

    <!-- ======================================================
         COMMAND HEADER
         ====================================================== -->

    <header class="mes-command-header">

      <div class="mes-command-identity">

        <div class="mes-machine-icon">

          <i
            class="fa fa-cogs"
            aria-hidden="true"
          ></i>

        </div>


        <div>

          <div class="mes-eyebrow">
            MACHINE COMMAND CENTER
          </div>

          <div class="mes-machine-title-row">

            <h1>
              {{ machine.machine_no || "Machine" }}
            </h1>

            <span
              class="mes-machine-state"
              :class="runtimeReady ? 'ready' : 'waiting'"
            >

              <span class="mes-state-dot"></span>

              {{ runtimeReady ? "SYSTEM READY" : "INITIALIZING" }}

            </span>

          </div>


          <p>

            <span v-if="machine.machine_name">
              {{ machine.machine_name }}
            </span>

            <span v-if="machine.zone">
              &middot; Zone {{ machine.zone }}
            </span>

            <span v-if="machine.machine_category">
              &middot; {{ machine.machine_category }}
            </span>

          </p>

        </div>

      </div>


      <div class="mes-command-meta">

        <div class="mes-meta-cell">

          <span>
            DATE
          </span>

          <strong>
            {{ todayLabel }}
          </strong>

        </div>


        <div class="mes-meta-cell">

          <span>
            SHIFT
          </span>

          <strong>
            {{ shiftLabel }}
          </strong>

        </div>


        <div class="mes-meta-cell">

          <span>
            TIME
          </span>

          <strong>
            {{ clockLabel }}
          </strong>

        </div>

      </div>

    </header>


    <!-- ======================================================
         COMMAND GRID
         ====================================================== -->

    <div class="mes-command-grid">

      <!-- ====================================================
           MACHINE RAIL
           ==================================================== -->

      <aside class="mes-machine-rail">

        <div class="mes-rail-head">

          <span>
            MACHINES
          </span>

          <strong>
            {{ zoneMachines.length }}
          </strong>

        </div>


        <nav
          id="oee-sph-tabs-v60"
          class="oee-sph-tabs-v60 mes-machine-list"
          aria-label="Zone machines"
        >

          <a
            v-for="item in zoneMachines"
            :key="item.id"
            class="mes-machine-link"
            :class="{
              active:
                Number(item.id)
                ===
                Number(machine.id)
            }"
            :href="machineUrl(item.id)"
            :data-machine-id="item.id"
          >

            <span class="mes-machine-link-indicator"></span>


            <span class="mes-machine-link-icon">

              <i
                class="fa fa-cog"
                aria-hidden="true"
              ></i>

            </span>


            <span class="mes-machine-link-copy">

              <strong>
                {{ item.machine_no }}
              </strong>

              <small>
                {{ item.machine_name || "Machine" }}
              </small>

            </span>


            <i
              class="fa fa-chevron-right mes-machine-link-arrow"
              aria-hidden="true"
            ></i>

          </a>

        </nav>


        <div class="mes-rail-footer">

          <span>
            ZONE
          </span>

          <strong>
            {{ machine.zone || "-" }}
          </strong>

        </div>

      </aside>


      <!-- ====================================================
           MAIN COMMAND AREA
           ==================================================== -->

      <main class="mes-command-main">

        <!-- ==================================================
             JOB EXECUTION HERO
             ================================================== -->

        <section class="mes-job-command">

          <div class="mes-job-command-top">

            <div>

              <span class="mes-section-kicker">
                ACTIVE WORK ORDER
              </span>

              <h2>
                Job Execution
              </h2>

              <p>
                Scan the Job Card to load the live manufacturing operation.
              </p>

            </div>


            <div class="mes-job-state">

              <span class="mes-job-state-dot"></span>

              READY FOR JOB

            </div>

          </div>


          <div class="mes-job-scan">

            <div class="mes-job-scan-icon">

              <i
                class="fa fa-barcode"
                aria-hidden="true"
              ></i>

            </div>


            <input
              id="machine-oee-jc-input"
              type="text"
              inputmode="numeric"
              autocomplete="off"
              placeholder="Scan or enter Job Card number"
              autofocus
            >


            <button
              id="machine-oee-fetch-btn"
              type="button"
            >

              <i
                class="fa fa-arrow-right"
                aria-hidden="true"
              ></i>

              LOAD JOB

            </button>

          </div>


          <div class="mes-job-facts">

            <div class="mes-job-fact">

              <span>
                ITEM / MODEL
              </span>

              <div
                id="machine-oee-jc-item-v2"
                class="mes-job-fact-value"
              >
                -
              </div>

            </div>


            <div class="mes-job-fact">

              <span>
                CURRENT PROCESS
              </span>

              <div
                id="machine-oee-process-select-v2"
                class="mes-job-fact-value"
              >
                Fetch a JC first
              </div>

            </div>


            <div class="mes-job-fact">

              <span>
                MACHINE
              </span>

              <div class="mes-job-fact-value">

                {{ machine.machine_no || "-" }}

              </div>

            </div>

          </div>


          <div
            id="machine-oee-jc-result-v1"
            class="jc-result-v1 mes-current-job-host"
          >

            <div class="upcoming">

              <strong>
                Machine Ready
              </strong>

              <span>
                Waiting for a Job Card.
              </span>

            </div>

          </div>

        </section>


        <!-- ==================================================
             OPERATOR + SHIFT RIBBON
             ================================================== -->

        <section class="mes-shift-ribbon">

          <div class="mes-shift-operator">

            <div class="mes-ribbon-icon">

              <i
                class="fa fa-user"
                aria-hidden="true"
              ></i>

            </div>


            <div class="mes-ribbon-content">

              <span>
                MACHINE OPERATOR
              </span>

              <div
                id="machine-oee-actual-operator-host-v1"
                class="mes-operator-runtime"
              ></div>

            </div>

          </div>


          <div class="mes-shift-controls">

            <div class="machine-shift-box-v1 machine-shift-timing-v11">

              <div class="machine-shift-controls-v11">

                <div class="machine-shift-control-v11">

                  <label for="machine-oee-shift-v1">
                    SHIFT
                  </label>

                  <select
                    id="machine-oee-shift-v1"
                    class="machine-shift-select-v1"
                  >

                    <option value="">
                      Select
                    </option>

                    <option value="Shift 1">
                      Shift 1
                    </option>

                    <option value="Shift 2">
                      Shift 2
                    </option>

                  </select>

                </div>


                <div class="machine-shift-control-v11">

                  <label for="machine-oee-shift-start-v11">
                    START
                  </label>

                  <input
                    id="machine-oee-shift-start-v11"
                    class="machine-shift-time-v11"
                    type="time"
                    disabled
                  >

                </div>


                <div class="machine-shift-control-v11">

                  <label for="machine-oee-shift-end-v11">
                    END
                  </label>

                  <input
                    id="machine-oee-shift-end-v11"
                    class="machine-shift-time-v11"
                    type="time"
                    disabled
                  >

                </div>

              </div>

            </div>

          </div>

        </section>


        <!-- ==================================================
             OPERATION PULSE
             ================================================== -->

        <section class="mes-pulse-grid">

          <article class="mes-pulse-card shift">

            <div class="mes-pulse-head">

              <span>
                SHIFT PULSE
              </span>

              <i
                class="fa fa-clock-o"
                aria-hidden="true"
              ></i>

            </div>


            <div class="mes-shift-pulse">

              <div>

                <small>
                  START
                </small>

                <strong>
                  {{ shiftStartLabel }}
                </strong>

              </div>


              <div class="mes-shift-line">

                <span></span>

              </div>


              <div>

                <small>
                  END
                </small>

                <strong>
                  {{ shiftEndLabel }}
                </strong>

              </div>

            </div>

          </article>


          <article class="mes-pulse-card">

            <div class="mes-pulse-head">

              <span>
                AVAILABILITY
              </span>

              <i
                class="fa fa-bolt"
                aria-hidden="true"
              ></i>

            </div>


            <div class="mes-pulse-value">

              <strong id="oee-kpi-plva-val-v60">
                -
              </strong>

              <span>
                PlvA
              </span>

            </div>


            <div class="mes-pulse-track">

              <div
                id="oee-kpi-plva-fill-v60"
                class="mes-pulse-fill"
              ></div>

            </div>

          </article>


          <article class="mes-pulse-card">

            <div class="mes-pulse-head">

              <span>
                PERFORMANCE
              </span>

              <i
                class="fa fa-tachometer"
                aria-hidden="true"
              ></i>

            </div>


            <div class="mes-pulse-value">

              <strong id="oee-kpi-pr-val-v60">
                -
              </strong>

              <span>
                PR
              </span>

            </div>


            <div class="mes-pulse-track">

              <div
                id="oee-kpi-pr-fill-v60"
                class="mes-pulse-fill"
              ></div>

            </div>

          </article>


          <article class="mes-pulse-card oee">

            <div class="mes-pulse-head">

              <span>
                LIVE OEE
              </span>

              <i
                class="fa fa-line-chart"
                aria-hidden="true"
              ></i>

            </div>


            <div class="mes-oee-gauge">

              <div class="mes-oee-ring">

                <div>

                  <strong id="oee-kpi-oee-val-v60">
                    -
                  </strong>

                  <span>
                    OEE
                  </span>

                </div>

              </div>

            </div>


            <div
              id="oee-kpi-oee-fill-v60"
              class="mes-pulse-fill"
              hidden
            ></div>

          </article>

        </section>


        <!-- ==================================================
             WORKSPACE NAVIGATION
             ================================================== -->

        <section class="mes-workspace">

          <div class="mes-workspace-nav">

            <button
              type="button"
              :class="{ active: activeWorkspace === 'production' }"
              @click="activeWorkspace = 'production'"
            >

              <i
                class="fa fa-industry"
                aria-hidden="true"
              ></i>

              Production

            </button>


            <button
              type="button"
              :class="{ active: activeWorkspace === 'losses' }"
              @click="activeWorkspace = 'losses'"
            >

              <i
                class="fa fa-clock-o"
                aria-hidden="true"
              ></i>

              Losses

            </button>


            <button
              type="button"
              :class="{ active: activeWorkspace === 'tooling' }"
              @click="activeWorkspace = 'tooling'"
            >

              <i
                class="fa fa-wrench"
                aria-hidden="true"
              ></i>

              Tooling

            </button>


            <button
              type="button"
              :class="{ active: activeWorkspace === 'completion' }"
              @click="activeWorkspace = 'completion'"
            >

              <i
                class="fa fa-check-circle"
                aria-hidden="true"
              ></i>

              Completion

            </button>

          </div>


          <!-- =================================================
               PRODUCTION WORKSPACE
               ================================================= -->

          <div
            v-show="activeWorkspace === 'production'"
            class="mes-workspace-pane"
          >

            <div class="mes-pane-header">

              <div>

                <span>
                  PRODUCTION CONTROL
                </span>

                <h3>
                  Quantity &amp; Cycle
                </h3>

              </div>


              <div class="mes-pane-status">

                <span></span>

                LIVE ENTRY

              </div>

            </div>


            <div class="mes-production-layout">

              <div class="mes-qty-cluster">

                <article class="mes-qty-card ok">

                  <span>
                    OK QUANTITY
                  </span>

                  <div
                    id="vue-slot-ok"
                    class="mes-runtime-control-host"
                  >

                    <strong class="mes-waiting-value">
                      -
                    </strong>

                  </div>

                </article>


                <article class="mes-qty-card reject">

                  <span>
                    REJECTED
                  </span>

                  <div
                    id="vue-slot-reject"
                    class="mes-runtime-control-host"
                  >

                    <strong class="mes-waiting-value">
                      -
                    </strong>

                  </div>

                </article>


                <article class="mes-qty-card hold">

                  <span>
                    REWORK / HOLD
                  </span>

                  <div
                    id="vue-slot-hold"
                    class="mes-runtime-control-host"
                  >

                    <strong class="mes-waiting-value">
                      -
                    </strong>

                  </div>

                </article>

              </div>


              <div class="mes-production-fields">

                <div class="mes-command-field">

                  <label>
                    OPERATION START
                  </label>

                  <div
                    id="vue-slot-op-start"
                    class="mes-runtime-field-host"
                  >

                    <span>
                      Waiting for active job
                    </span>

                  </div>

                </div>


                <div class="mes-command-field">

                  <label>
                    OPERATION STOP
                  </label>

                  <div
                    id="vue-slot-op-stop"
                    class="mes-runtime-field-host"
                  >

                    <span>
                      Waiting for active job
                    </span>

                  </div>

                </div>


                <div class="mes-command-field">

                  <label>
                    CYCLE TIME
                  </label>

                  <div class="mes-time-command">

                    <div
                      id="vue-slot-cycle-min"
                      class="mes-runtime-field-host"
                    >
                      <span>min</span>
                    </div>

                    <div
                      id="vue-slot-cycle-sec"
                      class="mes-runtime-field-host"
                    >
                      <span>sec</span>
                    </div>

                  </div>

                </div>


                <div class="mes-command-field">

                  <label>
                    LOAD / UNLOAD
                  </label>

                  <div class="mes-time-command">

                    <div
                      id="vue-slot-load-min"
                      class="mes-runtime-field-host"
                    >
                      <span>min</span>
                    </div>

                    <div
                      id="vue-slot-load-sec"
                      class="mes-runtime-field-host"
                    >
                      <span>sec</span>
                    </div>

                  </div>

                </div>

              </div>

            </div>

          </div>


          <!-- =================================================
               LOSSES WORKSPACE
               ================================================= -->

          <div
            v-show="activeWorkspace === 'losses'"
            class="mes-workspace-pane"
          >

            <div class="mes-pane-header">

              <div>

                <span>
                  MACHINE INTERRUPTION
                </span>

                <h3>
                  Loss Recording
                </h3>

              </div>


              <div class="mes-loss-badge">

                <i
                  class="fa fa-clock-o"
                  aria-hidden="true"
                ></i>

                Enter only actual loss time

              </div>

            </div>


            <LossGrid
              ref="lossGridRef"
              :run-id="activeRunId"
            />

          </div>


          <!-- =================================================
               TOOLING WORKSPACE
               ================================================= -->

          <div
            v-show="activeWorkspace === 'tooling'"
            class="mes-workspace-pane"
          >

            <div class="mes-pane-header">

              <div>

                <span>
                  TOOL MANAGEMENT
                </span>

                <h3>
                  Tooling Workbench
                </h3>

              </div>

            </div>


            <div
              id="vue-tool-host"
              class="mes-tool-runtime-host"
            >

              <div class="mes-empty-runtime">

                <i
                  class="fa fa-wrench"
                  aria-hidden="true"
                ></i>

                <strong>
                  Tooling will appear here
                </strong>

                <span>
                  Tool UID, position, life and remarks will be managed here.
                </span>

              </div>

            </div>

          </div>


          <!-- =================================================
               COMPLETION WORKSPACE
               ================================================= -->

          <div
            v-show="activeWorkspace === 'completion'"
            class="mes-workspace-pane"
          >

            <div class="mes-pane-header">

              <div>

                <span>
                  OPERATION CLOSEOUT
                </span>

                <h3>
                  Complete Operation
                </h3>

              </div>

            </div>


            <div class="mes-completion-grid">

              <div class="mes-command-field">

                <label>
                  REJECTION REASON
                </label>

                <div
                  id="vue-slot-rejection"
                  class="mes-runtime-field-host large"
                >

                  <span>
                    Optional
                  </span>

                </div>

              </div>


              <div class="mes-command-field">

                <label>
                  COMPLETION REMARK
                </label>

                <div
                  id="vue-slot-remark"
                  class="mes-runtime-field-host large"
                >

                  <span>
                    Optional
                  </span>

                </div>

              </div>

            </div>


            <div
              id="vue-action-host"
              class="mes-completion-actions"
            >

              <span class="mes-action-note">
                Load an active Job Card to enable completion actions.
              </span>

            </div>

          </div>

        </section>


        <!-- Runtime-only live calculation host -->

        <div
          id="machine-live-oee-host-v1"
          class="mes-runtime-hidden"
        ></div>


        <!-- Old dynamic workspace remains hidden.
             Real controls are moved into the Vue command panes. -->

      </main>

    </div>

  </div>

</template>


<script setup>

import {
  computed,
  nextTick,
  onBeforeUnmount,
  onMounted,
  ref
} from "vue";

/* OEE_VUE_LOSSGRID_V1 */
import LossGrid from "./components/LossGrid.vue";
import { api } from "./api.js";


const boot =
  window.NMTG_MACHINE_OEE_BOOTSTRAP
  || {};


const activeWorkspace =
  ref("production");


/* OEE_VUE_LOSSGRID_V1
 *
 * The run id comes from the server, not from a legacy
 * module-scoped variable, so the Vue side never reaches into
 * the old script's internals.
 */
const activeRunId =
  ref(null);


const lossGridRef =
  ref(null);


let runPollTimer =
  null;


async function refreshActiveRun() {

  const machineId =
    Number(
      (boot.machine && boot.machine.id) || 0
    );


  if (!machineId) {
    return;
  }


  try {

    const data =
      await api.activeRun(machineId);


    const next =
      data && data.run
        ? Number(data.run.run_id)
        : null;


    if (next !== activeRunId.value) {
      activeRunId.value = next;
    }

  } catch (_) {
    /* leave the last known value in place */
  }

}


/*
 * The legacy completion flow calls this before completing a
 * job. The old grid is no longer on screen, so without this
 * redirect completing would write an empty grid over whatever
 * the operator just typed into the Vue one.
 */
function installLossSaveBridge() {

  const current =
    window.machineOeeSaveCurrentRunLossesCoreV44;


  if (
    typeof current === "function"
    &&
    current.__vueLossV1 === true
  ) {
    return;
  }


  const bridged =
    async function () {

      const grid =
        lossGridRef.value;


      if (
        grid
        &&
        typeof grid.save === "function"
      ) {
        return await grid.save();
      }


      if (typeof current === "function") {
        return await current.apply(this, arguments);
      }


      return true;
    };


  bridged.__vueLossV1 =
    true;


  window.machineOeeSaveCurrentRunLossesCoreV44 =
    bridged;

}


const runtimeReady =
  ref(false);


const shiftLabel =
  ref("-");


const shiftStartLabel =
  ref("--:--");


const shiftEndLabel =
  ref("--:--");


const clockLabel =
  ref("");


const machine =
  computed(
    function () {

      return boot.machine || {};

    }
  );


const zoneMachines =
  computed(
    function () {

      return Array.isArray(
        boot.zone_machines
      )
        ? boot.zone_machines
        : [];

    }
  );


const todayLabel =
  computed(
    function () {

      const now =
        new Date();


      return now.toLocaleDateString(
        "en-GB",
        {
          day:
            "2-digit",

          month:
            "short",

          year:
            "numeric"
        }
      );

    }
  );


let clockTimer =
  null;


let bridgeTimer =
  null;


function machineUrl(
  machineId
) {

  const params =
    new URLSearchParams();


  params.set(
    "machine_id",
    String(machineId)
  );


  return (
    "/oee-machine/operator-vue?"
    +
    params.toString()
  );
}


function updateClock() {

  clockLabel.value =
    new Date().toLocaleTimeString(
      "en-GB",
      {
        hour:
          "2-digit",

        minute:
          "2-digit",

        second:
          "2-digit",

        hour12:
          false
      }
    );

}


function syncShiftStatus() {

  const shift =
    document.getElementById(
      "machine-oee-shift-v1"
    );


  const start =
    document.getElementById(
      "machine-oee-shift-start-v11"
    );


  const end =
    document.getElementById(
      "machine-oee-shift-end-v11"
    );


  shiftLabel.value =
    String(
      shift?.value || "-"
    );


  shiftStartLabel.value =
    String(
      start?.value || "--:--"
    );


  shiftEndLabel.value =
    String(
      end?.value || "--:--"
    );

}


function clearPlaceholder(
  host
) {

  if (!host) {
    return;
  }


  host
    .querySelectorAll(
      ".mes-waiting-value,"
      +
      ".mes-empty-runtime,"
      +
      ":scope > span"
    )
    .forEach(
      function (item) {

        item.remove();

      }
    );

}


function moveElement(
  element,
  hostId
) {

  const host =
    document.getElementById(
      hostId
    );


  if (
    !element
    ||
    !host
  ) {

    return false;
  }


  if (
    element.parentElement === host
  ) {

    return true;
  }


  clearPlaceholder(
    host
  );


  host.appendChild(
    element
  );


  return true;
}


function moveById(
  elementId,
  hostId
) {

  return moveElement(
    document.getElementById(
      elementId
    ),
    hostId
  );

}


function moveQtyControl(
  inputId,
  hostId
) {

  const input =
    document.getElementById(
      inputId
    );


  if (!input) {

    return false;
  }


  const counter =
    input.closest(
      ".oee-qty-counter-v8"
    );


  if (counter) {

    return moveElement(
      counter,
      hostId
    );
  }


  return moveElement(
    input,
    hostId
  );

}


function dockRuntimeControls() {

  syncShiftStatus();


  const workspace =
    document.getElementById(
      "machine-oee-direct-entry-v3"
    );


  if (!workspace) {

    return false;
  }


  moveQtyControl(
    "machine-oee-ok-qty-v1",
    "vue-slot-ok"
  );


  moveQtyControl(
    "machine-oee-rejected-qty-v1",
    "vue-slot-reject"
  );


  moveQtyControl(
    "machine-oee-hold-qty-v1",
    "vue-slot-hold"
  );


  moveById(
    "oee-direct-start-time-v3",
    "vue-slot-op-start"
  );


  moveById(
    "oee-direct-stop-time-v3",
    "vue-slot-op-stop"
  );


  moveById(
    "machine-oee-cycle-min-v1",
    "vue-slot-cycle-min"
  );


  moveById(
    "machine-oee-cycle-sec-v1",
    "vue-slot-cycle-sec"
  );


  moveById(
    "machine-oee-load-min-v1",
    "vue-slot-load-min"
  );


  moveById(
    "machine-oee-load-sec-v1",
    "vue-slot-load-sec"
  );


  moveById(
    "machine-oee-rejection-reason-v1",
    "vue-slot-rejection"
  );


  moveById(
    "machine-oee-complete-remark-v1",
    "vue-slot-remark"
  );


  /* OEE_VUE_LOSSGRID_V1
   *
   * The loss grid is a Vue component now, so the legacy grid is
   * no longer docked. It stays inside the hidden direct-entry
   * section, which means there is exactly one grid an operator
   * can type into.
   */
  installLossSaveBridge();


  const toolSection =
    document.querySelector(
      ".machine-oee-tool-section-v1"
    );


  if (toolSection) {

    toolSection.classList.add(
      "vue-tool-docked"
    );


    moveElement(
      toolSection,
      "vue-tool-host"
    );
  }


  const actionHost =
    document.getElementById(
      "vue-action-host"
    );


  if (actionHost) {

    const feedback =
      document.getElementById(
        "oee-direct-feedback-v3"
      );


    const completeFeedback =
      document.getElementById(
        "machine-oee-complete-feedback-v1"
      );


    const save =
      document.getElementById(
        "oee-direct-save-v3"
      );


    const complete =
      document.getElementById(
        "machine-oee-complete-btn-v1"
      );


    if (
      feedback
      ||
      completeFeedback
      ||
      save
      ||
      complete
    ) {

      actionHost
        .querySelectorAll(
          ".mes-action-note"
        )
        .forEach(
          function (item) {

            item.remove();

          }
        );
    }


    if (feedback) {

      actionHost.appendChild(
        feedback
      );
    }


    if (completeFeedback) {

      actionHost.appendChild(
        completeFeedback
      );
    }


    if (save) {

      actionHost.appendChild(
        save
      );
    }


    if (complete) {

      actionHost.appendChild(
        complete
      );
    }
  }


  runtimeReady.value =
    true;


  return true;

}


function loadLegacyRuntime() {

  if (
    window
      .__NMTG_OEE_MACHINE_LEGACY_LOADED__
  ) {

    return;
  }


  const legacyUrl =
    String(
      boot.legacy_js_url || ""
    ).trim();


  if (!legacyUrl) {

    console.error(
      "OEE runtime URL is missing."
    );

    return;
  }


  window
    .__NMTG_OEE_MACHINE_LEGACY_LOADED__ =
      true;


  const script =
    document.createElement(
      "script"
    );


  script.src =
    legacyUrl;


  script.async =
    false;


  script.dataset.vueBridge =
    "mes-command-center";


  script.addEventListener(
    "load",
    function () {

      window.setTimeout(
        dockRuntimeControls,
        250
      );

    }
  );


  script.addEventListener(
    "error",
    function () {

      window
        .__NMTG_OEE_MACHINE_LEGACY_LOADED__ =
          false;


      console.error(
        "Unable to load OEE runtime."
      );

    }
  );


  document.body.appendChild(
    script
  );

}


onMounted(
  async function () {

    document.body.classList.add(
      "mes-command-center-page"
    );


    updateClock();


    clockTimer =
      window.setInterval(
        updateClock,
        1000
      );


    await nextTick();


    window.NMTG_MACHINE_OEE_CONTEXT =
      boot.context || {};


    loadLegacyRuntime();


    /*
     * Functional bridge only.
     * It does not fetch data and does not reload anything.
     * It only docks legacy controls after the runtime creates them.
     */

    bridgeTimer =
      window.setInterval(
        dockRuntimeControls,
        400
      );


    /* OEE_VUE_LOSSGRID_V1 */
    refreshActiveRun();

    runPollTimer =
      window.setInterval(
        refreshActiveRun,
        5000
      );

  }
);


onBeforeUnmount(
  function () {

    document.body.classList.remove(
      "mes-command-center-page"
    );


    if (clockTimer) {

      window.clearInterval(
        clockTimer
      );
    }


    if (bridgeTimer) {

      window.clearInterval(
        bridgeTimer
      );
    }


    /* OEE_VUE_LOSSGRID_V1 */
    if (runPollTimer) {

      window.clearInterval(
        runPollTimer
      );
    }

  }
);

</script>


<style>

/* ============================================================
   MES MACHINE COMMAND CENTER
   VUE PILOT - FROM SCRATCH
   ============================================================ */


.mes-command-center-page {

    background:
        #eef2f6 !important;
}


.mes-command-page {

    --mes-bg:
        #eef2f6;

    --mes-panel:
        #ffffff;

    --mes-panel-soft:
        #f7f9fb;

    --mes-line:
        #dde4ea;

    --mes-line-strong:
        #cad4dc;

    --mes-text:
        #17212b;

    --mes-muted:
        #6e7c89;

    --mes-blue:
        #1769d2;

    --mes-blue-soft:
        #edf5ff;

    --mes-green:
        #168252;

    --mes-green-soft:
        #eaf8f1;

    --mes-red:
        #d63c3c;

    --mes-orange:
        #d88818;

    box-sizing:
        border-box;

    width:
        100%;

    min-height:
        100vh;

    padding:
        18px 22px 32px;

    background:
        var(--mes-bg);

    color:
        var(--mes-text);

    font-family:
        "IBM Plex Sans",
        Arial,
        sans-serif;
}


/* ============================================================
   COMMAND HEADER
   ============================================================ */

.mes-command-header {

    min-height:
        86px;

    display:
        flex;

    align-items:
        center;

    justify-content:
        space-between;

    gap:
        24px;

    margin-bottom:
        14px;

    padding:
        14px 18px;

    background:
        #101923;

    border:
        1px solid #101923;

    border-radius:
        12px;

    box-shadow:
        0 10px 24px rgba(20, 32, 45, .08);

    color:
        #ffffff;
}


.mes-command-identity {

    display:
        flex;

    align-items:
        center;

    gap:
        15px;
}


.mes-machine-icon {

    width:
        48px;

    height:
        48px;

    display:
        flex;

    align-items:
        center;

    justify-content:
        center;

    flex:
        0 0 48px;

    border:
        1px solid rgba(255,255,255,.14);

    border-radius:
        11px;

    background:
        rgba(255,255,255,.08);

    font-size:
        18px;
}


.mes-eyebrow {

    margin-bottom:
        4px;

    color:
        #8fa3b6;

    font-size:
        8px;

    font-weight:
        700;

    letter-spacing:
        1.4px;
}


.mes-machine-title-row {

    display:
        flex;

    align-items:
        center;

    gap:
        10px;
}


.mes-machine-title-row h1 {

    margin:
        0;

    font-size:
        23px;

    line-height:
        1.1;

    font-weight:
        650;

    letter-spacing:
        -.2px;
}


.mes-command-identity p {

    margin:
        5px 0 0;

    color:
        #9fb0bf;

    font-size:
        10px;
}


.mes-machine-state {

    min-height:
        24px;

    display:
        inline-flex;

    align-items:
        center;

    gap:
        6px;

    padding:
        0 9px;

    border:
        1px solid rgba(255,255,255,.12);

    border-radius:
        999px;

    font-size:
        8px;

    font-weight:
        700;

    letter-spacing:
        .4px;
}


.mes-machine-state.ready {

    color:
        #8df0bd;

    background:
        rgba(23, 143, 86, .13);
}


.mes-machine-state.waiting {

    color:
        #ffd991;

    background:
        rgba(216, 136, 24, .12);
}


.mes-state-dot {

    width:
        6px;

    height:
        6px;

    border-radius:
        50%;

    background:
        currentColor;

    box-shadow:
        0 0 0 4px rgba(255,255,255,.04);
}


.mes-command-meta {

    display:
        flex;

    align-items:
        stretch;

    align-self:
        stretch;
}


.mes-meta-cell {

    min-width:
        96px;

    display:
        flex;

    flex-direction:
        column;

    justify-content:
        center;

    padding:
        0 15px;

    border-left:
        1px solid rgba(255,255,255,.1);
}


.mes-meta-cell span {

    margin-bottom:
        5px;

    color:
        #7e93a6;

    font-size:
        7px;

    font-weight:
        700;

    letter-spacing:
        1px;
}


.mes-meta-cell strong {

    color:
        #ffffff;

    font-size:
        11px;

    font-weight:
        550;

    white-space:
        nowrap;
}


/* ============================================================
   MAIN GRID
   ============================================================ */

.mes-command-grid {

    display:
        grid;

    grid-template-columns:
        205px minmax(0, 1fr);

    gap:
        14px;

    align-items:
        start;
}


/* ============================================================
   MACHINE RAIL
   ============================================================ */

.mes-machine-rail {

    position:
        sticky;

    top:
        14px;

    min-height:
        620px;

    overflow:
        hidden;

    background:
        #17222d;

    border:
        1px solid #17222d;

    border-radius:
        12px;

    box-shadow:
        0 8px 20px rgba(29, 46, 61, .06);
}


.mes-rail-head {

    height:
        48px;

    display:
        flex;

    align-items:
        center;

    justify-content:
        space-between;

    padding:
        0 14px;

    border-bottom:
        1px solid rgba(255,255,255,.08);
}


.mes-rail-head span,
.mes-rail-footer span {

    color:
        #7f94a6;

    font-size:
        8px;

    font-weight:
        700;

    letter-spacing:
        1px;
}


.mes-rail-head strong {

    min-width:
        23px;

    height:
        23px;

    display:
        inline-flex;

    align-items:
        center;

    justify-content:
        center;

    color:
        #c8d4de;

    background:
        rgba(255,255,255,.07);

    border-radius:
        6px;

    font-size:
        9px;
}


.mes-machine-list {

    display:
        flex !important;

    flex-direction:
        column !important;

    gap:
        3px !important;

    padding:
        8px !important;

    margin:
        0 !important;

    border:
        0 !important;

    background:
        transparent !important;

    box-shadow:
        none !important;
}


.mes-machine-link {

    position:
        relative;

    min-height:
        54px;

    display:
        grid;

    grid-template-columns:
        31px minmax(0,1fr) 14px;

    align-items:
        center;

    gap:
        8px;

    padding:
        0 9px;

    overflow:
        hidden;

    color:
        #b9c7d2;

    text-decoration:
        none;

    border:
        1px solid transparent;

    border-radius:
        8px;

    background:
        transparent;
}


.mes-machine-link:hover {

    background:
        rgba(255,255,255,.055);
}


.mes-machine-link.active {

    color:
        #ffffff;

    background:
        #21354b;

    border-color:
        #2b4762;
}


.mes-machine-link-indicator {

    position:
        absolute;

    left:
        0;

    top:
        11px;

    bottom:
        11px;

    width:
        3px;

    border-radius:
        0 3px 3px 0;

    background:
        transparent;
}


.mes-machine-link.active
.mes-machine-link-indicator {

    background:
        #37a1ff;
}


.mes-machine-link-icon {

    width:
        29px;

    height:
        29px;

    display:
        flex;

    align-items:
        center;

    justify-content:
        center;

    border-radius:
        7px;

    background:
        rgba(255,255,255,.06);

    font-size:
        10px;
}


.mes-machine-link.active
.mes-machine-link-icon {

    color:
        #8dcaff;

    background:
        rgba(64, 157, 242, .13);
}


.mes-machine-link-copy {

    min-width:
        0;

    display:
        flex;

    flex-direction:
        column;

    gap:
        3px;
}


.mes-machine-link-copy strong {

    font-size:
        10px;

    font-weight:
        600;
}


.mes-machine-link-copy small {

    overflow:
        hidden;

    color:
        #71879a;

    font-size:
        7px;

    white-space:
        nowrap;

    text-overflow:
        ellipsis;
}


.mes-machine-link.active
.mes-machine-link-copy small {

    color:
        #8ba3b6;
}


.mes-machine-link-arrow {

    color:
        #526a7e;

    font-size:
        7px;
}


.mes-rail-footer {

    position:
        absolute;

    left:
        0;

    right:
        0;

    bottom:
        0;

    min-height:
        55px;

    display:
        flex;

    align-items:
        center;

    justify-content:
        space-between;

    padding:
        0 14px;

    border-top:
        1px solid rgba(255,255,255,.08);
}


.mes-rail-footer strong {

    color:
        #d3dce4;

    font-size:
        11px;
}


/* ============================================================
   MAIN CONTENT
   ============================================================ */

.mes-command-main {

    min-width:
        0;
}


/* ============================================================
   JOB COMMAND
   ============================================================ */

.mes-job-command {

    margin-bottom:
        12px;

    padding:
        18px;

    background:
        var(--mes-panel);

    border:
        1px solid var(--mes-line);

    border-radius:
        12px;

    box-shadow:
        0 4px 14px rgba(41, 55, 70, .04);
}


.mes-job-command-top {

    display:
        flex;

    align-items:
        flex-start;

    justify-content:
        space-between;

    gap:
        20px;

    margin-bottom:
        16px;
}


.mes-section-kicker {

    display:
        block;

    margin-bottom:
        4px;

    color:
        var(--mes-blue);

    font-size:
        7px;

    font-weight:
        700;

    letter-spacing:
        1.1px;
}


.mes-job-command-top h2 {

    margin:
        0;

    color:
        var(--mes-text);

    font-size:
        18px;

    font-weight:
        650;
}


.mes-job-command-top p {

    margin:
        4px 0 0;

    color:
        var(--mes-muted);

    font-size:
        9px;
}


.mes-job-state {

    min-height:
        29px;

    display:
        inline-flex;

    align-items:
        center;

    gap:
        7px;

    padding:
        0 10px;

    color:
        var(--mes-green);

    background:
        var(--mes-green-soft);

    border:
        1px solid #cdebdc;

    border-radius:
        999px;

    font-size:
        8px;

    font-weight:
        700;
}


.mes-job-state-dot {

    width:
        6px;

    height:
        6px;

    border-radius:
        50%;

    background:
        var(--mes-green);
}


.mes-job-scan {

    height:
        54px;

    display:
        grid;

    grid-template-columns:
        50px minmax(0,1fr) auto;

    align-items:
        stretch;

    margin-bottom:
        14px;

    overflow:
        hidden;

    border:
        1px solid #bfcbd5;

    border-radius:
        9px;

    background:
        #ffffff;

    transition:
        border-color .12s ease,
        box-shadow .12s ease;
}


.mes-job-scan:focus-within {

    border-color:
        #4a97e8;

    box-shadow:
        0 0 0 3px rgba(45, 135, 226, .08);
}


.mes-job-scan-icon {

    display:
        flex;

    align-items:
        center;

    justify-content:
        center;

    color:
        #71808d;

    background:
        #f4f7f9;

    border-right:
        1px solid var(--mes-line);

    font-size:
        15px;
}


.mes-job-scan input {

    min-width:
        0;

    padding:
        0 15px;

    color:
        var(--mes-text);

    background:
        transparent;

    border:
        0;

    outline:
        0;

    font-family:
        inherit;

    font-size:
        14px;

    font-weight:
        500;
}


.mes-job-scan input::placeholder {

    color:
        #94a1ad;

    font-weight:
        400;
}


.mes-job-scan button {

    min-width:
        125px;

    display:
        inline-flex;

    align-items:
        center;

    justify-content:
        center;

    gap:
        8px;

    padding:
        0 17px;

    color:
        #ffffff;

    background:
        var(--mes-blue);

    border:
        0;

    font-family:
        inherit;

    font-size:
        9px;

    font-weight:
        700;

    letter-spacing:
        .3px;

    cursor:
        pointer;
}


.mes-job-scan button:hover {

    background:
        #125dbb;
}


.mes-job-facts {

    display:
        grid;

    grid-template-columns:
        1.35fr 1fr .65fr;

    gap:
        8px;

    margin-bottom:
        10px;
}


.mes-job-fact {

    min-width:
        0;

    padding:
        9px 11px;

    background:
        var(--mes-panel-soft);

    border:
        1px solid #e3e8ec;

    border-radius:
        7px;
}


.mes-job-fact > span {

    display:
        block;

    margin-bottom:
        5px;

    color:
        #84919c;

    font-size:
        7px;

    font-weight:
        700;

    letter-spacing:
        .5px;
}


.mes-job-fact-value {

    overflow:
        hidden;

    color:
        #2b3640;

    font-size:
        10px;

    font-weight:
        550;

    white-space:
        nowrap;

    text-overflow:
        ellipsis;
}


.mes-current-job-host {

    margin:
        0 !important;

    padding:
        0 !important;

    border:
        0 !important;

    background:
        transparent !important;

    box-shadow:
        none !important;
}


/* ============================================================
   SHIFT RIBBON
   ============================================================ */

.mes-shift-ribbon {

    min-height:
        76px;

    display:
        grid;

    grid-template-columns:
        minmax(320px,.9fr)
        minmax(520px,1.1fr);

    margin-bottom:
        12px;

    background:
        #ffffff;

    border:
        1px solid var(--mes-line);

    border-radius:
        12px;

    overflow:
        hidden;

    box-shadow:
        0 4px 14px rgba(41, 55, 70, .035);
}


.mes-shift-operator {

    min-width:
        0;

    display:
        grid;

    grid-template-columns:
        41px minmax(0,1fr);

    align-items:
        center;

    gap:
        11px;

    padding:
        12px 15px;

    border-right:
        1px solid var(--mes-line);
}


.mes-ribbon-icon {

    width:
        39px;

    height:
        39px;

    display:
        flex;

    align-items:
        center;

    justify-content:
        center;

    color:
        #2e79c7;

    background:
        #eef6fe;

    border:
        1px solid #d7e8f9;

    border-radius:
        9px;
}


.mes-ribbon-content {

    min-width:
        0;
}


.mes-ribbon-content > span {

    display:
        block;

    margin-bottom:
        4px;

    color:
        #85929d;

    font-size:
        7px;

    font-weight:
        700;

    letter-spacing:
        .6px;
}


.mes-operator-runtime {

    min-width:
        0;
}


.mes-shift-controls {

    padding:
        11px 14px;
}


.mes-command-center-page
.machine-shift-box-v1 {

    margin:
        0 !important;

    padding:
        0 !important;

    background:
        transparent !important;

    border:
        0 !important;

    box-shadow:
        none !important;
}


.mes-command-center-page
.machine-shift-controls-v11 {

    display:
        grid !important;

    grid-template-columns:
        1fr 1fr 1fr !important;

    gap:
        8px !important;
}


.mes-command-center-page
.machine-shift-control-v11 {

    min-width:
        0 !important;

    margin:
        0 !important;
}


.mes-command-center-page
.machine-shift-control-v11 label {

    display:
        block !important;

    margin:
        0 0 4px !important;

    color:
        #84919c !important;

    font-size:
        7px !important;

    font-weight:
        700 !important;
}


.mes-command-center-page
.machine-shift-control-v11 input,

.mes-command-center-page
.machine-shift-control-v11 select {

    box-sizing:
        border-box !important;

    width:
        100% !important;

    height:
        34px !important;

    min-height:
        34px !important;

    padding:
        0 9px !important;

    color:
        #29343d !important;

    background:
        #f7f9fb !important;

    border:
        1px solid #dce3e8 !important;

    border-radius:
        6px !important;

    box-shadow:
        none !important;

    outline:
        0 !important;

    font-family:
        inherit !important;

    font-size:
        9px !important;
}


/* ============================================================
   OPERATOR LEGACY HOST RESET
   ============================================================ */

.mes-command-center-page
#machine-oee-actual-operator-host-v1 {

    margin:
        0 !important;

    padding:
        0 !important;

    background:
        transparent !important;

    border:
        0 !important;

    box-shadow:
        none !important;
}


.mes-command-center-page
#machine-oee-actual-operator-host-v1
input {

    box-sizing:
        border-box !important;

    width:
        100% !important;

    height:
        34px !important;

    padding:
        0 10px !important;

    color:
        #29343d !important;

    background:
        #f7f9fb !important;

    border:
        1px solid #dce3e8 !important;

    border-radius:
        6px !important;

    box-shadow:
        none !important;
}


/* ============================================================
   PULSE CARDS
   ============================================================ */

.mes-pulse-grid {

    display:
        grid;

    grid-template-columns:
        1.25fr .8fr .8fr .95fr;

    gap:
        10px;

    margin-bottom:
        12px;
}


.mes-pulse-card {

    min-height:
        118px;

    padding:
        13px 14px;

    background:
        #ffffff;

    border:
        1px solid var(--mes-line);

    border-radius:
        11px;

    box-shadow:
        0 4px 12px rgba(38, 54, 68, .03);
}


.mes-pulse-card.oee {

    background:
        #17222d;

    border-color:
        #17222d;
}


.mes-pulse-head {

    display:
        flex;

    align-items:
        center;

    justify-content:
        space-between;

    color:
        #83909b;

    font-size:
        7px;

    font-weight:
        700;

    letter-spacing:
        .6px;
}


.mes-pulse-card.oee
.mes-pulse-head {

    color:
        #8499aa;
}


.mes-pulse-value {

    display:
        flex;

    align-items:
        baseline;

    gap:
        7px;

    margin:
        17px 0 12px;
}


.mes-pulse-value strong {

    color:
        #1a2833;

    font-size:
        24px;

    line-height:
        1;

    font-weight:
        650;
}


.mes-pulse-value span {

    color:
        #84919c;

    font-size:
        8px;

    font-weight:
        600;
}


.mes-pulse-track {

    height:
        5px;

    overflow:
        hidden;

    background:
        #e8edf1;

    border-radius:
        999px;
}


.mes-pulse-fill {

    width:
        0%;

    height:
        100%;

    background:
        var(--mes-blue);

    border-radius:
        inherit;

    transition:
        width .2s ease;
}


.mes-shift-pulse {

    display:
        grid;

    grid-template-columns:
        auto minmax(50px,1fr) auto;

    align-items:
        center;

    gap:
        10px;

    margin-top:
        24px;
}


.mes-shift-pulse small {

    display:
        block;

    margin-bottom:
        3px;

    color:
        #929da6;

    font-size:
        6px;

    font-weight:
        700;
}


.mes-shift-pulse strong {

    font-size:
        13px;

    font-weight:
        600;
}


.mes-shift-line {

    position:
        relative;

    height:
        2px;

    background:
        #dbe3e9;
}


.mes-shift-line::before,
.mes-shift-line::after {

    content:
        "";

    position:
        absolute;

    top:
        50%;

    width:
        7px;

    height:
        7px;

    transform:
        translateY(-50%);

    border:
        2px solid #8aa2b5;

    border-radius:
        50%;

    background:
        #ffffff;
}


.mes-shift-line::before {

    left:
        -2px;
}


.mes-shift-line::after {

    right:
        -2px;
}


.mes-oee-gauge {

    display:
        flex;

    justify-content:
        center;

    margin-top:
        7px;
}


.mes-oee-ring {

    width:
        72px;

    height:
        72px;

    display:
        flex;

    align-items:
        center;

    justify-content:
        center;

    border:
        7px solid #263848;

    border-top-color:
        #32a675;

    border-right-color:
        #32a675;

    border-radius:
        50%;

    transform:
        rotate(18deg);
}


.mes-oee-ring > div {

    display:
        flex;

    flex-direction:
        column;

    align-items:
        center;

    transform:
        rotate(-18deg);
}


.mes-oee-ring strong {

    color:
        #ffffff;

    font-size:
        17px;

    font-weight:
        650;
}


.mes-oee-ring span {

    margin-top:
        2px;

    color:
        #8297a8;

    font-size:
        6px;

    font-weight:
        700;
}


/* ============================================================
   WORKSPACE
   ============================================================ */

.mes-workspace {

    overflow:
        hidden;

    background:
        #ffffff;

    border:
        1px solid var(--mes-line);

    border-radius:
        12px;

    box-shadow:
        0 5px 15px rgba(40, 55, 69, .035);
}


.mes-workspace-nav {

    min-height:
        55px;

    display:
        flex;

    align-items:
        stretch;

    gap:
        3px;

    padding:
        0 13px;

    background:
        #f7f9fb;

    border-bottom:
        1px solid var(--mes-line);
}


.mes-workspace-nav button {

    position:
        relative;

    min-width:
        115px;

    display:
        inline-flex;

    align-items:
        center;

    justify-content:
        center;

    gap:
        7px;

    padding:
        0 13px;

    color:
        #687682;

    background:
        transparent;

    border:
        0;

    font-family:
        inherit;

    font-size:
        9px;

    font-weight:
        600;

    cursor:
        pointer;
}


.mes-workspace-nav button:hover {

    color:
        #2f3d48;
}


.mes-workspace-nav button.active {

    color:
        var(--mes-blue);
}


.mes-workspace-nav button.active::after {

    content:
        "";

    position:
        absolute;

    left:
        10px;

    right:
        10px;

    bottom:
        -1px;

    height:
        2px;

    background:
        var(--mes-blue);
}


.mes-workspace-pane {

    min-height:
        340px;

    padding:
        17px;
}


.mes-pane-header {

    display:
        flex;

    align-items:
        center;

    justify-content:
        space-between;

    gap:
        15px;

    margin-bottom:
        15px;
}


.mes-pane-header span {

    display:
        block;

    margin-bottom:
        3px;

    color:
        #8a97a2;

    font-size:
        7px;

    font-weight:
        700;

    letter-spacing:
        .8px;
}


.mes-pane-header h3 {

    margin:
        0;

    color:
        #26323c;

    font-size:
        15px;

    font-weight:
        650;
}


.mes-pane-status {

    min-height:
        27px;

    display:
        inline-flex;

    align-items:
        center;

    gap:
        6px;

    padding:
        0 9px;

    color:
        #277d58;

    background:
        #eff8f4;

    border:
        1px solid #d2e9dd;

    border-radius:
        999px;

    font-size:
        7px;

    font-weight:
        700;
}


.mes-pane-status span {

    width:
        6px;

    height:
        6px;

    margin:
        0;

    border-radius:
        50%;

    background:
        #2a9b68;
}


.mes-loss-badge {

    display:
        flex;

    align-items:
        center;

    gap:
        7px;

    color:
        #7d8993;

    font-size:
        8px;
}


/* ============================================================
   PRODUCTION COMMAND
   ============================================================ */

.mes-production-layout {

    display:
        grid;

    grid-template-columns:
        .92fr 1.08fr;

    gap:
        14px;
}


.mes-qty-cluster {

    display:
        grid;

    grid-template-columns:
        repeat(3,1fr);

    gap:
        8px;
}


.mes-qty-card {

    min-height:
        145px;

    display:
        flex;

    flex-direction:
        column;

    justify-content:
        space-between;

    padding:
        13px;

    border:
        1px solid var(--mes-line);

    border-radius:
        10px;

    background:
        #f8fafb;
}


.mes-qty-card.ok {

    border-top:
        3px solid #2b9d68;
}


.mes-qty-card.reject {

    border-top:
        3px solid #d45151;
}


.mes-qty-card.hold {

    border-top:
        3px solid #d89125;
}


.mes-qty-card > span {

    color:
        #7c8993;

    font-size:
        7px;

    font-weight:
        700;

    letter-spacing:
        .45px;
}


.mes-runtime-control-host {

    min-height:
        73px;

    display:
        flex;

    align-items:
        center;

    justify-content:
        center;
}


.mes-waiting-value {

    color:
        #a5afb7;

    font-size:
        27px;

    font-weight:
        500;
}


.mes-command-center-page
.mes-runtime-control-host
.oee-qty-counter-v8 {

    width:
        100% !important;

    min-height:
        54px !important;

    display:
        grid !important;

    grid-template-columns:
        35px 1fr 35px !important;

    align-items:
        center !important;

    margin:
        0 !important;

    padding:
        0 !important;

    border:
        1px solid #d8e0e6 !important;

    border-radius:
        8px !important;

    background:
        #ffffff !important;

    box-shadow:
        none !important;
}


.mes-command-center-page
.mes-runtime-control-host
.oee-qty-btn-v8 {

    height:
        100% !important;

    border:
        0 !important;

    background:
        #f4f7f9 !important;

    box-shadow:
        none !important;

    color:
        #60717e !important;
}


.mes-command-center-page
.mes-runtime-control-host
input {

    width:
        100% !important;

    height:
        45px !important;

    padding:
        0 !important;

    border:
        0 !important;

    background:
        transparent !important;

    box-shadow:
        none !important;

    text-align:
        center !important;

    font-size:
        22px !important;

    font-weight:
        650 !important;
}


.mes-production-fields {

    display:
        grid;

    grid-template-columns:
        1fr 1fr;

    gap:
        10px;
}


.mes-command-field {

    min-width:
        0;

    padding:
        11px;

    background:
        #f8fafb;

    border:
        1px solid var(--mes-line);

    border-radius:
        9px;
}


.mes-command-field label {

    display:
        block;

    margin-bottom:
        7px;

    color:
        #7d8a94;

    font-size:
        7px;

    font-weight:
        700;

    letter-spacing:
        .4px;
}


.mes-runtime-field-host {

    min-height:
        37px;

    display:
        flex;

    align-items:
        center;

    color:
        #9ba6ae;

    font-size:
        9px;
}


.mes-runtime-field-host.large {

    min-height:
        42px;
}


.mes-runtime-field-host input,
.mes-runtime-field-host select {

    box-sizing:
        border-box !important;

    width:
        100% !important;

    height:
        37px !important;

    margin:
        0 !important;

    padding:
        0 10px !important;

    color:
        #27343e !important;

    background:
        #ffffff !important;

    border:
        1px solid #d8e0e6 !important;

    border-radius:
        6px !important;

    box-shadow:
        none !important;

    outline:
        0 !important;

    font-family:
        inherit !important;
}


.mes-time-command {

    display:
        grid;

    grid-template-columns:
        1fr 1fr;

    gap:
        6px;
}


/* ============================================================
   LOSSES
   ============================================================ */

.mes-loss-command-grid {

    min-height:
        250px;
}


.mes-command-center-page
#oee-direct-loss-grid-v3 {

    display:
        grid !important;

    grid-template-columns:
        repeat(3, minmax(0,1fr)) !important;

    gap:
        8px !important;

    margin:
        0 !important;

    padding:
        0 !important;

    background:
        transparent !important;
}


.mes-command-center-page
#oee-direct-loss-grid-v3 > * {

    margin:
        0 !important;

    border:
        1px solid #e0e6eb !important;

    border-radius:
        8px !important;

    background:
        #f9fafb !important;

    box-shadow:
        none !important;
}


.mes-empty-runtime {

    min-height:
        220px;

    display:
        flex;

    flex-direction:
        column;

    align-items:
        center;

    justify-content:
        center;

    gap:
        7px;

    color:
        #99a5ae;

    border:
        1px dashed #d9e1e7;

    border-radius:
        9px;

    background:
        #fafbfc;
}


.mes-empty-runtime i {

    margin-bottom:
        4px;

    color:
        #8ea3b3;

    font-size:
        22px;
}


.mes-empty-runtime strong {

    color:
        #65737e;

    font-size:
        10px;
}


.mes-empty-runtime span {

    color:
        #98a3ac;

    font-size:
        8px;
}


/* ============================================================
   TOOLING
   ============================================================ */

.mes-tool-runtime-host {

    min-height:
        250px;
}


.mes-command-center-page
.machine-oee-tool-section-v1 {

    margin:
        0 !important;

    padding:
        0 !important;

    background:
        transparent !important;

    border:
        0 !important;

    border-radius:
        0 !important;

    box-shadow:
        none !important;
}


.mes-command-center-page
.machine-oee-tool-section-v1:not(.vue-tool-docked) {

    display:
        none !important;
}


.mes-command-center-page
.vue-tool-docked
.machine-oee-tool-section-head-v1 {

    display:
        none !important;
}


.mes-command-center-page
.machine-oee-tool-child-table-v125 {

    border:
        1px solid #dce3e8 !important;

    border-radius:
        8px !important;

    overflow:
        hidden !important;

    box-shadow:
        none !important;
}


/* ============================================================
   COMPLETION
   ============================================================ */

.mes-completion-grid {

    display:
        grid;

    grid-template-columns:
        1fr 1fr;

    gap:
        10px;

    margin-bottom:
        15px;
}


.mes-completion-actions {

    min-height:
        65px;

    display:
        flex;

    align-items:
        center;

    justify-content:
        flex-end;

    flex-wrap:
        wrap;

    gap:
        8px;

    padding:
        11px;

    background:
        #f8fafb;

    border:
        1px solid #e0e6eb;

    border-radius:
        9px;
}


.mes-action-note {

    margin-right:
        auto;

    color:
        #8e9aa4;

    font-size:
        8px;
}


.mes-command-center-page
.mes-completion-actions
button {

    min-height:
        36px !important;

    padding:
        0 13px !important;

    border-radius:
        6px !important;

    box-shadow:
        none !important;

    font-family:
        inherit !important;

    font-size:
        9px !important;

    font-weight:
        650 !important;
}


/* ============================================================
   CRITICAL:
   NEVER DISPLAY OLD LEGACY OEE LAYOUT
   ============================================================ */

.mes-command-center-page
#machine-oee-direct-entry-v3 {

    display:
        none !important;
}


.mes-command-center-page
.oee-machtabs-card-v60,

.mes-command-center-page
.oee-machine-switcher-v27,

.mes-command-center-page
.oee-machine-fixed-top-v1 {

    display:
        none !important;
}


.mes-runtime-hidden {

    position:
        absolute !important;

    left:
        -100000px !important;

    top:
        -100000px !important;

    width:
        1px !important;

    height:
        1px !important;

    overflow:
        hidden !important;

    opacity:
        0 !important;

    pointer-events:
        none !important;
}


/* ============================================================
   DARK THEME
   ============================================================ */

html.jms-dark-theme
.mes-command-page {

    --mes-bg:
        #111820;

    --mes-panel:
        #1c252e;

    --mes-panel-soft:
        #202b35;

    --mes-line:
        #34414c;

    --mes-text:
        #e8eef3;

    --mes-muted:
        #8e9eaa;
}


html.jms-dark-theme
.mes-job-command,

html.jms-dark-theme
.mes-shift-ribbon,

html.jms-dark-theme
.mes-pulse-card:not(.oee),

html.jms-dark-theme
.mes-workspace {

    background:
        var(--mes-panel);

    border-color:
        var(--mes-line);
}


/* ============================================================
   RESPONSIVE
   ============================================================ */

@media (max-width: 1200px) {

    .mes-command-grid {

        grid-template-columns:
            175px minmax(0,1fr);
    }


    .mes-pulse-grid {

        grid-template-columns:
            1fr 1fr;
    }


    .mes-production-layout {

        grid-template-columns:
            1fr;
    }

}


@media (max-width: 900px) {

    .mes-command-header {

        align-items:
            flex-start;

        flex-direction:
            column;
    }


    .mes-command-meta {

        width:
            100%;
    }


    .mes-meta-cell {

        flex:
            1 1 0;
    }


    .mes-command-grid {

        grid-template-columns:
            1fr;
    }


    .mes-machine-rail {

        position:
            static;

        min-height:
            0;
    }


    .mes-machine-list {

        flex-direction:
            row !important;

        overflow-x:
            auto;
    }


    .mes-machine-link {

        min-width:
            155px;
    }


    .mes-rail-footer {

        display:
            none;
    }


    .mes-shift-ribbon {

        grid-template-columns:
            1fr;
    }


    .mes-shift-operator {

        border-right:
            0;

        border-bottom:
            1px solid var(--mes-line);
    }

}


@media (max-width: 680px) {

    .mes-command-page {

        padding:
            10px;
    }


    .mes-command-header {

        border-radius:
            9px;
    }


    .mes-job-facts,

    .mes-production-fields,

    .mes-completion-grid {

        grid-template-columns:
            1fr;
    }


    .mes-qty-cluster {

        grid-template-columns:
            1fr;
    }


    .mes-pulse-grid {

        grid-template-columns:
            1fr;
    }


    .mes-workspace-nav {

        overflow-x:
            auto;
    }


    .mes-workspace-nav button {

        flex:
            0 0 auto;
    }


    .mes-command-center-page
    #oee-direct-loss-grid-v3 {

        grid-template-columns:
            1fr !important;
    }

}

</style>