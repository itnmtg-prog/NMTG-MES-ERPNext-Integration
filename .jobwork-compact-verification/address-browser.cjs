const {chromium}=require('playwright-core');
const assert=require('node:assert/strict');
const fs=require('node:fs');
const path=require('node:path');
(async()=>{
const browser=await chromium.launch({channel:'chrome'});
try{
 const context=await browser.newContext({acceptDownloads:true});
 const page=await context.newPage();
 const errors=[]; page.on('pageerror',e=>errors.push(e.message));
 await page.route('http://localhost:17542/**',route=>{
  const file=new URL(route.request().url()).pathname;
  if(file==='/')return route.fulfill({contentType:'text/html',body:'<button>Print</button><button>PDF</button>'});
  return route.fulfill({path:file==='/jobwork-export.js'?path.resolve('jobwork-export.js'):path.resolve('../jobwork_assets',file.slice(1)),contentType:'application/javascript'});
 });
 await page.goto('http://localhost:17542/');
 await page.evaluate(async()=>{
 const module=await import('/jobwork-export.js');
 const open=window.open;
 window.open=(...args)=>{const popup=open.apply(window,args);popup.print=()=>popup.document.body.dataset.printed='yes';return popup;};
 document.querySelector('button').onclick=()=>module.printChallan(window.fixture);
 document.querySelectorAll('button')[1].onclick=()=>module.exportChallanPdf(window.fixture);
 });
 for(const [id,party,count,total,process] of [['0000027238','Ravi Metal Treatment Private Limited',11,576,'Heat Treatment'],['0000027279','J.K. Steel Forge',4,32,'Forging'],['multipage','Test Party',65,65,'Forging']]){
 const data={title:'Job Work Challan',filename:id+'.pdf',metadata:[['Party Name',party],['Address',id==='0000027238'?'Plot No C-1-227\r\nGround Floor\nE1 Road\nRajkot\nGujarat':'Long industrial address '.repeat(7)],['Original Challan Number',id],['Processing Type',process]],date:'11/12/2026',totalQty:total,weightSummary:{label:'Total Weight',value:'81.25'},remark:'Optional remark',company:{displayName:'NMTG Mechtrans Techniques Pvt. Ltd.',registeredAddress:'Registered company address',gstin:'GSTIN-TEST'},logo:'data:image/svg+xml,'+encodeURIComponent('<svg xmlns="http://www.w3.org/2000/svg" width="64" height="36"><rect width="64" height="36" fill="black"/></svg>'),headers:['Job Card','Part','Model Description','Material Specification','Quantity','NMTG MTC','Total Weight'],columnWidths:[70,80,200,180,60,100,80],rows:Array.from({length:count},(_,i)=>['JC'+(i+1),'Part '+i,'Long Model Description '.repeat(3),'Material specification '.repeat(3),i===0?total-count+1:1,'','1.25'])};
 await page.evaluate(data=>window.fixture=data,data);
 const [popup]=await Promise.all([page.waitForEvent('popup'),page.getByText('Print',{exact:true}).click()]);
 await popup.waitForFunction(()=>document.body.dataset.printed==='yes');
 assert.deepEqual(await popup.locator('tbody tr').evaluateAll(rs=>rs.map(r=>[...r.cells].map(c=>c.textContent))),data.rows.map(r=>r.map(String)));
 assert.deepEqual(await popup.locator('.signature-box strong').allTextContents(),['Prepared by','Checked by','Authorized Signatory',"Receiver's Sign"]);
 assert.equal(await popup.locator('.signature-section').count(),1);
 if(id==='0000027238'){
  const address=popup.locator('.summary-address .summary-value');
  assert.equal(await address.textContent(),'Plot No C-1-227, Ground Floor, E1 Road, Rajkot, Gujarat');
  assert.ok(await address.evaluate(e=>e.getBoundingClientRect().height<=parseFloat(getComputedStyle(e).lineHeight)+0.5));
  const tops=await popup.locator('.summary-item').evaluateAll(es=>es.map(e=>e.offsetTop));
  assert.equal(tops[0],tops[1]);assert.ok(tops[2]>tops[1]);assert.ok(tops.slice(2).every(y=>y===tops[2]));
  console.log('PASS Ravi address: one line and two aligned metadata rows');
 }
 const metrics=await popup.evaluate(()=>({pages:document.querySelectorAll('.print-sheet').length,header:document.querySelector('.document-header').offsetHeight,meta:document.querySelector('.batch-summary').offsetHeight,overflow:[...document.querySelectorAll('td,th,.summary-value')].some(e=>e.scrollWidth>e.clientWidth+1||e.scrollHeight>e.clientHeight+1)}));
 assert.ok(metrics.header<63 && metrics.meta<110 && !metrics.overflow,JSON.stringify(metrics));
 assert.equal(metrics.pages>1,count===65);
 await popup.pdf({path:id+'-print.pdf',preferCSSPageSize:true,printBackground:true});
 await popup.close();
 const [download]=await Promise.all([page.waitForEvent('download',{timeout:45000}),page.getByText('PDF',{exact:true}).click()]);
 await download.saveAs(id+'-export.pdf');
 assert.equal(fs.readFileSync(id+'-export.pdf').subarray(0,4).toString(),'%PDF');
 console.log('PASS',id,'rows',count,'quantity',total,JSON.stringify(metrics),'shared signatures and PDF download');
 }
 assert.deepEqual(errors,[]);
}finally{await browser.close();}
})().catch(e=>{console.error(e);process.exitCode=1;});

