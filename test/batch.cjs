const {chromium}=require('playwright-core'),assert=require('node:assert/strict'),fs=require('fs');
(async()=>{
 const browser=await chromium.launch({channel:'chrome',headless:true});
 const page=await browser.newPage({viewport:{width:1366,height:840}});
 page.setDefaultTimeout(9000);
 const errors=[];
 page.on("pageerror",e=>{errors.push(e);console.log("JS",e)});
 page.on('response',async r=>{if(r.status()>=400) console.log(r.url(),r.status(),(await r.text()).slice(0,200))});
 try {
 let ready=false;
 await page.route('**/status',r=>ready?r.continue():r.fulfill({json:{ready:false,message:'Checking NVIDIA GPU…'}}));
 const full=process.argv.includes("--full"); await page.goto("http://127.0.0.1:17812");
 await page.waitForSelector("#startup:visible");
 assert(await page.isDisabled('#media-file'));
 assert.equal(await page.locator('#engine,#models-button').count(),0);
 ready=true;
 await page.waitForSelector('#startup',{state:'hidden'});
 await page.screenshot({path:'test/empty.png'});
 const files=Array.from({length:11},(_,n)=>({name:'Trial '+(n+1)+'.png',mimeType:'image/png',buffer:fs.readFileSync('test/input.png')}));
 await page.setInputFiles('#media-file',files);
 await page.waitForSelector('#source-error:visible');
 await page.setInputFiles('#media-file',files.slice(0,10));
 await page.waitForSelector('#run:enabled');
 await page.locator('.file-row button').last().click();
 await page.setInputFiles('#media-file',files.slice(9,10));
 await page.waitForFunction(()=>document.querySelectorAll('.file-row').length===10);
 await page.click('#run');
 await page.waitForFunction(()=>document.querySelectorAll('.queue-job').length===10);
 await page.screenshot({path:'test/queue.png'});
 if (!full) { for(let i=10;i>=3;i--) await page.getByRole('button',{name:'Cancel upscale · Trial '+i+'.png',exact:true}).click();
 await page.waitForFunction(()=>document.querySelectorAll('[data-state=cancelled]').length===8);
 await page.locator('.queue-dismiss').last().click();
 await page.waitForFunction(()=>document.querySelectorAll('.queue-job').length===9);
 console.log('startup, limit, add, remove, queue, cancel passed');
 } await page.waitForSelector('#batch-exports button:enabled',{timeout:260000});
 assert.equal(await page.locator('[data-state=complete]').count(),full?10:2);
 const download=async(selector,path)=>{let [d]=await Promise.all([page.waitForEvent('download'),page.click(selector)]); await d.saveAs('test/'+path+'.zip')};
 await download('#batch-exports button',full?'full10':'all');
 await page.click('#select-history');
 await page.locator('.history-item').first().click();
 await download('#export-selected','selected');
 await page.screenshot({path:'test/done.png'});
 assert.equal(errors.length,0);
 console.log('batch and selected downloads passed');
 } catch(e) {console.log(e.message);await page.screenshot({path:'test/batch-error.png'});process.exitCode=1}
 finally {await browser.close()}
})();

