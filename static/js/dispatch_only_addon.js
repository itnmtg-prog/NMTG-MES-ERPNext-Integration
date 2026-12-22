/* NMTG_DISPATCH_ONLY_ADDON_V1
 * Independent enhancements for the existing SERVER Dispatch Vue bundle.
 * Does not patch Vue internals or replace the compiled application.
 */
(() => {
  'use strict';
  const $ = (selector, root = document) => root.querySelector(selector);
  const make = (tag, className, text) => {
    const node = document.createElement(tag);
    if (className) node.className = className;
    if (text !== undefined) node.textContent = String(text);
    return node;
  };
  async function api(url, options) {
    const response = await fetch(url, {credentials: 'same-origin', cache: 'no-store', ...options});
    const data = await response.json().catch(() => ({}));
    if (!response.ok || !data.success) throw new Error(data.error || `Request failed (${response.status})`);
    return data;
  }
  const show = (el, message, failure = false) => {
    el.textContent = message;
    el.classList.toggle('is-error', failure);
    el.setAttribute('role', failure ? 'alert' : 'status');
  };

  // Feature A: exact-DEV two-file CSV + XLSX parser, a local modal instead of a Vue rebuild.
  function initImporter() {
    const launcher = $('#nmtg-do-import-launch');
    if (!launcher) return;
    const overlay = make('div', 'nmtg-do-overlay');
    overlay.hidden = true;
    overlay.innerHTML = `
      <section class="nmtg-do-modal" role="dialog" aria-modal="true" aria-labelledby="nmtg-do-import-title">
        <header class="nmtg-do-modal-head"><div><small>DISPATCH PLANNING</small>
          <h2 id="nmtg-do-import-title">WO → Sales Order Import</h2>
          <p>Upload both reports, preview WO matches, and explicitly save up to 20 reservations per batch.</p>
        </div><button type="button" class="nmtg-do-close" aria-label="Close import dialog">×</button></header>
        <div class="nmtg-do-files">
          <label>1. WO–SO mapping report (.csv)<input id="nmtg-do-wo-file" type="file" accept=".csv,text/csv" /></label>
          <label>2. Sales Order Due with Rate (.xlsx)<input id="nmtg-do-sales-file" type="file" accept=".xlsx,application/vnd.openxmlformats-officedocument.spreadsheetml.sheet" /></label>
        </div>
        <div class="nmtg-do-actions">
          <button type="button" id="nmtg-do-preview">Preview Matches</button>
          <button type="button" id="nmtg-do-saved">View Recent Reservations</button>
          <label class="nmtg-do-checkbox"><input id="nmtg-do-unmatched" type="checkbox"> Include unmatched WOs</label>
        </div>
        <p id="nmtg-do-import-message" class="nmtg-do-feedback" role="status"></p>
        <div id="nmtg-do-import-preview"></div>
      </section>`;
    document.body.appendChild(overlay);
    const closeBtn = $('.nmtg-do-close', overlay);
    const woInput = $('#nmtg-do-wo-file', overlay);
    const excelInput = $('#nmtg-do-sales-file', overlay);
    const previewBtn = $('#nmtg-do-preview', overlay);
    const recentBtn = $('#nmtg-do-saved', overlay);
    const unmatched = $('#nmtg-do-unmatched', overlay);
    const feedback = $('#nmtg-do-import-message', overlay);
    const target = $('#nmtg-do-import-preview', overlay);
    let preview = null;
    let busy = false;
    const selectMap = new Map();
    const lineMap = new Map();
    const canChoose = row => ['ready', 'choose_so_line'].includes(row.status);
    const toggleBusy = value => {
      busy = value;
      previewBtn.disabled = value;
      recentBtn.disabled = value;
      woInput.disabled = value;
      excelInput.disabled = value;
      closeBtn.disabled = value;
    };
    const reset = () => { preview = null; selectMap.clear(); lineMap.clear(); target.replaceChildren(); };
    [woInput, excelInput].forEach(input => input.addEventListener('change', reset));
    launcher.addEventListener('click', () => { overlay.hidden = false; closeBtn.focus(); });
    closeBtn.addEventListener('click', () => { if (!busy) overlay.hidden = true; });
    overlay.addEventListener('click', event => { if (event.target === overlay && !busy) overlay.hidden = true; });
    document.addEventListener('keydown', event => {
      if (event.key === 'Escape' && !overlay.hidden && !busy) overlay.hidden = true;
    });
    unmatched.addEventListener('change', () => { if (preview) drawPreview(); });

    previewBtn.addEventListener('click', async () => {
      reset();
      if (!woInput.files[0] || !excelInput.files[0]) {
        show(feedback, 'Select both the CSV and the Excel file.', true); return;
      }
      if ([woInput.files[0], excelInput.files[0]].some(file => file.size > 12 * 1024 * 1024)) {
        show(feedback, 'Each file must be 12 MB or smaller.', true); return;
      }
      const form = new FormData();
      form.append('wo_file', woInput.files[0]);
      form.append('sales_file', excelInput.files[0]);
      toggleBusy(true); show(feedback, 'Checking both files against JMS. No records will be saved.');
      try {
        preview = await api('/api/dispatch-planning/so-import/preview', {method: 'POST', body: form});
        show(feedback, `Preview: ${preview.total_csv} WO rows, ${preview.total_excel} SO rows. ` +
          `${preview.counts?.ready || 0} ready, ${preview.counts?.choose_so_line || 0} require a delivery line. ` +
          (preview.preview_only ? 'These files are preview-only.' : 'Nothing has been saved.'));
        drawPreview();
      } catch (err) { show(feedback, err.message, true); }
      finally { toggleBusy(false); }
    });

    function drawPreview() {
      target.replaceChildren();
      if (!preview) return;
      const rows = (preview.rows || [])
        .filter(row => unmatched.checked || row.status !== 'wo_not_found')
        .sort((a,b) => Number(canChoose(b)) - Number(canChoose(a)))
        .slice(0, 120);
      const info = make('p', 'nmtg-do-note', `Showing ${rows.length} matching/priority rows out of ${(preview.rows || []).length} report rows.`);
      target.append(info);
      const wrapper = make('div', 'nmtg-do-table-scroll');
      const table = make('table', 'nmtg-do-table');
      const head = make('thead'); const trh = make('tr');
      ['Choose','WO','SO','SO Qty','Status / reason','Excel delivery line'].forEach(h => trh.append(make('th','',h)));
      head.append(trh); table.append(head);
      const body = make('tbody');
      rows.forEach(row => {
        const tr = make('tr'); const choose = make('td');
        const check = make('input'); check.type = 'checkbox'; check.disabled = !canChoose(row) || !!preview.preview_only;
        check.checked = selectMap.has(row.id);
        check.addEventListener('change', () => {
          if (check.checked && selectMap.size >= Number(preview.pilot_limit || 20)) {
            check.checked = false; show(feedback, 'Maximum 20 reservations per batch.', true); return;
          }
          if (check.checked) selectMap.set(row.id,row); else selectMap.delete(row.id);
          updateSelection();
        });
        choose.append(check); tr.append(choose);
        [row.wo, row.so || '—', row.so_qty, `${row.status}: ${row.message || ''}`].forEach(v => tr.append(make('td','',v)));
        const opts = make('td');
        if ((row.options || []).length > 1) {
          const select = make('select'); select.setAttribute('aria-label', `Excel delivery line for ${row.wo}`);
          const first = make('option','','Choose SO line'); first.value=''; select.append(first);
          row.options.forEach((option, i) => {
            const entry = make('option','',`${option.delivery_date} · ${option.customer} · ₹${option.rate}`);
            entry.value=String(i); select.append(entry);
          });
          if (lineMap.has(row.id)) select.value = String(lineMap.get(row.id));
          select.addEventListener('change', () => {
            if (select.value === '') lineMap.delete(row.id); else lineMap.set(row.id,Number(select.value));
          });
          opts.append(select);
        } else if (row.options?.length === 1) {
          opts.textContent = `${row.options[0].delivery_date} · ${row.options[0].customer} · ₹${row.options[0].rate}`;
        } else { opts.textContent = '—'; }
        tr.append(opts); body.append(tr);
      });
      table.append(body); wrapper.append(table); target.append(wrapper);
      const footer = make('div', 'nmtg-do-footer');
      const count = make('strong', '', `Selected: ${selectMap.size} / ${preview.pilot_limit || 20}`);
      const save = make('button', '', 'Confirm Selected Allocations');
      save.type = 'button'; save.disabled = !selectMap.size || !!preview.preview_only;
      save.addEventListener('click', confirmSelected);
      footer.append(count,save); target.append(footer);
      function updateSelection() {
        count.textContent = `Selected: ${selectMap.size} / ${preview.pilot_limit || 20}`;
        save.disabled = !selectMap.size || !!preview.preview_only;
      }
    }

    async function confirmSelected() {
      if (!preview || !selectMap.size || busy || preview.preview_only) return;
      const selected = [];
      for (const row of selectMap.values()) {
        const option = row.options.length === 1 ? 0 : lineMap.get(row.id);
        if (!Number.isInteger(option) || option < 0 || option >= row.options.length) {
          show(feedback, `Choose the correct Excel delivery line for WO ${row.wo}.`, true); return;
        }
        selected.push({id: row.id, option});
      }
      if (!window.confirm(`Save ${selected.length} WO/SO planning reservation(s) to SERVER?\n`+
        `This does NOT change Job Cards, production, billing or the existing Dispatch planning grid. Continue?`)) return;
      toggleBusy(true);
      try {
        const data = await api('/api/dispatch-planning/so-import/confirm', {
          method:'POST',headers:{'Content-Type':'application/json'},
          body:JSON.stringify({token:preview.token, selected})
        });
        reset();
        show(feedback, `Successfully saved ${data.count} WO/SO reservation(s). The regular SERVER planning grid is unchanged.`);
        const p = make('p','nmtg-do-note',data.allocated.map(x => `${x.wo} → ${x.so}: ${x.qty} Nos.`).join(' · '));
        target.append(p);
      } catch (err) { show(feedback, err.message, true); }
      finally { toggleBusy(false); }
    }

    recentBtn.addEventListener('click', async () => {
      reset(); toggleBusy(true); show(feedback, 'Loading saved WO/SO reservations…');
      try {
        const data = await api('/api/dispatch-planning/so-import/recent');
        show(feedback, `${data.data.length} recent saved reservations. These are planning records, not JC splits.`);
        const wrapper = make('div','nmtg-do-table-scroll');
        const table = make('table','nmtg-do-table');
        const head = make('tr');
        ['WO','SO','Customer','Quantity','Delivery','Unit rate','Assigned'].forEach(t => head.append(make('th','',t)));
        table.append(head);
        data.data.forEach(row => {
          const tr=make('tr');
          [row.work_order_no,row.so_no,row.customer_name,row.qty,row.delivery_date,row.unit_rate,row.assigned_at].forEach(v => tr.append(make('td','',v == null ? '' : v)));
          table.append(tr);
        });
        wrapper.append(table); target.append(wrapper);
      } catch (err) { show(feedback, err.message, true); }
      finally { toggleBusy(false); }
    });
  }

  // Feature B: link JCs inside the existing Production SFG traceability drawer.
  // The FG is resolved from the displayed WO; if more than one FG matches,
  // the operator must explicitly select the intended parent/assembly.
  function attachJcLink(modal) {
    if (modal.dataset.nmtgJcAddon) return;
    const summary = $('.nmtg-ppc-modal-summary', modal);
    const body = $('.nmtg-ppc-modal-body', modal);
    if (!summary || !body) return;
    modal.dataset.nmtgJcAddon = '1';
    const woSpan = Array.from(summary.querySelectorAll('span')).find(node => /^WO\s*:/i.test(node.textContent.trim()));
    const wo = woSpan?.textContent?.replace(/^WO\s*:/i,'').trim() || '';
    const assembly = $('.nmtg-ppc-modal-header p', modal)?.textContent?.trim() || '';
    const form = make('form','nmtg-do-jc-form');
    const label = make('label','',`Link Job Cards to Production SFG · WO ${wo}`);
    const row = make('div','nmtg-do-jc-row');
    const input = make('input'); input.type='text'; input.placeholder='118182, 118183';
    input.autocomplete='off'; input.setAttribute('aria-label','Job Card numbers, separated by commas');
    const button = make('button','', 'Validate & Link'); button.type='submit'; button.disabled=true;
    const pick = make('select'); pick.hidden=true; pick.setAttribute('aria-label','Choose FG parent and assembly');
    const status = make('small','nmtg-do-jc-status','Checking the WO and linking permissions…');
    status.setAttribute('role','status');
    row.append(input,button); form.append(label,pick,row,status);
    summary.insertAdjacentElement('afterend',form);
    let choices = [];
    input.addEventListener('input', () => { button.disabled = !input.value.trim() || !pick.value; });
    pick.addEventListener('change', () => { button.disabled = !input.value.trim() || !pick.value; });
    api('/api/dispatch-planning/fg-jc-candidates?'+new URLSearchParams({wo})).then(data => {
      choices = data.data || [];
      if (!choices.length) { show(status,'No active FG records found for this WO.', true); return; }
      const soLabel = Array.from(summary.querySelectorAll('span')).find(node => /^SO\s*:/i.test(node.textContent.trim()));
      const so = soLabel?.textContent?.replace(/^SO\s*:/i,'').trim() || '';
      const rawSo = val => ['','—','-','Not Recorded','N/A'].includes(String(val || '').trim()) ? '' : String(val).trim();
      let matched = choices.filter(item => String(item.assembly_name||'').trim()===assembly && rawSo(item.so_no)===rawSo(so));
      if (matched.length !== 1 && choices.length === 1) matched = choices;
      pick.replaceChildren();
      const placeholder=make('option','','Select FG parent / assembly'); placeholder.value=''; pick.append(placeholder);
      choices.forEach(item => {
        const option=make('option','', `${item.parent_code || '-'} · ${item.assembly_name || '-'} · SO ${item.so_no || '-'} · ${item.customer_name || '-'}`);
        option.value=String(item.item_id); pick.append(option);
      });
      pick.hidden = choices.length===1;
      if (matched.length===1) pick.value=String(matched[0].item_id);
      else pick.hidden=false;
      button.disabled = !input.value.trim() || !pick.value;
      show(status, pick.value ? 'Ready. Only validated JCs belonging to this WO and FG can be linked.' :
        'Multiple FG identities exist. Select the correct parent, assembly and SO before linking.');
    }).catch(err => {
      if (/permission|login/i.test(err.message)) { form.remove(); return; }
      show(status,err.message,true);
    });
    form.addEventListener('submit', async event => {
      event.preventDefault(); event.stopPropagation();
      const itemId=Number(pick.value);
      const numbers=input.value.split(/[\s,;]+/).map(x => x.trim()).filter(Boolean);
      if (!itemId || !numbers.length || numbers.length>20 || numbers.some(n => !/^\d{1,12}$/.test(n))) {
        show(status,'Choose FG and enter 1–20 numeric JC numbers.',true); return;
      }
      button.disabled=true; show(status,'Validating Job Cards against PPC and FG identity…');
      try {
        const result=await api(`/api/dispatch-planning/fg-jc-link/${itemId}`, {
          method:'POST',headers:{'Content-Type':'application/json'},
          body:JSON.stringify({job_card_numbers:numbers})
        });
        show(status,result.message+'. Close and reopen Production SFG to refresh the JC timeline.');
        input.value='';
      } catch (err) { show(status,err.message,true); }
      finally { button.disabled=!pick.value || !input.value.trim(); }
    });
  }

  document.addEventListener('DOMContentLoaded', () => {
    initImporter();
    let queued = false;
    const observer=new MutationObserver(() => {
      if (queued) return;
      queued=true;
      queueMicrotask(() => {
        queued=false;
        document.querySelectorAll('.nmtg-ppc-modal.nmtg-fgj-right-ppc-drawer').forEach(attachJcLink);
      });
    });
    observer.observe(document.body,{childList:true,subtree:true});
    document.querySelectorAll('.nmtg-ppc-modal.nmtg-fgj-right-ppc-drawer').forEach(attachJcLink);
  });
})();
