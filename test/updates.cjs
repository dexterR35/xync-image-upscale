// Update dialog states against the test server, with simulated releases.
const {chromium}=require('playwright-core'),assert=require('node:assert/strict');
(async()=>{
 const browser=await chromium.launch({channel:'chrome',headless:true});
 const errors=[];
 const base={current:'2.1.0',checked:true,error:'',available:null,whats_new:null,active:0};
 const release=(level,extra={})=>({version:'2.2.0',level,size:11500000,done:0,state:'idle',message:'',ready:false,
  notes:[{version:'2.2.0',items:['Faster previews','Fixed exports']}],...extra});
 async function open(state) {
  const page=await browser.newPage({viewport:{width:1366,height:840}});
  page.setDefaultTimeout(15000); page.on('pageerror',e=>errors.push(e.message));
  const box={state,calls:[]};
  await page.route('**/updates**',route=>{
   const path=new URL(route.request().url()).pathname;
   if(path.startsWith('/assets/')) return route.continue();
   box.calls.push(path);
   if(path==='/updates/download') box.state={...box.state,available:{...box.state.available,state:'downloading',done:4600000}};
   if(path==='/updates/install') return route.fulfill({json:{version:'2.2.0'}});
   return route.fulfill({json:box.state});
  });
  await page.addInitScript(()=>{window.sent=[];if(window.chrome)window.chrome.webview={postMessage:m=>window.sent.push(m)};});
  await page.goto(process.argv[2]||'http://127.0.0.1:17812');
  await page.waitForSelector('#startup',{state:'hidden'});
  return {page,box};
 }
 const dialog='dialog.modal[open]';
 async function none() {
  const {page}=await open(base);
  await page.click('#version'); await page.getByText('Version 2.1.0 is the latest.').waitFor();
  assert.equal(await page.locator('#update-open').isVisible(),false);
 }
 async function optional() {
  const {page}=await open({...base,available:release('optional')});
  await page.waitForSelector('#update-open:visible'); await page.waitForTimeout(2500);
  assert.equal(await page.locator(dialog).count(),0,'optional stays quiet');
  assert.equal((await page.locator('#update-open').innerText()).trim(),'Update to 2.2.0');
  await page.click('#update-open'); await page.waitForSelector(dialog);
 }
 async function recommended() {
  const {page,box}=await open({...base,available:release('recommended')});
  await page.waitForSelector(dialog); await page.screenshot({path:'test/update-recommended.png'});
  await page.getByRole('button',{name:'Later'}).click(); await page.waitForTimeout(3000);
  assert.equal(await page.locator(dialog).count(),0,'asks once');
  await page.click('#update-open'); await page.getByRole('button',{name:'Update now'}).click();
  await page.getByText('4.6 MB of 11.5 MB').waitFor(); await page.screenshot({path:'test/update-progress.png'});
  box.state={...base,available:release('recommended',{ready:true,state:'done',done:11500000})};
  await page.waitForFunction(()=>window.sent.length);
  assert.deepEqual(await page.evaluate(()=>window.sent),['update 2.2.0']);
 }
 async function required() {
  const {page,box}=await open({...base,active:1,available:release('required')});
  await page.waitForTimeout(1500); assert.equal(await page.locator(dialog).count(),0,'waits for running images');
  box.state={...box.state,active:0};
  await page.locator(dialog).waitFor({timeout:25000}); await page.screenshot({path:'test/update-required.png'});
  for(let i=0;i<3;i++) await page.keyboard.press('Escape');
  await page.mouse.click(5,5); await page.waitForTimeout(500);
  assert.equal(await page.locator(dialog).count(),1,'cannot be dismissed');
  assert.equal(await page.getByRole('button',{name:'Later'}).count(),0);
  assert.equal(await page.locator(dialog+' .modal-head button').count(),0);
 }
 async function welcome() {
  const {page}=await open({...base,whats_new:['Update button']});
  await page.getByText('Updated to 2.1.0').waitFor(); await page.getByText('Update button').waitFor();
 }
 try {
  const results=await Promise.allSettled([none(),optional(),recommended(),required(),welcome()]);
  ['none','optional','recommended','required','welcome'].forEach((name,i)=>console.log(name,results[i].status,results[i].reason?.message||''));
  assert.deepEqual(errors,[]);
  if(results.some(r=>r.status==='rejected')) process.exitCode=1;
 } catch(e) {console.log(e.message);process.exitCode=1}
 finally {await browser.close()}
})();
