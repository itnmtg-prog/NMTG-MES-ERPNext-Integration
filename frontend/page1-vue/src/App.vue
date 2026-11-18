<template>

  <div class="ppcv-page">

    <!-- ======================================================
         HEADER
         ====================================================== -->

    <header class="ppcv-header">

      <div class="ppcv-breadcrumb">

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
          PPC
        </strong>

      </div>

    </header>


    <!-- ======================================================
         DOCUMENT HEADER
         ====================================================== -->

    <section class="ppcv-document-head">

      <div>

        <span class="ppcv-eyebrow">
          PRODUCTION PLANNING
        </span>

        <h1>
          Job Card Entry
        </h1>

        <p>
          Create Job Cards from BOM structures or enter a single item manually.
        </p>

      </div>


      <div class="ppcv-head-actions">

        <button
          type="button"
          class="ppcv-btn"
          @click="resetForm"
        >

          <i
            class="fa fa-refresh"
            aria-hidden="true"
          ></i>

          Reset

        </button>


        <button
          v-if="canCreate"
          type="button"
          class="ppcv-btn"
          @click="openExcelUpload"
        >

          <i
            class="fa fa-upload"
            aria-hidden="true"
          ></i>

          Upload Excel

        </button>


        <button
          v-if="canCreate"
          type="button"
          class="ppcv-btn primary"
          :disabled="saving"
          @click="handleMainSave"
        >

          <i
            class="fa fa-floppy-o"
            aria-hidden="true"
          ></i>

          {{ saveButtonLabel }}

        </button>

      </div>

    </section>


    <div
      v-if="!canCreate"
      class="ppcv-readonly-banner"
    >

      <i
        class="fa fa-eye"
        aria-hidden="true"
      ></i>

      This account has view-only PPC access.

    </div>


    <!-- ======================================================
         ORDER INFORMATION
         ====================================================== -->

    <section class="ppcv-section">

      <div class="ppcv-section-title">

        <div class="ppcv-section-icon">

          <i
            class="fa fa-file-text-o"
            aria-hidden="true"
          ></i>

        </div>


        <div>

          <strong>
            Order Information
          </strong>

          <span>
            Sales order, customer and delivery information
          </span>

        </div>

      </div>


      <div class="ppcv-order-grid">

        <div class="ppcv-field">

          <label for="so_no">
            Sale Order No
          </label>

          <div class="ppcv-prefix-control">

            <span>
              S
            </span>

            <input
              id="so_no"
              v-model="form.so_no"
              type="text"
              inputmode="numeric"
              placeholder="42219"
              :disabled="!canCreate"
              @input="numbersOnly('so_no')"
            >

          </div>

        </div>


        <div class="ppcv-field">

          <label for="so_date">
            SO Date
          </label>

          <input
            id="so_date"
            v-model="form.so_date"
            type="date"
            :disabled="!canCreate"
          >

        </div>


        <div class="ppcv-field">

          <label for="work_order_no">
            Work Order No
          </label>

          <div class="ppcv-prefix-control">

            <span>
              WO
            </span>

            <input
              id="work_order_no"
              v-model="form.work_order_no"
              type="text"
              inputmode="numeric"
              placeholder="1001"
              :disabled="!canCreate"
              @input="numbersOnly('work_order_no')"
            >

          </div>

        </div>


        <div class="ppcv-field">

          <label for="work_order_date">
            Work Order Date
          </label>

          <input
            id="work_order_date"
            v-model="form.work_order_date"
            type="date"
            :disabled="!canCreate"
          >

        </div>


        <div class="ppcv-field customer-ac-wrap">

          <label for="customer_name">

            Customer Name

            <span class="ppcv-required">
              *
            </span>

          </label>

          <input
            id="customer_name"
            v-model="form.customer_name"
            type="text"
            autocomplete="off"
            placeholder="Search customer"
            :disabled="!canCreate"
            @input="onCustomerInput"
            @focus="onCustomerInput"
            @blur="closeCustomerSoon"
          >


          <div
            v-if="customerOpen && customerSuggestions.length"
            id="customer-ac-list"
            class="ppcv-autocomplete"
            role="listbox"
          >

            <button
              v-for="customer in customerSuggestions"
              :key="customer.value"
              type="button"
              @mousedown.prevent="selectCustomer(customer.value)"
            >

              <i
                class="fa fa-building-o"
                aria-hidden="true"
              ></i>

              {{ customer.value }}

            </button>

          </div>

          <div
            v-else
            id="customer-ac-list"
            class="customer-ac-list"
          ></div>

        </div>


        <div class="ppcv-field">

          <label for="job_card_date">
            Job Card Date
          </label>

          <input
            id="job_card_date"
            v-model="form.job_card_date"
            type="date"
            :disabled="!canCreate"
          >

        </div>


        <div class="ppcv-field">

          <label for="delivery_date">

            Final Delivery Date

            <span class="ppcv-required">
              *
            </span>

          </label>

          <input
            id="delivery_date"
            v-model="form.delivery_date"
            type="date"
            :min="tomorrow"
            :disabled="!canCreate"
            @change="validateDeliveryDate"
          >

        </div>


        <div class="ppcv-field">

          <label for="remarks">
            Remarks
          </label>

          <input
            id="remarks"
            v-model="form.remarks"
            type="text"
            placeholder="Optional remarks"
            :disabled="!canCreate"
          >

        </div>

      </div>

    </section>


    <!-- ======================================================
         BOM / MATERIAL SOURCE
         ====================================================== -->

    <section class="ppcv-section">

      <div class="ppcv-section-title">

        <div class="ppcv-section-icon">

          <i
            class="fa fa-sitemap"
            aria-hidden="true"
          ></i>

        </div>


        <div>

          <strong>
            BOM Selection
          </strong>

          <span>
            Finished Goods to Semi-finished Goods
          </span>

        </div>


        <span
          class="ppcv-mode-badge"
          :class="isBomMode ? 'bom' : 'manual'"
        >

          {{ isBomMode ? "BOM MODE" : "MANUAL MODE" }}

        </span>

      </div>


      <div class="ppcv-bom-entry-row">

        <div class="ppcv-field">

          <label for="parent_code">
            Finished Goods Code
          </label>

          <div class="ppcv-search-control">

            <i
              class="fa fa-link"
              aria-hidden="true"
            ></i>

            <input
              id="parent_code"
              v-model="form.parent_code"
              type="text"
              placeholder="Enter parent code"
              :disabled="!canCreate"
              @input="sanitizeParent"
              @blur="lookupParent"
              @keydown.enter.prevent="lookupParent"
            >

            <button
              type="button"
              :disabled="!canCreate || parentLoading"
              @click="lookupParent"
            >

              <i
                v-if="!parentLoading"
                class="fa fa-search"
                aria-hidden="true"
              ></i>

              <i
                v-else
                class="fa fa-spinner fa-spin"
                aria-hidden="true"
              ></i>

              Check BOM

            </button>

          </div>


          <div
            v-if="parentStatus.message"
            class="ppcv-parent-status"
            :class="parentStatus.tone"
          >

            <i
              :class="parentStatusIcon"
              aria-hidden="true"
            ></i>

            {{ parentStatus.message }}

          </div>


          <span
            id="parent-code-status"
            class="ppcv-legacy-hidden"
          ></span>

        </div>


        <div
          v-if="!isBomMode"
          id="manual-child-section"
          class="ppcv-field"
        >

          <label for="child_code_manual">
            Semi-finished Goods Code
          </label>

          <input
            id="child_code_manual"
            v-model="form.child_code_manual"
            type="text"
            placeholder="Enter child code"
            :disabled="!canCreate"
          >

        </div>

      </div>


      <!-- ====================================================
           BOM CHILDREN
           ==================================================== -->

      <div
        v-show="isBomMode"
        id="child-table-section"
        class="ppcv-child-area"
      >

        <div class="ppcv-table-toolbar">

          <div class="ppcv-toolbar-actions">

            <button
              type="button"
              :disabled="!canCreate"
              @click="selectAllChildren"
            >

              <i
                class="fa fa-check-square-o"
                aria-hidden="true"
              ></i>

              Select All

            </button>


            <button
              type="button"
              :disabled="!canCreate"
              @click="deselectAllChildren"
            >

              <i
                class="fa fa-square-o"
                aria-hidden="true"
              ></i>

              Deselect All

            </button>

          </div>


          <div class="ppcv-child-search">

            <i
              class="fa fa-search"
              aria-hidden="true"
            ></i>

            <input
              id="child-search"
              v-model="childSearch"
              type="text"
              placeholder="Search child code or description"
            >

          </div>


          <span
            id="child-count-badge"
            class="ppcv-child-count"
          >

            {{ childRows.length }}
            children /
            {{ selectedChildCount }}
            selected

          </span>

        </div>


        <div class="ppcv-table-wrap">

          <table class="ppcv-table">

            <thead>

              <tr>

                <th class="ppcv-check-col">

                  <input
                    id="select-all-cb"
                    type="checkbox"
                    :checked="allChildrenSelected"
                    :disabled="!canCreate"
                    @change="toggleAllChildren($event.target.checked)"
                  >

                </th>

                <th>
                  Child Code
                </th>

                <th>
                  Item Description
                </th>

                <th class="ppcv-qty-col">
                  Qty
                </th>

                <th class="ppcv-jc-col">
                  Job Card No
                </th>

              </tr>

            </thead>


            <tbody id="child-table-body">

              <tr
                v-for="row in filteredChildRows"
                :key="row._index"
                :class="{
                  selected: row.checked,
                  inactive: !row.checked
                }"
              >

                <td class="ppcv-check-col">

                  <input
                    type="checkbox"
                    v-model="row.checked"
                    :disabled="!canCreate"
                  >

                </td>


                <td>

                  <span class="ppcv-code">
                    {{ row.child_code }}
                  </span>

                </td>


                <td>

                  <span
                    class="ppcv-description"
                    :title="row.item_description"
                  >
                    {{ row.item_description || "-" }}
                  </span>

                </td>


                <td>

                  <input
                    :id="'cqty-' + row._index"
                    v-model.number="row.qty"
                    class="ppcv-table-input qty"
                    type="number"
                    min="1"
                    placeholder="Qty"
                    :disabled="!canCreate || !row.checked"
                  >

                </td>


                <td>

                  <input
                    :id="'cjc-' + row._index"
                    v-model="row.job_card_no"
                    class="ppcv-table-input jc"
                    type="text"
                    placeholder="e.g. 112832"
                    :disabled="!canCreate || !row.checked"
                  >

                </td>

              </tr>


              <tr v-if="!filteredChildRows.length">

                <td
                  colspan="5"
                  class="ppcv-empty-table"
                >

                  No child codes match the current search.

                </td>

              </tr>

            </tbody>

          </table>

        </div>

      </div>

    </section>


    <!-- ======================================================
         MANUAL ITEM ENTRY
         ====================================================== -->

    <section
      v-show="!isBomMode"
      id="single-jc-section"
      class="ppcv-section"
    >

      <div class="ppcv-section-title">

        <div class="ppcv-section-icon">

          <i
            class="fa fa-cube"
            aria-hidden="true"
          ></i>

        </div>


        <div>

          <strong>
            Item Information
          </strong>

          <span>
            Manual single Job Card entry
          </span>

        </div>

      </div>


      <div class="ppcv-item-grid">

        <div class="ppcv-field">

          <label for="job_card_no">

            Job Card No

            <span class="ppcv-required">
              *
            </span>

          </label>

          <input
            id="job_card_no"
            v-model="form.job_card_no"
            type="text"
            placeholder="e.g. 108553"
            :disabled="!canCreate"
          >

        </div>


        <div class="ppcv-field ppcv-item-search-field ac-wrap">

          <label for="item_name">

            Item Name

            <span class="ppcv-required">
              *
            </span>

          </label>


          <input
            id="item_name"
            v-model="form.item_name"
            type="text"
            autocomplete="off"
            placeholder="Search Process Master item"
            :disabled="!canCreate"
            @input="onItemInput"
            @focus="onItemInput"
            @keydown="onItemKeydown"
            @blur="closeItemsSoon"
          >


          <div
            v-if="itemOpen && itemSuggestions.length"
            id="ac-list"
            class="ppcv-autocomplete item"
          >

            <button
              v-for="(item, index) in itemSuggestions"
              :key="item.id"
              type="button"
              :class="{
                active:
                  index ===
                  activeItemIndex
              }"
              @mousedown.prevent="selectItem(item)"
            >

              <div>

                <strong>
                  {{ itemDisplayName(item) }}
                </strong>

                <span>
                  {{ item.material || "-" }}
                  /
                  {{ item.part_name || "-" }}
                </span>

              </div>

            </button>

          </div>


          <div
            v-else
            id="ac-list"
            class="ac-list"
          ></div>

        </div>


        <div class="ppcv-field">

          <label for="item_qty">

            Quantity

            <span class="ppcv-required">
              *
            </span>

          </label>

          <input
            id="item_qty"
            v-model.number="form.item_qty"
            type="number"
            min="1"
            placeholder="Enter qty"
            :disabled="!canCreate"
          >

        </div>


        <div class="ppcv-field">

          <label for="advance_stock">
            Advance Stock
          </label>

          <input
            id="advance_stock"
            v-model="form.advance_stock"
            type="text"
            placeholder="Enter advance stock"
            :disabled="!canCreate"
          >

        </div>

      </div>


      <div class="ppcv-priority-line">

        <button
          id="priority-chip"
          type="button"
          class="ppcv-priority"
          :class="{ active: form.is_priority }"
          :disabled="!canCreate"
          @click="form.is_priority = !form.is_priority"
        >

          <i
            class="fa fa-exclamation-triangle"
            aria-hidden="true"
          ></i>

          {{ form.is_priority ? "URGENT" : "Mark Urgent" }}

        </button>


        <input
          id="is_priority"
          v-model="form.is_priority"
          type="checkbox"
          hidden
        >

      </div>


      <!-- ====================================================
           AUTOFILL
           ==================================================== -->

      <div
        v-show="hasAutofill"
        id="item-autofill"
        class="ppcv-autofill"
      >

        <div class="ppcv-autofill-head">

          <div>

            <i
              class="fa fa-check-circle"
              aria-hidden="true"
            ></i>

            Process Master data loaded

          </div>


          <span>
            {{ processRows.length }}
            process stages
          </span>

        </div>


        <div class="ppcv-autofill-grid">

          <div class="ppcv-field">

            <label for="af_material">
              Material
            </label>

            <input
              id="af_material"
              v-model="form.material"
              class="af-field"
              type="text"
              :disabled="!canCreate"
            >

          </div>


          <div class="ppcv-field">

            <label for="af_size">
              Size
            </label>

            <input
              id="af_size"
              v-model="form.size"
              class="af-field"
              type="text"
              readonly
            >

          </div>


          <div class="ppcv-field">

            <label for="af_part_name">
              Part Name
            </label>

            <input
              id="af_part_name"
              v-model="form.part_name"
              class="af-field"
              type="text"
              readonly
            >

          </div>

        </div>


        <div
          id="process-days-section"
          class="ppcv-process-section"
        >

          <div class="ppcv-process-head">

            <div>

              <strong>
                Process Days
              </strong>

              <span>
                Editable planning lead time
              </span>

            </div>


            <div class="ppcv-total-days">

              <span>
                Total
              </span>

              <strong id="total-days-display">
                {{ totalDays }}
              </strong>

              <small>
                days
              </small>

            </div>

          </div>


          <div
            id="process-days-grid"
            class="ppcv-process-grid"
          >

            <div
              v-for="(process, index) in processRows"
              :key="index + '-' + process.name"
              class="ppcv-process-row"
            >

              <span class="ppcv-process-step">
                P{{ index + 1 }}
              </span>


              <span
                class="ppcv-process-name"
                :title="process.name"
              >
                {{ process.name }}
              </span>


              <div class="ppcv-process-days-control">

                <input
                  :id="'pdays_' + index"
                  v-model.number="process.days"
                  type="number"
                  min="0"
                  :data-process="process.name"
                  :disabled="!canCreate"
                >

                <span>
                  days
                </span>

              </div>

            </div>

          </div>

        </div>

      </div>

    </section>


    <!-- ======================================================
         STICKY ACTION BAR
         ====================================================== -->

    <footer
      v-if="canCreate"
      class="ppcv-action-bar"
    >

      <div>

        <i
          class="fa fa-info-circle"
          aria-hidden="true"
        ></i>

        {{ actionHint }}

      </div>


      <div class="ppcv-action-buttons">

        <button
          type="button"
          class="ppcv-btn"
          @click="resetForm"
        >
          Reset
        </button>


        <button
          type="button"
          class="ppcv-btn"
          @click="openExcelUpload"
        >

          <i
            class="fa fa-upload"
            aria-hidden="true"
          ></i>

          Upload Excel

        </button>


        <button
          id="main-save-btn"
          type="button"
          class="ppcv-btn primary"
          :disabled="saving"
          @click="handleMainSave"
        >

          <i
            :class="
              saving
                ? 'fa fa-spinner fa-spin'
                : 'fa fa-floppy-o'
            "
            aria-hidden="true"
          ></i>

          <span id="main-save-label">
            {{ saveButtonLabel }}
          </span>

        </button>

      </div>

    </footer>


    <!-- ======================================================
         BULK PREVIEW MODAL
         ====================================================== -->

    <div
      v-if="previewOpen"
      id="preview-modal"
      class="ppcv-overlay open"
      @mousedown.self="closePreview"
    >

      <div class="ppcv-modal preview">

        <div class="ppcv-modal-head">

          <div>

            <span>
              BOM CREATION PREVIEW
            </span>

            <h2>
              Confirm Job Cards
            </h2>

          </div>


          <button
            type="button"
            @click="closePreview"
          >

            <i
              class="fa fa-times"
              aria-hidden="true"
            ></i>

          </button>

        </div>


        <div class="ppcv-modal-body">

          <div
            id="preview-summary"
            class="ppcv-preview-summary"
          >

            <strong>
              {{ previewRows.length }}
            </strong>

            Job Card(s) will be created for

            <strong>
              {{ form.customer_name }}
            </strong>

            with delivery date

            <strong>
              {{ formatDate(form.delivery_date) }}
            </strong>

          </div>


          <div class="ppcv-preview-table-wrap">

            <table class="ppcv-table preview">

              <thead>

                <tr>

                  <th>
                    #
                  </th>

                  <th>
                    Job Card No
                  </th>

                  <th>
                    Child Code
                  </th>

                  <th>
                    Item Description
                  </th>

                  <th>
                    Qty
                  </th>

                  <th>
                    Delivery
                  </th>

                </tr>

              </thead>


              <tbody id="preview-table-body">

                <tr
                  v-for="(row, index) in previewRows"
                  :key="row.job_card_no + '-' + index"
                >

                  <td>
                    {{ index + 1 }}
                  </td>

                  <td>
                    <span class="ppcv-code">
                      {{ row.job_card_no }}
                    </span>
                  </td>

                  <td>
                    {{ row.child_code }}
                  </td>

                  <td>
                    {{ row.item_name }}
                  </td>

                  <td>
                    {{ row.qty }}
                  </td>

                  <td>
                    {{ formatDate(form.delivery_date) }}
                  </td>

                </tr>

              </tbody>

            </table>

          </div>

        </div>


        <div class="ppcv-modal-footer">

          <button
            type="button"
            class="ppcv-btn"
            @click="closePreview"
          >
            Back to Edit
          </button>


          <button
            id="preview-confirm-btn"
            type="button"
            class="ppcv-btn primary"
            :disabled="saving"
            @click="confirmBulkCreate"
          >

            <i
              class="fa fa-check"
              aria-hidden="true"
            ></i>

            Confirm and Create

          </button>

        </div>

      </div>

    </div>


    <!-- ======================================================
         EXISTING EXCEL UPLOAD UI
         IDs retained for upload.js
         ====================================================== -->

    <div
      id="upload-modal"
      class="modal-overlay ppcv-upload-overlay"
    >

      <div class="modal ppcv-upload-modal">

        <div class="modal-header ppcv-upload-head">

          <div>

            <span>
              FILE IMPORT
            </span>

            <h2 id="upload-modal-title">
              Upload Job Cards
            </h2>

          </div>


          <button
            type="button"
            class="modal-close"
            @click="closeExcelUpload"
          >

            <i
              class="fa fa-times"
              aria-hidden="true"
            ></i>

          </button>

        </div>


        <div
          id="upload-step-1"
          class="ppcv-upload-body"
        >

          <div class="ppcv-upload-dropzone">

            <div class="ppcv-upload-icon">

              <i
                class="fa fa-cloud-upload"
                aria-hidden="true"
              ></i>

            </div>


            <strong>
              Import Job Card files
            </strong>

            <p>
              Select one or multiple Excel or CSV files.
            </p>


            <input
              id="upload-file-input"
              type="file"
              accept=".xlsx,.xls,.csv"
              multiple
              hidden
              @change="handleUploadFile"
            >


            <button
              type="button"
              class="ppcv-btn primary"
              @click="chooseUploadFiles"
            >
              Select Files
            </button>


            <span
              id="upload-filename"
              class="ppcv-upload-filename"
            ></span>

          </div>


          <div class="ppcv-upload-help">

            <i
              class="fa fa-info-circle"
              aria-hidden="true"
            ></i>

            <div>

              <strong>
                Upload workflow
              </strong>

              <span>
                Job Card files can be selected together. If SO mapping needs updating,
                include the current SO Details file in the same selection.
              </span>

            </div>

          </div>


          <div
            id="so-mapping-status"
            class="ppcv-mapping-status"
          >
            Checking SO mapping status...
          </div>

        </div>


        <div
          id="upload-step-2"
          class="ppcv-upload-body"
          style="display:none"
        >

          <div
            id="upload-summary"
            class="ppcv-upload-summary"
          ></div>


          <div class="ppcv-upload-table">

            <table>

              <thead id="upload-preview-head"></thead>

              <tbody id="upload-preview-body"></tbody>

            </table>

          </div>


          <div class="ppcv-upload-actions">

            <button
              type="button"
              class="btn-cancel ppcv-btn"
              @click="resetExcelUpload"
            >
              Upload Different File
            </button>


            <button
              id="confirm-upload-btn"
              type="button"
              class="btn-primary ppcv-btn primary"
              @click="confirmExcelUpload"
            >
              Confirm Import
            </button>

          </div>

        </div>

      </div>

    </div>


    <!-- ======================================================
         UPLOAD LOADING
         ====================================================== -->

    <div
      id="upload-loading-overlay"
      class="upload-loading-overlay ppcv-loading-overlay"
      role="status"
      aria-live="polite"
      aria-modal="true"
    >

      <div class="upload-loading-card ppcv-loading-card">

        <div class="upload-spinner"></div>

        <h3 id="upload-loading-title">
          Uploading Job Cards...
        </h3>

        <p id="upload-loading-message">
          Please wait while system reads and validates your files.
        </p>

        <div
          id="upload-loading-percent"
          class="upload-loading-percent"
        >
          0%
        </div>

        <div class="upload-loading-bar">

          <div class="upload-loading-bar-fill"></div>

        </div>

        <small>
          Do not refresh or close this page.
        </small>

      </div>

    </div>


    <!-- ======================================================
         LOCAL NOTICE FALLBACK
         ====================================================== -->

    <transition name="ppcv-toast">

      <div
        v-if="notice.visible"
        class="ppcv-notice"
        :class="notice.type"
      >

        <i
          :class="
            notice.type === 'error'
              ? 'fa fa-exclamation-circle'
              : 'fa fa-check-circle'
          "
          aria-hidden="true"
        ></i>

        {{ notice.message }}

      </div>

    </transition>

  </div>

</template>


<script setup>

import {
  computed,
  onMounted,
  reactive,
  ref
} from "vue";

import {
  createBulkJobCards,
  createJobCard,
  fetchBomChildren,
  fetchProcessDefaults,
  searchCustomers,
  searchItems
} from "./services/ppcApi.js";


const boot =
  window.NMTG_PAGE1_VUE_BOOTSTRAP
  || {};


const canCreate =
  computed(
    function () {

      return (
        boot.can_create
        !==
        false
      );

    }
  );


const PROCESS_STAGE_COUNT =
  25;


const form =
  reactive({
    so_no:
      "",

    work_order_no:
      "",

    customer_name:
      "",

    delivery_date:
      "",

    so_date:
      "",

    job_card_date:
      "",

    work_order_date:
      "",

    remarks:
      "",

    parent_code:
      "",

    child_code_manual:
      "",

    job_card_no:
      "",

    item_name:
      "",

    item_qty:
      "",

    advance_stock:
      "",

    is_priority:
      false,

    material:
      "",

    size:
      "",

    part_name:
      ""
  });


const parentStatus =
  reactive({
    message:
      "",

    tone:
      ""
  });


const childRows =
  ref([]);


const childSearch =
  ref("");


const isBomMode =
  ref(false);


const parentLoading =
  ref(false);


const customerSuggestions =
  ref([]);


const customerOpen =
  ref(false);


const itemSuggestions =
  ref([]);


const itemOpen =
  ref(false);


const activeItemIndex =
  ref(-1);


const selectedItemId =
  ref(null);


const processRows =
  ref([]);


const defaultDays =
  reactive({});


const previewRows =
  ref([]);


const previewOpen =
  ref(false);


const saving =
  ref(false);


const notice =
  reactive({
    visible:
      false,

    message:
      "",

    type:
      "success"
  });


let customerTimer =
  null;


let customerRequestId =
  0;


let itemTimer =
  null;


let noticeTimer =
  null;


const today =
  getTodayDate();


const tomorrow =
  getTomorrowDate();


const selectedChildCount =
  computed(
    function () {

      return childRows.value.filter(
        function (row) {

          return row.checked;
        }
      ).length;

    }
  );


const allChildrenSelected =
  computed(
    function () {

      return (
        childRows.value.length > 0
        &&
        childRows.value.every(
          function (row) {

            return row.checked;
          }
        )
      );

    }
  );


const filteredChildRows =
  computed(
    function () {

      const query =
        childSearch.value
          .trim()
          .toLowerCase();


      if (!query) {

        return childRows.value;
      }


      return childRows.value.filter(
        function (row) {

          return (
            String(
              row.child_code || ""
            )
              .toLowerCase()
              .includes(query)

            ||

            String(
              row.item_description || ""
            )
              .toLowerCase()
              .includes(query)
          );

        }
      );

    }
  );


const totalDays =
  computed(
    function () {

      return processRows.value.reduce(
        function (
          total,
          process
        ) {

          const days =
            Number(
              process.days || 0
            );


          return (
            total
            +
            (
              Number.isFinite(days)
                ? Math.max(
                    0,
                    days
                  )
                : 0
            )
          );

        },
        0
      );

    }
  );


const hasAutofill =
  computed(
    function () {

      return (
        selectedItemId.value !== null
        ||
        Boolean(
          form.material
          ||
          form.size
          ||
          form.part_name
        )
        ||
        processRows.value.length > 0
      );

    }
  );


const saveButtonLabel =
  computed(
    function () {

      if (saving.value) {

        return "Saving...";
      }


      if (isBomMode.value) {

        if (
          selectedChildCount.value > 0
        ) {

          return (
            "Preview and Create ("
            +
            selectedChildCount.value
            +
            ")"
          );
        }


        return "Preview and Create";
      }


      return "Save Job Card";

    }
  );


const actionHint =
  computed(
    function () {

      if (isBomMode.value) {

        return (
          selectedChildCount.value
          +
          " BOM child item(s) selected."
        );
      }


      if (selectedItemId.value) {

        return (
          processRows.value.length
          +
          " process stage(s) loaded from Process Master."
        );
      }


      return "Complete the required fields before saving.";

    }
  );


const parentStatusIcon =
  computed(
    function () {

      if (
        parentStatus.tone
        ===
        "success"
      ) {

        return "fa fa-check-circle";
      }


      if (
        parentStatus.tone
        ===
        "error"
      ) {

        return "fa fa-exclamation-circle";
      }


      if (
        parentStatus.tone
        ===
        "warning"
      ) {

        return "fa fa-exclamation-triangle";
      }


      return "fa fa-info-circle";

    }
  );


function getTodayDate() {

  const date =
    new Date();


  return (
    date.getFullYear()
    +
    "-"
    +
    String(
      date.getMonth() + 1
    ).padStart(
      2,
      "0"
    )
    +
    "-"
    +
    String(
      date.getDate()
    ).padStart(
      2,
      "0"
    )
  );
}


function getTomorrowDate() {

  const date =
    new Date();


  date.setDate(
    date.getDate() + 1
  );


  return (
    date.getFullYear()
    +
    "-"
    +
    String(
      date.getMonth() + 1
    ).padStart(
      2,
      "0"
    )
    +
    "-"
    +
    String(
      date.getDate()
    ).padStart(
      2,
      "0"
    )
  );
}


function formatDate(
  value
) {

  if (!value) {

    return "-";
  }


  const parts =
    String(value).split("-");


  if (
    parts.length !== 3
  ) {

    return value;
  }


  return (
    parts[2]
    +
    "-"
    +
    parts[1]
    +
    "-"
    +
    parts[0]
  );
}


function toast(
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
    noticeTimer
  );


  notice.message =
    message;


  notice.type =
    type;


  notice.visible =
    true;


  noticeTimer =
    window.setTimeout(
      function () {

        notice.visible =
          false;

      },
      3500
    );
}


function numbersOnly(
  field
) {

  form[field] =
    String(
      form[field] || ""
    ).replace(
      /[^0-9]/g,
      ""
    );
}


function sanitizeParent() {

  form.parent_code =
    String(
      form.parent_code || ""
    ).replace(
      /[^a-zA-Z0-9]/g,
      ""
    );
}


function validateDeliveryDate() {

  if (
    form.delivery_date
    &&
    form.delivery_date < tomorrow
  ) {

    form.delivery_date =
      "";


    toast(
      "Final Delivery Date must be after today.",
      "error"
    );
  }
}


function getSoNo() {

  const value =
    String(
      form.so_no || ""
    ).trim();


  return (
    value
      ? "S" + value
      : ""
  );
}


function getWorkOrderNo() {

  const value =
    String(
      form.work_order_no || ""
    ).trim();


  return (
    value
      ? "WO" + value
      : ""
  );
}


function itemDisplayName(
  item
) {

  const model =
    String(
      item?.model_name || ""
    ).trim();


  const size =
    String(
      item?.size || ""
    ).trim();


  const part =
    String(
      item?.part_name || ""
    ).trim();


  const normalize =
    function (value) {

      return String(
        value || ""
      )
        .toLowerCase()
        .replace(
          /\s+/g,
          ""
        );
    };


  const parts =
    [model];


  if (
    size
    &&
    !normalize(model).includes(
      normalize(size)
    )
  ) {

    parts.push(
      size
    );
  }


  if (part) {

    parts.push(
      part
    );
  }


  return parts
    .filter(Boolean)
    .join(
      " - "
    );
}


async function loadDefaults() {

  try {

    const data =
      await fetchProcessDefaults();


    if (
      !data?.success
      ||
      !Array.isArray(
        data.defaults
      )
    ) {

      return;
    }


    data.defaults.forEach(
      function (row) {

        const key =
          String(
            row.process_name || ""
          )
            .trim()
            .toLowerCase();


        if (key) {

          defaultDays[key] =
            Number(
              row.default_days || 0
            );
        }

      }
    );

  } catch (_) {

  }
}


function clearAutofill() {

  selectedItemId.value =
    null;


  form.material =
    "";


  form.size =
    "";


  form.part_name =
    "";


  processRows.value =
    [];
}


function fillItemDetails(
  item
) {

  selectedItemId.value =
    item.id;


  form.item_name =
    itemDisplayName(
      item
    );


  form.material =
    item.material || "";


  form.size =
    item.size || "";


  form.part_name =
    item.part_name || "";


  const processes =
    [];


  for (
    let index = 1;
    index <= PROCESS_STAGE_COUNT;
    index += 1
  ) {

    const processName =
      String(
        item[
          "p" + index
        ]
        || ""
      ).trim();


    if (!processName) {

      continue;
    }


    const key =
      processName
        .toLowerCase();


    processes.push({
      name:
        processName,

      days:
        Object.prototype
          .hasOwnProperty.call(
            defaultDays,
            key
          )
          ? Number(
              defaultDays[key] || 0
            )
          : 0
    });
  }


  processRows.value =
    processes;
}


function onCustomerInput() {

  customerRequestId +=
    1;


  const requestId =
    customerRequestId;


  window.clearTimeout(
    customerTimer
  );


  const query =
    String(
      form.customer_name || ""
    ).trim();


  if (
    query.length < 2
  ) {

    customerSuggestions.value =
      [];


    customerOpen.value =
      false;


    return;
  }


  customerTimer =
    window.setTimeout(
      async function () {

        try {

          const results =
            await searchCustomers(
              query
            );


          if (
            requestId
            !==
            customerRequestId
          ) {

            return;
          }


          customerSuggestions.value =
            Array.isArray(results)
              ? results.filter(
                  function (row) {

                    return Boolean(
                      row?.value
                    );
                  }
                )
              : [];


          customerOpen.value =
            customerSuggestions
              .value
              .length > 0;

        } catch (_) {

          customerOpen.value =
            false;
        }

      },
      250
    );
}


function closeCustomerSoon() {

  window.setTimeout(
    function () {

      customerOpen.value =
        false;

    },
    150
  );
}


function selectCustomer(
  value
) {

  form.customer_name =
    value;


  customerOpen.value =
    false;
}


function onItemInput() {

  selectedItemId.value =
    null;


  clearAutofill();


  window.clearTimeout(
    itemTimer
  );


  const query =
    String(
      form.item_name || ""
    ).trim();


  if (!query) {

    itemSuggestions.value =
      [];


    itemOpen.value =
      false;


    return;
  }


  itemTimer =
    window.setTimeout(
      async function () {

        try {

          const data =
            await searchItems(
              query
            );


          itemSuggestions.value =
            (
              data?.success
              &&
              Array.isArray(
                data.items
              )
            )
              ? data.items
              : [];


          activeItemIndex.value =
            -1;


          itemOpen.value =
            itemSuggestions
              .value
              .length > 0;

        } catch (_) {

          itemOpen.value =
            false;
        }

      },
      180
    );
}


function closeItemsSoon() {

  window.setTimeout(
    function () {

      itemOpen.value =
        false;

    },
    150
  );
}


function onItemKeydown(
  event
) {

  if (
    !itemOpen.value
    ||
    !itemSuggestions.value.length
  ) {

    return;
  }


  if (
    event.key ===
    "ArrowDown"
  ) {

    event.preventDefault();


    activeItemIndex.value =
      (
        activeItemIndex.value + 1
      )
      %
      itemSuggestions.value.length;

    return;
  }


  if (
    event.key ===
    "ArrowUp"
  ) {

    event.preventDefault();


    activeItemIndex.value =
      (
        activeItemIndex.value
        - 1
        + itemSuggestions.value.length
      )
      %
      itemSuggestions.value.length;

    return;
  }


  if (
    event.key ===
    "Enter"
    &&
    activeItemIndex.value >= 0
  ) {

    event.preventDefault();


    selectItem(
      itemSuggestions.value[
        activeItemIndex.value
      ]
    );

    return;
  }


  if (
    event.key ===
    "Escape"
  ) {

    itemOpen.value =
      false;
  }
}


function selectItem(
  item
) {

  fillItemDetails(
    item
  );


  itemOpen.value =
    false;
}


function resetManualMode() {

  isBomMode.value =
    false;


  childRows.value =
    [];


  childSearch.value =
    "";
}


async function lookupParent() {

  const parentCode =
    String(
      form.parent_code || ""
    ).trim();


  if (!parentCode) {

    resetManualMode();


    parentStatus.message =
      "";


    parentStatus.tone =
      "";


    return;
  }


  parentLoading.value =
    true;


  parentStatus.message =
    "Checking BOM structure...";


  parentStatus.tone =
    "info";


  try {

    const data =
      await fetchBomChildren(
        parentCode
      );


    if (
      !data?.children
      ||
      !Array.isArray(
        data.children
      )
      ||
      !data.children.length
    ) {

      resetManualMode();


      parentStatus.message =
        "No BOM children found. Continue with manual child and item entry.";


      parentStatus.tone =
        "warning";


      return;
    }


    childRows.value =
      data.children.map(
        function (
          child,
          index
        ) {

          if (
            typeof child ===
            "object"
            &&
            child !== null
          ) {

            return {
              _index:
                index,

              child_code:
                child.item_code
                ||
                child.child_code
                ||
                "",

              item_description:
                child.item_description
                || "",

              material:
                child.material
                || "",

              size:
                child.size
                || "",

              checked:
                false,

              qty:
                "",

              job_card_no:
                ""
            };
          }


          return {
            _index:
              index,

            child_code:
              String(
                child || ""
              ),

            item_description:
              "",

            material:
              "",

            size:
              "",

            checked:
              false,

            qty:
              "",

            job_card_no:
              ""
          };
        }
      );


    isBomMode.value =
      true;


    parentStatus.message =
      (
        childRows.value.length
        +
        " child code(s) found."
      );


    parentStatus.tone =
      "success";

  } catch (error) {

    resetManualMode();


    parentStatus.message =
      error?.message
      ||
      "BOM lookup failed.";


    parentStatus.tone =
      "error";

  } finally {

    parentLoading.value =
      false;
  }
}


function selectAllChildren() {

  childRows.value.forEach(
    function (row) {

      row.checked =
        true;
    }
  );
}


function deselectAllChildren() {

  childRows.value.forEach(
    function (row) {

      row.checked =
        false;
    }
  );
}


function toggleAllChildren(
  checked
) {

  childRows.value.forEach(
    function (row) {

      row.checked =
        Boolean(
          checked
        );
    }
  );
}


function collectBulkRows() {

  const rows =
    [];


  for (
    const row
    of childRows.value
  ) {

    if (!row.checked) {

      continue;
    }


    const jc =
      String(
        row.job_card_no || ""
      ).trim();


    const qty =
      Number(
        row.qty || 0
      );


    if (!jc) {

      throw new Error(
        row.child_code
        +
        ": Job Card No is required."
      );
    }


    if (
      !Number.isFinite(qty)
      ||
      qty < 1
    ) {

      throw new Error(
        row.child_code
        +
        ": Quantity must be greater than 0."
      );
    }


    if (
      !/^[\d\/]+$/.test(
        jc
      )
    ) {

      throw new Error(
        row.child_code
        +
        ": Job Card No must contain only numbers and /."
      );
    }


    rows.push({
      job_card_no:
        jc,

      child_code:
        row.child_code,

      item_name:
        row.item_description
        ||
        row.child_code,

      material:
        row.material || "",

      size:
        row.size || "",

      qty:
        qty
    });
  }


  return rows;
}


function validateCommon() {

  if (
    !String(
      form.customer_name || ""
    ).trim()
  ) {

    throw new Error(
      "Customer Name is required."
    );
  }


  if (
    !form.delivery_date
  ) {

    throw new Error(
      "Final Delivery Date is required."
    );
  }


  if (
    form.delivery_date < tomorrow
  ) {

    throw new Error(
      "Final Delivery Date must be after today."
    );
  }
}


function showBulkPreview() {

  validateCommon();


  const rows =
    collectBulkRows();


  if (!rows.length) {

    throw new Error(
      "Select at least one child code."
    );
  }


  previewRows.value =
    rows;


  previewOpen.value =
    true;
}


function closePreview() {

  previewOpen.value =
    false;


  previewRows.value =
    [];
}


async function confirmBulkCreate() {

  if (
    !previewRows.value.length
  ) {

    return;
  }


  saving.value =
    true;


  try {

    const data =
      await createBulkJobCards({
        so_no:
          getSoNo(),

        work_order_no:
          getWorkOrderNo(),

        parent_code:
          String(
            form.parent_code || ""
          ).trim(),

        so_date:
          form.so_date || null,

        job_card_date:
          form.job_card_date || null,

        work_order_date:
          form.work_order_date || null,

        delivery_date:
          form.delivery_date,

        customer_name:
          String(
            form.customer_name || ""
          ).trim(),

        remarks:
          String(
            form.remarks || ""
          ).trim(),

        rows:
          previewRows.value
      });


    closePreview();


    toast(
      data?.message
      ||
      "Job Cards created.",
      "success"
    );


    if (
      Array.isArray(
        data?.errors
      )
    ) {

      data.errors.forEach(
        function (
          error,
          index
        ) {

          window.setTimeout(
            function () {

              toast(
                error,
                "error"
              );

            },
            500
            *
            (
              index + 1
            )
          );

        }
      );
    }


    resetForm();

  } catch (error) {

    toast(
      error?.message
      ||
      "Bulk create failed.",
      "error"
    );

  } finally {

    saving.value =
      false;
  }
}


async function submitSingle() {

  validateCommon();


  const jobCardNo =
    String(
      form.job_card_no || ""
    ).trim();


  const itemName =
    String(
      form.item_name || ""
    ).trim();


  const qty =
    Number(
      form.item_qty || 0
    );


  if (!jobCardNo) {

    throw new Error(
      "Job Card No is required."
    );
  }


  if (
    !/^[\d\/]+$/.test(
      jobCardNo
    )
  ) {

    throw new Error(
      "Job Card No must contain only numbers and /."
    );
  }


  if (!itemName) {

    throw new Error(
      "Item Name is required."
    );
  }


  if (
    !Number.isFinite(qty)
    ||
    qty < 1
  ) {

    throw new Error(
      "Quantity is required."
    );
  }


  const processDays =
    {};


  processRows.value.forEach(
    function (process) {

      processDays[
        process.name
      ] = {
        days:
          Number(
            process.days || 0
          ),

        lead_date:
          null
      };
    }
  );


  const processNames =
    processRows.value.map(
      function (process) {

        return process.name;
      }
    );


  const firstProcess =
    processNames.length
      ? processNames[0]
      : "";


  const data =
    await createJobCard({
      job_card_no:
        jobCardNo,

      so_no:
        getSoNo(),

      work_order_no:
        getWorkOrderNo(),

      parent_code:
        String(
          form.parent_code || ""
        ).trim(),

      so_date:
        form.so_date || null,

      job_card_date:
        form.job_card_date || null,

      work_order_date:
        form.work_order_date || null,

      child_code:
        String(
          form.child_code_manual || ""
        ).trim(),

      delivery_date:
        form.delivery_date,

      final_status:
        "Pending",

      total_days:
        totalDays.value,

      process_days:
        processDays,

      bom_processes:
        [],

      items: [
        {
          item_name:
            itemName,

          material:
            String(
              form.material || ""
            ).trim(),

          qty:
            qty,

          advance_stock:
            String(
              form.advance_stock || ""
            ).trim(),

          first_process:
            firstProcess,

          process_master_id:
            selectedItemId.value,

          is_priority:
            form.is_priority
              ? 1
              : 0
        }
      ],

      customer_name:
        String(
          form.customer_name || ""
        ).trim(),

      remarks:
        String(
          form.remarks || ""
        ).trim()
    });


  toast(
    data?.message
    ||
    "Job Card created.",
    "success"
  );


  resetForm();
}


async function handleMainSave() {

  if (!canCreate.value) {

    return;
  }


  try {

    if (isBomMode.value) {

      showBulkPreview();

      return;
    }


    saving.value =
      true;


    await submitSingle();

  } catch (error) {

    toast(
      error?.message
      ||
      "Unable to save Job Card.",
      "error"
    );

  } finally {

    saving.value =
      false;
  }
}


function resetForm() {

  Object.assign(
    form,
    {
      so_no:
        "",

      work_order_no:
        "",

      customer_name:
        "",

      delivery_date:
        "",

      so_date:
        today,

      job_card_date:
        today,

      work_order_date:
        today,

      remarks:
        "",

      parent_code:
        "",

      child_code_manual:
        "",

      job_card_no:
        "",

      item_name:
        "",

      item_qty:
        "",

      advance_stock:
        "",

      is_priority:
        false,

      material:
        "",

      size:
        "",

      part_name:
        ""
    }
  );


  parentStatus.message =
    "";


  parentStatus.tone =
    "";


  childRows.value =
    [];


  childSearch.value =
    "";


  isBomMode.value =
    false;


  customerSuggestions.value =
    [];


  customerOpen.value =
    false;


  itemSuggestions.value =
    [];


  itemOpen.value =
    false;


  activeItemIndex.value =
    -1;


  selectedItemId.value =
    null;


  processRows.value =
    [];


  previewRows.value =
    [];


  previewOpen.value =
    false;
}


function openExcelUpload() {

  if (
    typeof window.openUploadModal
    ===
    "function"
  ) {

    window.openUploadModal(
      "jc"
    );

    return;
  }


  toast(
    "Excel upload module is not available.",
    "error"
  );
}


function closeExcelUpload() {

  if (
    typeof window.closeUploadModal
    ===
    "function"
  ) {

    window.closeUploadModal();
  }
}


function chooseUploadFiles() {

  document
    .getElementById(
      "upload-file-input"
    )
    ?.click();
}


function handleUploadFile(
  event
) {

  if (
    typeof window.handleFileSelect
    ===
    "function"
  ) {

    window.handleFileSelect(
      event
    );
  }
}


function resetExcelUpload() {

  if (
    typeof window.resetUpload
    ===
    "function"
  ) {

    window.resetUpload();
  }
}


function confirmExcelUpload() {

  if (
    typeof window.confirmUpload
    ===
    "function"
  ) {

    window.confirmUpload();
  }
}


onMounted(
  function () {

    resetForm();


    loadDefaults();
  }
);

</script>


<style>

/* ============================================================
   PAGE 1 VUE
   PPC / JOB CARD ENTRY
   ============================================================ */

.ppcv-page {

    --ppcv-bg:
        #f6f7f9;

    --ppcv-surface:
        #ffffff;

    --ppcv-surface-soft:
        #f8f9fa;

    --ppcv-text:
        #222b33;

    --ppcv-muted:
        #75808a;

    --ppcv-border:
        #dfe3e7;

    --ppcv-border-soft:
        #e9ecef;

    --ppcv-blue:
        #0b5fa5;

    --ppcv-blue-soft:
        #eef6ff;

    --ppcv-green:
        #16794b;

    --ppcv-green-soft:
        #edf8f2;

    --ppcv-red:
        #c93636;

    box-sizing:
        border-box;

    min-height:
        100vh;

    padding:
        0 28px 90px;

    background:
        var(--ppcv-bg);

    color:
        var(--ppcv-text);

    font-family:
        "IBM Plex Sans",
        Arial,
        sans-serif;
}


/* ============================================================
   HEADER
   ============================================================ */

.ppcv-header {

    height:
        64px;

    display:
        flex;

    align-items:
        center;

    margin:
        0 -28px 18px;

    padding:
        0 32px;

    background:
        #ffffff;

    border-bottom:
        1px solid var(--ppcv-border);
}


.ppcv-breadcrumb {

    display:
        flex;

    align-items:
        center;

    gap:
        11px;

    color:
        #8a939b;

    font-size:
        13px;
}


.ppcv-breadcrumb a {

    color:
        #7c8790;

    text-decoration:
        none;
}


.ppcv-breadcrumb a:hover {

    color:
        var(--ppcv-blue);
}


.ppcv-breadcrumb strong {

    color:
        #273039;

    font-weight:
        650;
}


/* ============================================================
   DOCUMENT HEAD
   ============================================================ */

.ppcv-document-head {

    display:
        flex;

    align-items:
        flex-end;

    justify-content:
        space-between;

    gap:
        24px;

    margin:
        0 0 14px;

    padding:
        4px 2px 0;
}


.ppcv-eyebrow {

    display:
        block;

    margin-bottom:
        5px;

    color:
        #89939c;

    font-size:
        9px;

    font-weight:
        700;

    letter-spacing:
        .8px;
}


.ppcv-document-head h1 {

    margin:
        0;

    color:
        #202830;

    font-size:
        23px;

    line-height:
        1.2;

    font-weight:
        650;
}


.ppcv-document-head p {

    margin:
        5px 0 0;

    color:
        var(--ppcv-muted);

    font-size:
        11px;
}


.ppcv-head-actions,
.ppcv-action-buttons {

    display:
        flex;

    align-items:
        center;

    gap:
        7px;
}


/* ============================================================
   BUTTONS
   ============================================================ */

.ppcv-btn {

    box-sizing:
        border-box;

    min-height:
        35px;

    display:
        inline-flex;

    align-items:
        center;

    justify-content:
        center;

    gap:
        7px;

    padding:
        0 12px;

    color:
        #4b5660;

    background:
        #ffffff;

    border:
        1px solid #d6dce1;

    border-radius:
        6px;

    box-shadow:
        none;

    font-family:
        inherit;

    font-size:
        11px;

    font-weight:
        550;

    cursor:
        pointer;
}


.ppcv-btn:hover:not(:disabled) {

    background:
        #f5f6f7;

    border-color:
        #c5ccd2;
}


.ppcv-btn.primary {

    color:
        #ffffff;

    background:
        #1f2933;

    border-color:
        #1f2933;
}


.ppcv-btn.primary:hover:not(:disabled) {

    background:
        #111820;

    border-color:
        #111820;
}


.ppcv-btn:disabled {

    opacity:
        .55;

    cursor:
        default;
}


/* ============================================================
   READ ONLY
   ============================================================ */

.ppcv-readonly-banner {

    display:
        flex;

    align-items:
        center;

    gap:
        8px;

    margin-bottom:
        12px;

    padding:
        10px 13px;

    color:
        #725b13;

    background:
        #fff9e9;

    border:
        1px solid #eadcaa;

    border-radius:
        6px;

    font-size:
        11px;
}


/* ============================================================
   SECTIONS
   ============================================================ */

.ppcv-section {

    margin-bottom:
        12px;

    padding:
        0;

    background:
        var(--ppcv-surface);

    border:
        1px solid var(--ppcv-border);

    border-radius:
        7px;

    box-shadow:
        none;
}


.ppcv-section-title {

    min-height:
        58px;

    display:
        flex;

    align-items:
        center;

    gap:
        10px;

    padding:
        0 15px;

    border-bottom:
        1px solid var(--ppcv-border-soft);
}


.ppcv-section-icon {

    width:
        30px;

    height:
        30px;

    display:
        flex;

    align-items:
        center;

    justify-content:
        center;

    color:
        #4c667a;

    background:
        #f1f4f6;

    border-radius:
        6px;

    font-size:
        12px;
}


.ppcv-section-title > div:nth-child(2) {

    min-width:
        0;

    flex:
        1 1 auto;
}


.ppcv-section-title strong {

    display:
        block;

    color:
        #2b343c;

    font-size:
        12px;

    font-weight:
        650;
}


.ppcv-section-title span:not(.ppcv-mode-badge) {

    display:
        block;

    margin-top:
        2px;

    color:
        #8a949c;

    font-size:
        9px;
}


/* ============================================================
   FORM
   ============================================================ */

.ppcv-order-grid {

    display:
        grid;

    grid-template-columns:
        repeat(4, minmax(0, 1fr));

    gap:
        12px 14px;

    padding:
        16px;
}


.ppcv-item-grid {

    display:
        grid;

    grid-template-columns:
        .85fr 1.65fr .7fr .8fr;

    gap:
        12px;

    padding:
        16px;
}


.ppcv-bom-entry-row {

    display:
        grid;

    grid-template-columns:
        minmax(300px, 1fr)
        minmax(300px, 1fr);

    gap:
        14px;

    padding:
        16px;
}


.ppcv-field {

    position:
        relative;

    min-width:
        0;
}


.ppcv-field label {

    display:
        block;

    margin-bottom:
        5px;

    color:
        #5e6871;

    font-size:
        10px;

    font-weight:
        600;
}


.ppcv-required {

    color:
        var(--ppcv-red) !important;

    display:
        inline !important;
}


.ppcv-field input,
.ppcv-field select {

    box-sizing:
        border-box;

    width:
        100%;

    height:
        36px;

    padding:
        0 10px;

    color:
        #27313a;

    background:
        #ffffff;

    border:
        1px solid #d8dde2;

    border-radius:
        5px;

    outline:
        none;

    font-family:
        inherit;

    font-size:
        11px;
}


.ppcv-field input:hover:not(:disabled) {

    border-color:
        #c4ccd2;
}


.ppcv-field input:focus {

    border-color:
        #96b5cf;

    box-shadow:
        0 0 0 2px rgba(11,95,165,.06);
}


.ppcv-field input:disabled {

    color:
        #8c959d;

    background:
        #f5f6f7;

    cursor:
        not-allowed;
}


/* ============================================================
   PREFIX CONTROLS
   ============================================================ */

.ppcv-prefix-control {

    height:
        36px;

    display:
        grid;

    grid-template-columns:
        auto minmax(0, 1fr);

    overflow:
        hidden;

    border:
        1px solid #d8dde2;

    border-radius:
        5px;

    background:
        #ffffff;
}


.ppcv-prefix-control:focus-within {

    border-color:
        #96b5cf;

    box-shadow:
        0 0 0 2px rgba(11,95,165,.06);
}


.ppcv-prefix-control > span {

    min-width:
        34px;

    display:
        flex;

    align-items:
        center;

    justify-content:
        center;

    color:
        #6e7982;

    background:
        #f3f5f6;

    border-right:
        1px solid #dfe3e7;

    font-size:
        10px;

    font-weight:
        650;
}


.ppcv-prefix-control input {

    height:
        34px;

    border:
        0;

    border-radius:
        0;

    box-shadow:
        none !important;
}


/* ============================================================
   AUTOCOMPLETE
   ============================================================ */

.ppcv-autocomplete {

    position:
        absolute;

    z-index:
        500;

    top:
        calc(100% + 4px);

    left:
        0;

    right:
        0;

    max-height:
        260px;

    overflow-y:
        auto;

    background:
        #ffffff;

    border:
        1px solid #d7dde2;

    border-radius:
        6px;

    box-shadow:
        0 10px 24px rgba(27, 39, 51, .12);
}


.ppcv-autocomplete button {

    width:
        100%;

    display:
        flex;

    align-items:
        center;

    gap:
        8px;

    padding:
        9px 10px;

    color:
        #36414a;

    background:
        transparent;

    border:
        0;

    border-bottom:
        1px solid #eef0f2;

    text-align:
        left;

    font-family:
        inherit;

    font-size:
        10px;

    cursor:
        pointer;
}


.ppcv-autocomplete button:last-child {

    border-bottom:
        0;
}


.ppcv-autocomplete button:hover,
.ppcv-autocomplete button.active {

    background:
        #f2f7fb;
}


.ppcv-autocomplete.item button > div {

    min-width:
        0;
}


.ppcv-autocomplete.item strong {

    display:
        block;

    overflow:
        hidden;

    color:
        #28333c;

    font-size:
        10px;

    font-weight:
        600;

    white-space:
        nowrap;

    text-overflow:
        ellipsis;
}


.ppcv-autocomplete.item span {

    display:
        block;

    margin-top:
        3px;

    color:
        #8a949c;

    font-size:
        8px;
}


/* ============================================================
   BOM MODE
   ============================================================ */

.ppcv-mode-badge {

    flex:
        0 0 auto;

    min-height:
        24px;

    display:
        inline-flex;

    align-items:
        center;

    justify-content:
        center;

    padding:
        0 8px;

    border-radius:
        999px;

    font-size:
        8px;

    font-weight:
        700;

    letter-spacing:
        .4px;
}


.ppcv-mode-badge.manual {

    color:
        #68737c;

    background:
        #f1f3f5;

    border:
        1px solid #dde2e6;
}


.ppcv-mode-badge.bom {

    color:
        #17693f;

    background:
        #eef9f3;

    border:
        1px solid #cde9d9;
}


.ppcv-search-control {

    height:
        36px;

    display:
        grid;

    grid-template-columns:
        34px minmax(0, 1fr) auto;

    overflow:
        hidden;

    border:
        1px solid #d8dde2;

    border-radius:
        5px;

    background:
        #ffffff;
}


.ppcv-search-control > i {

    display:
        flex;

    align-items:
        center;

    justify-content:
        center;

    color:
        #85919a;

    background:
        #f5f6f7;

    border-right:
        1px solid #e0e4e7;
}


.ppcv-search-control input {

    height:
        34px;

    border:
        0;

    border-radius:
        0;

    box-shadow:
        none !important;
}


.ppcv-search-control button {

    min-width:
        94px;

    display:
        inline-flex;

    align-items:
        center;

    justify-content:
        center;

    gap:
        6px;

    padding:
        0 11px;

    color:
        #47535c;

    background:
        #f7f8f9;

    border:
        0;

    border-left:
        1px solid #dfe3e7;

    font-family:
        inherit;

    font-size:
        9px;

    font-weight:
        600;

    cursor:
        pointer;
}


.ppcv-parent-status {

    min-height:
        25px;

    display:
        flex;

    align-items:
        center;

    gap:
        6px;

    margin-top:
        7px;

    font-size:
        9px;
}


.ppcv-parent-status.success {

    color:
        #16804c;
}


.ppcv-parent-status.warning {

    color:
        #a56910;
}


.ppcv-parent-status.error {

    color:
        #b53636;
}


.ppcv-parent-status.info {

    color:
        #63717d;
}


.ppcv-legacy-hidden {

    display:
        none !important;
}


/* ============================================================
   CHILD TABLE
   ============================================================ */

.ppcv-child-area {

    padding:
        0 16px 16px;
}


.ppcv-table-toolbar {

    min-height:
        49px;

    display:
        flex;

    align-items:
        center;

    gap:
        8px;

    border-top:
        1px solid var(--ppcv-border-soft);
}


.ppcv-toolbar-actions {

    display:
        flex;

    gap:
        5px;
}


.ppcv-toolbar-actions button {

    height:
        30px;

    display:
        inline-flex;

    align-items:
        center;

    gap:
        5px;

    padding:
        0 9px;

    color:
        #59646d;

    background:
        #ffffff;

    border:
        1px solid #d9dee2;

    border-radius:
        5px;

    font-family:
        inherit;

    font-size:
        9px;

    cursor:
        pointer;
}


.ppcv-child-search {

    position:
        relative;

    width:
        270px;

    margin-left:
        4px;
}


.ppcv-child-search i {

    position:
        absolute;

    top:
        50%;

    left:
        10px;

    transform:
        translateY(-50%);

    color:
        #8c959d;

    font-size:
        9px;
}


.ppcv-child-search input {

    box-sizing:
        border-box;

    width:
        100%;

    height:
        30px;

    padding:
        0 9px 0 29px;

    border:
        1px solid #d9dee2;

    border-radius:
        5px;

    outline:
        none;

    font-family:
        inherit;

    font-size:
        9px;
}


.ppcv-child-count {

    margin-left:
        auto;

    color:
        #7d8790;

    font-size:
        9px;
}


.ppcv-table-wrap,
.ppcv-preview-table-wrap {

    overflow:
        auto;

    border:
        1px solid #dfe4e8;

    border-radius:
        6px;
}


.ppcv-table {

    width:
        100%;

    min-width:
        720px;

    border-collapse:
        separate;

    border-spacing:
        0;

    background:
        #ffffff;

    font-size:
        10px;
}


.ppcv-table th {

    height:
        36px;

    padding:
        0 10px;

    color:
        #69747d;

    background:
        #f5f6f7;

    border-bottom:
        1px solid #dfe4e8;

    text-align:
        left;

    font-size:
        8px;

    font-weight:
        700;

    text-transform:
        uppercase;

    letter-spacing:
        .35px;

    white-space:
        nowrap;
}


.ppcv-table td {

    height:
        42px;

    padding:
        5px 10px;

    border-bottom:
        1px solid #eceff1;

    color:
        #3d4850;

    vertical-align:
        middle;
}


.ppcv-table tbody tr:last-child td {

    border-bottom:
        0;
}


.ppcv-table tbody tr.selected {

    background:
        #f4fbf7;
}


.ppcv-table tbody tr.inactive {

    color:
        #8e979e;

    background:
        #fbfbfc;
}


.ppcv-check-col {

    width:
        38px;

    text-align:
        center !important;
}


.ppcv-qty-col {

    width:
        105px;
}


.ppcv-jc-col {

    width:
        175px;
}


.ppcv-code {

    color:
        #225e91;

    font-family:
        "IBM Plex Mono",
        monospace;

    font-size:
        10px;

    font-weight:
        600;
}


.ppcv-description {

    display:
        block;

    max-width:
        360px;

    overflow:
        hidden;

    white-space:
        nowrap;

    text-overflow:
        ellipsis;
}


.ppcv-table-input {

    box-sizing:
        border-box;

    height:
        29px;

    padding:
        0 8px;

    border:
        1px solid #d8dee3;

    border-radius:
        4px;

    outline:
        0;

    font-family:
        inherit;

    font-size:
        9px;
}


.ppcv-table-input.qty {

    width:
        75px;
}


.ppcv-table-input.jc {

    width:
        145px;
}


.ppcv-table-input:disabled {

    color:
        #9ca4ab;

    background:
        #f2f3f4;
}


.ppcv-empty-table {

    height:
        70px !important;

    color:
        #8d969d !important;

    text-align:
        center;
}


/* ============================================================
   PRIORITY
   ============================================================ */

.ppcv-priority-line {

    padding:
        0 16px 15px;
}


.ppcv-priority {

    min-height:
        31px;

    display:
        inline-flex;

    align-items:
        center;

    gap:
        6px;

    padding:
        0 10px;

    color:
        #9c3333;

    background:
        #fff7f7;

    border:
        1px solid #eccaca;

    border-radius:
        999px;

    font-family:
        inherit;

    font-size:
        9px;

    font-weight:
        650;

    cursor:
        pointer;
}


.ppcv-priority.active {

    color:
        #ffffff;

    background:
        #c93b3b;

    border-color:
        #c93b3b;
}


/* ============================================================
   AUTOFILL
   ============================================================ */

.ppcv-autofill {

    margin:
        0 16px 16px;

    overflow:
        hidden;

    background:
        #fbfcfd;

    border:
        1px solid #dfe5e9;

    border-radius:
        6px;
}


.ppcv-autofill-head {

    min-height:
        43px;

    display:
        flex;

    align-items:
        center;

    justify-content:
        space-between;

    padding:
        0 12px;

    color:
        #476154;

    background:
        #f1f8f4;

    border-bottom:
        1px solid #d9e9df;

    font-size:
        9px;

    font-weight:
        600;
}


.ppcv-autofill-head > div {

    display:
        flex;

    align-items:
        center;

    gap:
        6px;
}


.ppcv-autofill-head > span {

    color:
        #688072;

    font-size:
        8px;
}


.ppcv-autofill-grid {

    display:
        grid;

    grid-template-columns:
        repeat(3, minmax(0, 1fr));

    gap:
        10px;

    padding:
        12px;
}


.ppcv-process-section {

    padding:
        0 12px 12px;
}


.ppcv-process-head {

    min-height:
        43px;

    display:
        flex;

    align-items:
        center;

    justify-content:
        space-between;

    border-top:
        1px solid #e5e9ec;
}


.ppcv-process-head strong {

    display:
        block;

    color:
        #47525b;

    font-size:
        9px;
}


.ppcv-process-head span {

    color:
        #8a949c;

    font-size:
        8px;
}


.ppcv-total-days {

    display:
        flex;

    align-items:
        baseline;

    gap:
        4px;

    color:
        #63717c;
}


.ppcv-total-days strong {

    color:
        #23303a;

    font-size:
        15px;
}


.ppcv-process-grid {

    display:
        grid;

    grid-template-columns:
        repeat(2, minmax(0, 1fr));

    gap:
        6px;
}


.ppcv-process-row {

    min-height:
        38px;

    display:
        grid;

    grid-template-columns:
        31px minmax(0, 1fr) 105px;

    align-items:
        center;

    gap:
        7px;

    padding:
        0 8px;

    background:
        #ffffff;

    border:
        1px solid #e2e6e9;

    border-radius:
        5px;
}


.ppcv-process-step {

    width:
        25px;

    height:
        22px;

    display:
        flex;

    align-items:
        center;

    justify-content:
        center;

    color:
        #567086;

    background:
        #edf2f5;

    border-radius:
        4px;

    font-size:
        8px;

    font-weight:
        700;
}


.ppcv-process-name {

    min-width:
        0;

    overflow:
        hidden;

    color:
        #39454e;

    font-size:
        9px;

    font-weight:
        550;

    white-space:
        nowrap;

    text-overflow:
        ellipsis;
}


.ppcv-process-days-control {

    height:
        27px;

    display:
        grid;

    grid-template-columns:
        1fr auto;

    align-items:
        center;

    overflow:
        hidden;

    border:
        1px solid #dde2e6;

    border-radius:
        4px;
}


.ppcv-process-days-control input {

    width:
        100%;

    height:
        25px;

    padding:
        0 5px;

    border:
        0;

    outline:
        0;

    text-align:
        center;

    font-size:
        9px;
}


.ppcv-process-days-control span {

    padding:
        0 6px;

    color:
        #8a949c;

    background:
        #f5f6f7;

    border-left:
        1px solid #e1e5e8;

    font-size:
        7px;
}


/* ============================================================
   ACTION BAR
   ============================================================ */

.ppcv-action-bar {

    position:
        fixed;

    z-index:
        300;

    left:
        var(--sidebar-width, 250px);

    right:
        0;

    bottom:
        0;

    min-height:
        62px;

    display:
        flex;

    align-items:
        center;

    justify-content:
        space-between;

    gap:
        20px;

    padding:
        0 28px;

    background:
        rgba(255,255,255,.97);

    border-top:
        1px solid #dfe3e7;

    box-shadow:
        0 -6px 18px rgba(28,39,49,.04);

    backdrop-filter:
        blur(8px);
}


.ppcv-action-bar > div:first-child {

    display:
        flex;

    align-items:
        center;

    gap:
        7px;

    color:
        #7b858e;

    font-size:
        9px;
}


/* ============================================================
   MODALS
   ============================================================ */

.ppcv-overlay,
.modal-overlay {

    position:
        fixed;

    z-index:
        10000;

    inset:
        0;

    display:
        none;

    align-items:
        center;

    justify-content:
        center;

    padding:
        20px;

    background:
        rgba(18, 27, 35, .43);
}


.ppcv-overlay.open,
.modal-overlay.open {

    display:
        flex;
}


.ppcv-modal,
.ppcv-upload-modal {

    width:
        min(920px, 95vw);

    max-height:
        88vh;

    display:
        flex;

    flex-direction:
        column;

    overflow:
        hidden;

    background:
        #ffffff;

    border:
        1px solid #dbe1e5;

    border-radius:
        9px;

    box-shadow:
        0 24px 60px rgba(17, 29, 39, .2);
}


.ppcv-modal-head,
.ppcv-upload-head {

    min-height:
        64px;

    display:
        flex;

    align-items:
        center;

    justify-content:
        space-between;

    padding:
        0 17px;

    border-bottom:
        1px solid #e3e7ea;

    background:
        #ffffff;
}


.ppcv-modal-head span,
.ppcv-upload-head span {

    display:
        block;

    margin-bottom:
        2px;

    color:
        #8a949c;

    font-size:
        7px;

    font-weight:
        700;

    letter-spacing:
        .7px;
}


.ppcv-modal-head h2,
.ppcv-upload-head h2 {

    margin:
        0;

    color:
        #273139;

    font-size:
        14px;

    font-weight:
        650;
}


.ppcv-modal-head button,
.ppcv-upload-head button {

    width:
        30px;

    height:
        30px;

    display:
        flex;

    align-items:
        center;

    justify-content:
        center;

    color:
        #727d86;

    background:
        #f4f5f6;

    border:
        0;

    border-radius:
        5px;

    cursor:
        pointer;
}


.ppcv-modal-body,
.ppcv-upload-body {

    overflow-y:
        auto;

    padding:
        16px;
}


.ppcv-modal-footer {

    min-height:
        59px;

    display:
        flex;

    align-items:
        center;

    justify-content:
        flex-end;

    gap:
        7px;

    padding:
        0 16px;

    border-top:
        1px solid #e4e8eb;

    background:
        #fafbfc;
}


.ppcv-preview-summary {

    margin-bottom:
        12px;

    padding:
        10px 12px;

    color:
        #46545f;

    background:
        #f3f7fa;

    border:
        1px solid #dce5eb;

    border-radius:
        5px;

    font-size:
        10px;
}


/* ============================================================
   UPLOAD
   ============================================================ */

.ppcv-upload-dropzone {

    display:
        flex;

    flex-direction:
        column;

    align-items:
        center;

    justify-content:
        center;

    min-height:
        220px;

    padding:
        22px;

    border:
        1px dashed #cbd4db;

    border-radius:
        7px;

    background:
        #fafbfc;

    text-align:
        center;
}


.ppcv-upload-icon {

    width:
        46px;

    height:
        46px;

    display:
        flex;

    align-items:
        center;

    justify-content:
        center;

    margin-bottom:
        10px;

    color:
        #4b7da7;

    background:
        #edf4fa;

    border-radius:
        10px;

    font-size:
        18px;
}


.ppcv-upload-dropzone strong {

    color:
        #35414a;

    font-size:
        12px;
}


.ppcv-upload-dropzone p {

    margin:
        5px 0 14px;

    color:
        #88939c;

    font-size:
        9px;
}


.ppcv-upload-filename {

    margin-top:
        9px;

    color:
        #6f7a83;

    font-size:
        9px;
}


.ppcv-upload-help {

    display:
        grid;

    grid-template-columns:
        25px minmax(0, 1fr);

    gap:
        8px;

    margin-top:
        12px;

    padding:
        10px;

    color:
        #54636f;

    background:
        #f4f8fb;

    border:
        1px solid #dce7ef;

    border-radius:
        6px;
}


.ppcv-upload-help strong {

    display:
        block;

    font-size:
        9px;
}


.ppcv-upload-help span {

    display:
        block;

    margin-top:
        2px;

    color:
        #7a8791;

    font-size:
        8px;
}


.ppcv-mapping-status {

    margin-top:
        11px;

    color:
        #76818a;

    font-size:
        9px;
}


.ppcv-upload-summary {

    margin-bottom:
        10px;

    font-size:
        10px;

    font-weight:
        600;
}


.ppcv-upload-table {

    max-height:
        430px;

    overflow:
        auto;

    border:
        1px solid #dfe4e8;

    border-radius:
        6px;
}


.ppcv-upload-table table {

    width:
        100%;

    border-collapse:
        collapse;

    font-size:
        9px;
}


.ppcv-upload-table thead {

    position:
        sticky;

    top:
        0;

    z-index:
        2;

    background:
        #f4f6f7;
}


.ppcv-upload-table th,
.ppcv-upload-table td {

    padding:
        7px 8px;

    border-bottom:
        1px solid #e7ebee;

    white-space:
        nowrap;
}


.ppcv-upload-actions {

    display:
        flex;

    justify-content:
        flex-end;

    gap:
        7px;

    margin-top:
        12px;
}


/* ============================================================
   UPLOAD LOADING
   ============================================================ */

.ppcv-loading-overlay {

    position:
        fixed;

    z-index:
        11000;

    inset:
        0;

    display:
        none;

    align-items:
        center;

    justify-content:
        center;

    background:
        rgba(20, 29, 37, .48);
}


.ppcv-loading-overlay.show {

    display:
        flex;
}


.ppcv-loading-card {

    width:
        min(390px, 90vw);

    padding:
        25px;

    background:
        #ffffff;

    border-radius:
        9px;

    box-shadow:
        0 20px 50px rgba(20, 30, 40, .22);

    text-align:
        center;
}


.upload-spinner {

    width:
        32px;

    height:
        32px;

    margin:
        0 auto 12px;

    border:
        3px solid #e5eaee;

    border-top-color:
        #246da9;

    border-radius:
        50%;

    animation:
        ppcv-spin .8s linear infinite;
}


.ppcv-loading-card h3 {

    margin:
        0;

    font-size:
        13px;
}


.ppcv-loading-card p {

    margin:
        6px 0 12px;

    color:
        #7b8790;

    font-size:
        9px;
}


.upload-loading-percent {

    margin-bottom:
        6px;

    color:
        #42617a;

    font-size:
        10px;

    font-weight:
        650;
}


.upload-loading-bar {

    height:
        6px;

    overflow:
        hidden;

    margin-bottom:
        10px;

    background:
        #e8edf1;

    border-radius:
        999px;
}


.upload-loading-bar-fill {

    width:
        0%;

    height:
        100%;

    background:
        #2d75ae;

    border-radius:
        inherit;

    transition:
        width .25s ease;
}


.ppcv-loading-card small {

    color:
        #909aa2;

    font-size:
        8px;
}


@keyframes ppcv-spin {

    to {
        transform:
            rotate(360deg);
    }
}


/* ============================================================
   FALLBACK NOTICE
   ============================================================ */

.ppcv-notice {

    position:
        fixed;

    z-index:
        20000;

    top:
        18px;

    right:
        18px;

    max-width:
        360px;

    display:
        flex;

    align-items:
        center;

    gap:
        8px;

    padding:
        10px 12px;

    color:
        #2f4c3b;

    background:
        #eef9f3;

    border:
        1px solid #cbe5d5;

    border-radius:
        6px;

    box-shadow:
        0 12px 30px rgba(23, 38, 30, .12);

    font-size:
        10px;
}


.ppcv-notice.error {

    color:
        #7c3434;

    background:
        #fff3f3;

    border-color:
        #eccaca;
}


.ppcv-toast-enter-active,
.ppcv-toast-leave-active {

    transition:
        opacity .15s ease,
        transform .15s ease;
}


.ppcv-toast-enter-from,
.ppcv-toast-leave-to {

    opacity:
        0;

    transform:
        translateY(-5px);
}


/* ============================================================
   DARK THEME
   ============================================================ */

html.jms-dark-theme
.ppcv-page {

    --ppcv-bg:
        #111820;

    --ppcv-surface:
        #1c252e;

    --ppcv-surface-soft:
        #202a33;

    --ppcv-text:
        #e5ebef;

    --ppcv-muted:
        #909ca6;

    --ppcv-border:
        #35414c;

    --ppcv-border-soft:
        #313c46;
}


html.jms-dark-theme
.ppcv-header,

html.jms-dark-theme
.ppcv-section,

html.jms-dark-theme
.ppcv-action-bar {

    background:
        #1c252e;

    border-color:
        #35414c;
}


html.jms-dark-theme
.ppcv-document-head h1,
html.jms-dark-theme
.ppcv-section-title strong {

    color:
        #eef2f4;
}


/* ============================================================
   RESPONSIVE
   ============================================================ */

@media (max-width: 1100px) {

    .ppcv-order-grid {

        grid-template-columns:
            repeat(2, minmax(0, 1fr));
    }


    .ppcv-item-grid {

        grid-template-columns:
            repeat(2, minmax(0, 1fr));
    }


    .ppcv-process-grid {

        grid-template-columns:
            1fr;
    }

}


@media (max-width: 760px) {

    .ppcv-page {

        padding:
            0 12px 100px;
    }


    .ppcv-header {

        margin:
            0 -12px 14px;

        padding:
            0 16px;
    }


    .ppcv-document-head {

        align-items:
            flex-start;

        flex-direction:
            column;
    }


    .ppcv-order-grid,
    .ppcv-item-grid,
    .ppcv-bom-entry-row,
    .ppcv-autofill-grid {

        grid-template-columns:
            1fr;
    }


    .ppcv-table-toolbar {

        align-items:
            stretch;

        flex-direction:
            column;

        padding:
            10px 0;
    }


    .ppcv-child-search {

        width:
            100%;
    }


    .ppcv-child-count {

        margin-left:
            0;
    }


    .ppcv-action-bar {

        left:
            0;

        padding:
            9px 12px;
    }


    .ppcv-action-bar > div:first-child {

        display:
            none;
    }

}

</style>