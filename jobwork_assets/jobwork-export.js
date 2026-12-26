const escape = value => String(value ?? '').replace(/[&<>"']/g, char => (
  { '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' }[char]
));

const pageWidth = 277;
const pageHeight = 196;
const printStyles = `
  @page { size: A4 landscape; margin: 7mm 10mm; }
  * { box-sizing: border-box; }
  body { margin: 0; background: #eef1f3; color: #172630; font: 9pt/1.25 "IBM Plex Sans", Arial, sans-serif; }
  .screen-actions { width: ${pageWidth}mm; margin: 8px auto; }
  .screen-btn { padding: 6px 12px; font: inherit; cursor: pointer; }
  .print-sheet { width: ${pageWidth}mm; padding: 0 0 1px; margin: 0 auto 12px; background: #fff; }
  .document-header { display: flex; align-items: center; justify-content: space-between; gap: 16px; padding: 0 0 5px; border-bottom: 1px solid #405360; }
  .brand-section { display: flex; align-items: center; gap: 10px; min-width: 0; }
  .nmtg-logo { flex: none; width: 64px; height: 36px; object-fit: contain; }
  .company-copy { min-width: 0; overflow-wrap: anywhere; }
  .company-name { font-size: 12pt; font-weight: 700; white-space: nowrap; }
  .company-location { font-size: 7.5pt; color: #5b6b78; }
  .document-title { flex: 0 0 auto; text-align: right; }
  .document-title h1 { font-size: 13pt; margin: 0; }
  .document-subtitle { font-size: 8pt; color: #6b7b88; }
  .batch-summary { display: grid; grid-template-columns: 2.2fr 1.4fr 1fr; margin: 0 0 4px; border-bottom: 1px solid #abb5bd; }
  .summary-item { min-width: 0; padding: 3px 8px; }
  .summary-item:nth-child(3n+1) { padding-left: 0; }
  .summary-item:nth-child(3n+2), .summary-item:nth-child(3n) { border-left: 1px solid #c9d2d9; }
  .summary-item:nth-child(-n+3) { border-bottom: 1px solid #c9d2d9; }
  .summary-label { font-size: 7pt; font-weight: 600; text-transform: uppercase; letter-spacing: .04em; color: #6b7b88; }
  .summary-value, .print-note { white-space: pre-wrap; overflow-wrap: anywhere; font-weight: 400; }
  .summary-party .summary-value, .summary-challan .summary-value { font-size: 11pt; font-weight: 700; line-height: 1.2; color: #0f1d27; }
  .document-copy { margin-top: 1px; font-size: 8pt; font-weight: 700; letter-spacing: .08em; text-transform: uppercase; color: #172630; }
  .signature-name { display: flex; align-items: flex-end; justify-content: center; padding-bottom: 2px; font-weight: 600; }
  .cutting-plan-table { width: 100%; border-collapse: collapse; table-layout: fixed; font-size: 8pt; }
  .cutting-plan-table th, .cutting-plan-table td { border: 1px solid #abb5bd; padding: 3px 4px; text-align: left; vertical-align: top; white-space: pre-wrap; overflow-wrap: anywhere; }
  .cutting-plan-table th { background: #e9eef1; font-weight: 700; }
  .cutting-plan-table tr, .document-ending { break-inside: avoid; }
  .cutting-plan-table thead { display: table-header-group; }
  .print-note { margin: 6px 0 0; }
  .signature-section { display: grid; grid-template-columns: repeat(4, minmax(0, 1fr)); gap: 24px; padding: 0 12px; margin-top: 7px; text-align: center; }
  .signature-space { height: 26px; }
  .signature-line { border-top: 1px solid #405360; margin-bottom: 3px; }
  @media print {
    body { background: #fff; print-color-adjust: exact; -webkit-print-color-adjust: exact; }
    .no-print { display: none; }
    .print-sheet { margin: 0; }
    .print-sheet + .print-sheet { break-before: page; }
  }
`;

function sheet(data) {
  const cell = (tag, value) => '<' + tag + '>' + escape(value) + '</' + tag + '>';
  const item = (label, value) => {
    const isAddress = /^(?:party )?address$/i.test(label);
    const style = isAddress ? ' summary-address' : /^party name$/i.test(label) ? ' summary-party'
      : /^challan no$/i.test(label) ? ' summary-challan' : '';
    const displayValue = isAddress
      ? String(value ?? '').split(/\r\n|[\r\n\u2028\u2029]/).map(part => part.trim()).filter(Boolean)
        .reduce((address, part) => address + (address ? (address.endsWith(',') ? ' ' : ', ') : '') + part, '')
      : value;
    return '<div class="summary-item' + style + '"><div class="summary-label">' + escape(label)
      + '</div><div class="summary-value">' + escape(displayValue) + '</div></div>';
  };
  const widths = data.columnWidths.reduce((sum, width) => sum + width, 0);
  const columns = data.columnWidths.map(width => '<col style="width:' + (100 * width / widths) + '%">').join('');
  // JOBWORK_PRINT_HEADER_V2: 3 x 2 grid, date DD-MM-YYYY, Total qty carries qty and weight.
  const field = Object.fromEntries(data.metadata);
  const iso = /^(\d{4})-(\d{2})-(\d{2})$/.exec(String(data.date ?? '').trim());
  const totals = [data.totalQty ? data.totalQty + ' Nos' : '',
    data.weightSummary?.value ? data.weightSummary.value + ' kg'
      + (data.weightSummary.label === 'Total weight' ? '' : ' (partial)') : ''].filter(Boolean).join(' \u00b7 ');
  const metadata = [
    ['Party name', field['Party name']], ['Challan no', field['Original challan number']],
    ['Date', iso ? iso[3] + '-' + iso[2] + '-' + iso[1] : data.date],
    ['Address', field['Address']], ['Process type', field['Processing type']], ['Total qty', totals],
  ];
  return '<article class="print-sheet">'
    + '<header class="document-header"><div class="brand-section"><img class="nmtg-logo" alt="NMTG" src="'
    + escape(data.logo) + '"><div class="company-copy"><div><div class="company-name">'
    + escape(data.company.displayName) + '</div><div class="company-location">'
    + escape(data.company.registeredAddress) + '</div><div class="company-location">GSTIN '
    + escape(data.company.gstin) + '</div></div></div></div><div class="document-title"><h1>'
    + escape(data.title) + '</h1><div class="document-subtitle">Annexure II</div><div class="document-copy">'
    + escape(copyLabel(data)) + '</div></div></header>'
    + '<div class="batch-summary">' + metadata.map(([label,value]) => item(label,value)).join('') + '</div>'
    + '<section class="table-section"><table class="cutting-plan-table"><colgroup>' + columns
    + '</colgroup><thead><tr>' + data.headers.map(value => cell('th',value)).join('') + '</tr></thead><tbody>'
    + '</tbody></table></section></article>';
}

// JOBWORK_PRINT_COPY_SIGNATORY_V1: copy word under Annexure II (live print is ORIGINAL);
// signatory name from data (reprint) or the challan mount's data attribute (live print).
function copyLabel(data) {
  return String(data.copyLabel || 'Original').trim().toUpperCase();
}

function signatoryName(data) {
  if (data.signatory != null) return String(data.signatory).trim();
  const mount = typeof document === 'undefined' ? null : document.querySelector('[data-jobwork-signatory]');
  return mount ? String(mount.dataset.jobworkSignatory || '').trim() : '';
}

function documentEnding(doc, remark, signatory) {
  const ending = doc.createElement('div');
  ending.className = 'document-ending';
  ending.innerHTML = (remark ? '<p class="print-note"><strong>Remark</strong> ' + escape(remark) + '</p>' : '')
    + '<section class="signature-section">'
    + ['Prepared by', 'Checked by', 'Authorized Signatory', "Receiver's Sign"].map(label =>
      '<div class="signature-box">' + (label === 'Authorized Signatory' && signatory
        ? '<div class="signature-space signature-name">' + escape(signatory) + '</div>'
        : '<div class="signature-space"></div>')
      + '<div class="signature-line"></div><strong>' + escape(label) + '</strong></div>').join('') + '</section>';
  return ending;
}

function layoutPages(doc, data) {
  const root = doc.getElementById('jobwork-document');
  const template = doc.createElement('template');
  template.innerHTML = sheet(data);
  const limit = Math.floor(pageHeight * 96 / 25.4) - 2;
  const appendPage = () => {
    const page = template.content.firstElementChild.cloneNode(true);
    root.append(page);
    const address = page.querySelector('.summary-address .summary-value');
    if (address) {
      // Keep unusually long addresses readable and allow extra lines at the minimum size.
      for (const size of [8.5, 8]) {
        const lineHeight = parseFloat(doc.defaultView.getComputedStyle(address).lineHeight);
        if (address.getBoundingClientRect().height <= 2 * lineHeight + 0.5) break;
        address.style.fontSize = size + 'pt';
      }
    }
    return page;
  };

  let page = appendPage();
  for (const values of data.rows) {
    const row = page.querySelector('tbody').insertRow();
    for (const value of values) row.insertCell().textContent = value ?? '';
    if (page.offsetHeight <= limit) continue;
    if (row.rowIndex === 1) throw new Error('A Job Card row is too tall for an A4 landscape page.');
    page = appendPage();
    page.querySelector('tbody').append(row);
    if (page.offsetHeight > limit) throw new Error('A Job Card row is too tall for an A4 landscape page.');
  }

  const ending = documentEnding(doc, data.remark, signatoryName(data));
  page.append(ending);
  if (page.offsetHeight > limit && data.rows.length) {
    page = appendPage();
    page.querySelector('.table-section').remove();
    page.append(ending);
  }
  if (page.offsetHeight > limit) throw new Error('The challan details and signatures exceed one A4 landscape page.');
  return Array.from(root.children);
}

function documentHtml(data, controls) {
  return '<!doctype html><html lang="en"><meta charset="utf-8"><title>'
    + escape(data.filename.slice(0, -4)) + '</title><style>' + printStyles
    + '</style><body>' + (controls ? '<div class="screen-actions no-print">'
      + '<button id="jobwork-print" type="button" class="screen-btn primary">Print Challan</button></div>' : '')
    + '<main id="jobwork-document"></main></body></html>';
}

async function waitForArtwork(doc) {
  await Promise.all([...doc.images].map(img => img.decode().catch(() => {})));
  await doc.fonts?.ready;
}

export function downloadBlob(blob, filename) {
  const url = URL.createObjectURL(blob);
  const link = document.createElement('a');
  link.href = url;
  link.download = filename;
  document.body.append(link);
  link.click();
  link.remove();
  setTimeout(() => URL.revokeObjectURL(url), 30000);
}

export async function printChallan(data) {
  const popup = window.open('', '_blank');
  if (!popup) throw new Error('Allow pop-ups for JMS to open the challan print view.');
  popup.opener = null;
  const doc = popup.document;
  doc.open();
  doc.write(documentHtml(data, true));
  doc.close();
  const print = () => { popup.focus(); popup.print(); };
  try {
    layoutPages(doc, data);
    await waitForArtwork(doc);
  } catch (error) {
    popup.close();
    throw error;
  }
  doc.getElementById('jobwork-print').addEventListener('click', print);
  if (!popup.closed) print();
}

// JOBWORK_CHALLAN_REPRINT_V1: lay the challan out in the current page, same styles and pagination.
export async function renderChallan(doc, data) {
  let style = doc.getElementById('jobwork-print-styles');
  if (!style) {
    style = doc.createElement('style');
    style.id = 'jobwork-print-styles';
    style.textContent = printStyles;
    doc.head.append(style);
  }
  doc.getElementById('jobwork-document').replaceChildren();
  const pages = layoutPages(doc, data);
  await waitForArtwork(doc);
  return pages;
}

function loadScript(doc, filename) {
  return new Promise((resolve, reject) => {
    const script = doc.createElement('script');
    script.src = new URL(filename, import.meta.url).href;
    script.onload = resolve;
    script.onerror = () => reject(new Error('Could not load a Job Work PDF dependency.'));
    doc.head.append(script);
  });
}

export async function exportChallanPdf(data) {
  const frame = document.createElement('iframe');
  frame.title = 'Job Work PDF rendering';
  Object.assign(frame.style, { position: 'fixed', left: '-14000px', top: '0', width: '1280px', height: '900px', border: '0' });
  try {
    await new Promise(resolve => {
      frame.onload = resolve;
      frame.srcdoc = documentHtml(data, false);
      document.body.append(frame);
    });
    const doc = frame.contentDocument;
    await Promise.all([loadScript(doc, './assets/jobwork-html2canvas.min.js'), loadScript(doc, './assets/jobwork-jspdf.umd.min.js')]);
    const { html2canvas, jspdf } = frame.contentWindow;
    const pdf = new jspdf.jsPDF({ orientation: 'landscape', unit: 'mm', format: 'a4', compress: true });
    const pages = layoutPages(doc, data);
    await waitForArtwork(doc);
    for (const [index, article] of pages.entries()) {
      const image = await html2canvas(article, { scale: 1.6, backgroundColor: '#ffffff', logging: false });
      const height = pageWidth * image.height / image.width;
      if (index) pdf.addPage();
      pdf.addImage(image.toDataURL('image/jpeg', .95), 'JPEG', 10, 7, pageWidth, height);
    }
    pdf.setProperties({ title: data.filename.slice(0, -4) });
    downloadBlob(pdf.output('blob'), data.filename);
  } finally {
    frame.remove();
  }
}
