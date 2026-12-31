const {chromium}=require('playwright-core');
(async()=>{
 const browser=await chromium.launch({channel:'chrome',headless:true});
 const page=await browser.newPage({viewport:{width:1366,height:840}});
 page.setDefaultTimeout(18000);
 page.on("pageerror",e=>console.log("JS",e));
 page.on('response',async r=>{if(r.status()>=400) console.log(r.url(),r.status(),(await r.text()).slice(0,200))});
 try {
 await page.goto(process.argv[2]||"http://127.0.0.1:17812");
 await page.waitForSelector('#add-images:not([disabled])'); await page.waitForSelector('#media-file:enabled',{state:'attached'});
 await page.setInputFiles('#media-file','test/input.png');
 await page.waitForSelector('#photo-restore');
 await page.screenshot({path:'test/home.png'});
 await page.click('#photo-restore');
 await page.waitForSelector('#photo-after:visible');
 await page.click('[data-look=vivid]');
 await page.click('#undo-edit');
 await page.click('#redo-edit');
 await page.click('[data-view=after]');
 await page.click('#mode-edit');
 await page.click('#mode-color');
 await page.waitForSelector('#photo-save:enabled');
 await page.screenshot({path:'test/canvas.png'});
 await page.click('#photo-save');
 await page.waitForSelector('#photo-editor',{state:'hidden'});
 console.log('editor passed');
 } catch(e) {console.log(e.message);await page.screenshot({path:'test/error.png'});process.exitCode=1}
 finally {await browser.close()}
})();

