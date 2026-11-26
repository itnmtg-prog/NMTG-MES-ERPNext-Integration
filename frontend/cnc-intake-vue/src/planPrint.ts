// cnc-print-template-v19
interface PrintJob {
 machine_no:string;operator_name:string;machine_sequence:number|null;
 job_card_no:string;work_order_no:string|null;sales_order_no:string|null;
 item_code:string|null;item_name:string;shop_process:string;
 job_card_quantity:number|string|null;zone:string|null;
}
function text(v:unknown){
 const s=v==null?'':String(v).trim();
 return !s||/^[?\uFFFD\u2013\u2014-]+$/.test(s)?'-':s;
}
function esc(v:unknown){
 return text(v).replace(/[&<>"']/g,c=>({
  '&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;',"'":'&#39;'
 }[c]!));
}
export function renderPlanPrint(
 rows:PrintJob[],date:string,shift:string,printedAt:string
){
 const groups=new Map<string,PrintJob[]>();
 for(const r of rows){
  const zone=text(r.zone);
  if(!groups.has(zone))groups.set(zone,[]);
  groups.get(zone)!.push(r);
 }
 const sheets:{zone:string;jobs:PrintJob[]}[]=[];
 for(const [zone,jobs] of groups){
  for(let i=0;i<jobs.length;i+=6){
   sheets.push({zone,jobs:jobs.slice(i,i+6)});
  }
 }

 const body=sheets.map(({zone,jobs},index)=>`
<section class="sheet">
 <header class="brand">
  <div>
   <div class="eyebrow">NMTG | PRODUCTION PLANNING</div>
   <h1>CNC / VMC Production Plan</h1>
  </div>
  <div class="document-label">SHOP FLOOR COPY</div>
 </header>

 <div class="meta">
  <div><span>PLAN DATE</span><strong>${esc(date)}</strong></div>
  <div><span>SHIFT</span><strong>${esc(shift)}</strong></div>
  <div><span>ZONE</span><strong>${esc(zone)}</strong></div>
  <div><span>OPERATIONS ON SHEET</span><strong>${jobs.length}</strong></div>
  <div><span>SHEET</span><strong>${index+1} / ${sheets.length}</strong></div>
 </div>

 <h2>01 <span>Planned operations</span></h2>
 <table class="planning">
  <colgroup>
   ${[7,13,4,9,8,8,11,21,14,5].map(w=>`<col style="width:${w}%">`).join('')}
  </colgroup>
  <thead><tr>
   ${['Machine','Operator','Seq.','JC No','WO No','SO No','Item Code','Item Name','Operation','Qty'].map(t=>`<th>${t}</th>`).join('')}
  </tr></thead>
  <tbody>
   ${jobs.map(r=>`<tr>${
    [
     r.machine_no,r.operator_name,r.machine_sequence,
     r.job_card_no,r.work_order_no,r.sales_order_no,
     r.item_code,r.item_name,r.shop_process,r.job_card_quantity
    ].map((v,i)=>`<td${i===2||i===9?' class="number"':''}>${esc(v)}</td>`).join('')
   }</tr>`).join('')}
  </tbody>
 </table>

 <h2>02 <span>Execution log</span></h2>
 <table class="execution">
  <colgroup>
   ${[10,5,12,16,16,10,10,21].map(w=>`<col style="width:${w}%">`).join('')}
  </colgroup>
  <thead><tr>
   ${['Machine','Seq.','JC No','Actual start','Actual end','OK qty','Rejected qty','Operator signature'].map(t=>`<th>${t}</th>`).join('')}
  </tr></thead>
  <tbody>
   ${jobs.map(r=>`<tr>
    <td>${esc(r.machine_no)}</td>
    <td class="number">${esc(r.machine_sequence)}</td>
    <td>${esc(r.job_card_no)}</td>
    ${'<td class="write-in"></td>'.repeat(5)}
   </tr>`).join('')}
  </tbody>
 </table>

 <div class="remarks"><b>Remarks</b><div></div></div>
 <div class="signatures">
  <div>Prepared by / PPC<span></span></div>
  <div>Supervisor approval<span></span></div>
  <div>Date<span></span></div>
 </div>
 <footer>
  <span>Printed: ${esc(printedAt)}</span>
  <span>Saved plan snapshot | Sheet ${index+1} of ${sheets.length}</span>
 </footer>
</section>`).join('');


 // cnc-print-system-font-v20
 const fontFamily=getComputedStyle(
  document.querySelector('.cnc-plan-table')||
  document.querySelector('.cnc-page')||
  document.body
 ).fontFamily.replace(/[<>]/g,'');

 const fontLinks=Array.from(
  document.querySelectorAll<HTMLLinkElement>('link[rel="stylesheet"]')
 ).filter(
  link=>new URL(link.href,document.baseURI).hostname==='fonts.googleapis.com'
 ).map(
  link=>`<link rel="stylesheet" href="${esc(link.href)}">`
 ).join('');
 return `<!doctype html>
<html lang="en">
<head>
<meta charset="utf-8">${fontLinks}
<title>CNC VMC Plan ${esc(date)} ${esc(shift)}</title>
<style>
@page{size:A4 landscape;margin:9mm}
*{box-sizing:border-box}button,input,select,textarea{font-family:inherit}
body{
 margin:0;background:#e9eef5;
 font:11px ${fontFamily};color:#172b42
}
.controls{
 position:sticky;top:0;z-index:5;
 background:#173c61;color:white;padding:12px 24px;
 display:flex;align-items:center;justify-content:space-between;
 font-size:13px
}
.controls button{
 border:0;border-radius:5px;background:white;color:#173c61;
 padding:9px 16px;font-weight:bold;cursor:pointer
}
.sheet{
 background:white;max-width:1100px;margin:22px auto;
 padding:26px;box-shadow:0 4px 18px #1b35551a;
 break-after:page
}
.sheet:last-child{break-after:auto}
.brand{
 display:flex;justify-content:space-between;align-items:center;
 border-bottom:3px solid #214d75;padding-bottom:12px
}
.eyebrow{
 font-size:9px;letter-spacing:1.4px;color:#526b83;font-weight:bold
}
h1{font-size:22px;margin:6px 0 0;color:#173c61}
.document-label{
 font-size:9px;border:1px solid #b4c6d7;
 padding:6px 9px;letter-spacing:1px
}
.meta{
 display:grid;grid-template-columns:repeat(5,1fr);
 border:1px solid #c6d2df;margin-top:13px
}
.meta>div{padding:9px 12px;border-right:1px solid #c6d2df}
.meta>div:last-child{border:0}
.meta span{
 display:block;font-size:8px;letter-spacing:.8px;
 color:#5b7085;margin-bottom:5px
}
.meta strong{font-size:12px}
h2{
 font-size:10px;color:#607990;
 letter-spacing:.5px;margin:14px 0 6px
}
h2 span{color:#173c61;margin-left:6px;font-size:12px}
table{
 width:100%;border-collapse:collapse;
 table-layout:fixed;font-size:10px
}
th{
 background:#edf3f9;color:#183c5c;text-align:left;
 font-size:9px;padding:7px 5px;border:1px solid #9eafbf
}
td{
 border:1px solid #b4c1cf;padding:7px 5px;
 vertical-align:middle;overflow-wrap:anywhere;line-height:1.35
}
.number{text-align:right;font-variant-numeric:tabular-nums}
.execution td{height:28px}
.execution .write-in{background:white}
thead{display:table-header-group}
tr{break-inside:avoid}
.remarks{display:flex;gap:12px;align-items:center;margin-top:12px}
.remarks div{flex:1;height:20px;border-bottom:1px solid #9eafbf}
.signatures{display:flex;gap:34px;margin-top:18px}
.signatures>div{flex:1;font-size:10px}
.signatures span{
 display:block;border-bottom:1px solid #9eafbf;height:20px
}
footer{
 display:flex;justify-content:space-between;
 border-top:1px solid #d7e0e8;padding-top:8px;
 margin-top:12px;color:#607080;font-size:8px
}
@media print{
 body{background:white;color:#111}
 .controls{display:none}
 .sheet{max-width:none;margin:0;padding:0;box-shadow:none}
 .brand{border-color:#173c61}
 th{print-color-adjust:exact;-webkit-print-color-adjust:exact}
}
</style>
</head>
<body>
<div class="controls">
 <span>CNC / VMC plan preview | A4 landscape</span>
 <button onclick="document.fonts.ready.then(function(){window.print()})">Print / Save as PDF</button>
</div>
${body}
</body>
</html>`;
}
