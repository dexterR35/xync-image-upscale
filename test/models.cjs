// Run against an installation without models: node test/models.cjs <url>
const {chromium}=require('playwright-core'),assert=require('node:assert/strict');
(async()=>{
 const browser=await chromium.launch({channel:'chrome',headless:true});
 const page=await browser.newPage({viewport:{width:1366,height:840}});
 page.setDefaultTimeout(40000);
 const errors=[]; page.on('pageerror',e=>errors.push(e.message));
 const state=()=>page.evaluate(()=>fetch('/models').then(r=>r.json()));
 try {
 await page.goto(process.argv[2]);
 await page.waitForSelector('.model-list li');
 assert.equal(await page.locator('.model-list li').count(),5);
 await page.screenshot({path:'test/models-start.png'});
 await page.keyboard.press('Escape');
 await page.waitForSelector('dialog.modal',{state:'detached'});
 await page.waitForTimeout(2500);
 assert.equal(await page.locator('dialog.modal').count(),0,'stays closed');
 await page.click('#startup .btn');
 await page.click('.model-actions .btn');
 await page.waitForSelector('.model-list .active');
 await page.waitForTimeout(7000);
 await page.screenshot({path:'test/models-busy.png'});
 await page.click('.model-actions .btn');
 await page.getByText('Resume download').waitFor();
 const paused=await state(); await page.waitForTimeout(2500); const still=await state();
 assert.equal(paused.state,'idle'); assert.equal(paused.missing_bytes,still.missing_bytes);
 await page.screenshot({path:'test/models-paused.png'});
 await page.click('.model-actions .btn');
 await page.waitForSelector('.model-list .active');
 await page.waitForTimeout(3000);
 const resumed=await state();
 assert(resumed.missing_bytes<paused.missing_bytes,'continues from the partial file');
 assert.deepEqual(errors,[]);
 console.log('modal, close, reopen, download, pause, resume passed',paused.missing_bytes,resumed.missing_bytes);
 } catch(e) {console.log(e.message,errors);await page.screenshot({path:'test/models-error.png'});process.exitCode=1}
 finally {await browser.close()}
})();
