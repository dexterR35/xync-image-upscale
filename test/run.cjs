const {chromium}=require('playwright-core');
(async()=>{
 const browser=await chromium.launch({channel:'chrome',headless:true});
 const page=await browser.newPage({viewport:{width:1280,height:800}});
 page.setDefaultTimeout(75000);
 page.on("pageerror",e=>console.log("JS",e));
 page.on('response',async r=>{if(r.status()>=400) console.log(r.url(),r.status(),(await r.text()).slice(0,200))});
 try {
 await page.goto(process.argv[2]||"http://127.0.0.1:17812");
 await page.waitForSelector('#startup',{state:'hidden'}); await page.setInputFiles('#media-file','test/input.png');
 await page.click('#run');
 await page.waitForSelector('#download:visible, #export-menu:visible');
 await page.screenshot({path:'test/completed.png'});
 console.log('render passed',await page.locator('#status').textContent());
 }catch(e){console.log(e.message);await page.screenshot({path:'test/run-error.png'});process.exitCode=1}
 finally {await browser.close()}
})();

