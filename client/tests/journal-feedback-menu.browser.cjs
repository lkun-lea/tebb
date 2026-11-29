const assert = require('node:assert/strict');
const path = require('node:path');
const {chromium} = require(process.env.UI_PLAYWRIGHT_CORE_PATH || 'playwright-core');

(async () => {
  const browser = await chromium.launch({headless:true,executablePath:process.env.UI_CHROMIUM_PATH});
  try {
    const page = await browser.newPage({viewport:{width:320,height:340}});
    const source = path.resolve(__dirname,'../src/journal');
    await page.setContent('<main></main>');
    await page.addStyleTag({path:path.join(source,'journal.css')});
    for (const file of ['buttons.js','journal.js']) await page.addScriptTag({path:path.join(source,file)});
    await page.evaluate(() => new TodayJournal(document.querySelector('main'), a=>window.feedback=a).update({
      day:'2026-11-29',questions:[],online:true,sections:[{key:'morning',title:'早报',rows:[]}]
    }));
    const trigger = page.getByRole('button',{name:'今日手记卡片选项'});
    for(const top of [8,284]){
      await trigger.evaluate((el,top)=>Object.assign(el.style,{position:'fixed',top:top+'px',right:'4px'}),top);
      await trigger.focus();await page.keyboard.press('Enter');
      const panel=page.locator('.jr-feedback-panel:popover-open');
      await panel.waitFor();
      await page.waitForFunction(()=>document.activeElement?.textContent.includes('调整卡片'));
      const box=await panel.boundingBox();
      assert(box.x>=0 && box.y>=0 && box.x+box.width<=320 && box.y+box.height<=340);
      assert(top<20 ? box.y>top : box.y+box.height<=top);
      await page.keyboard.press('ArrowDown');
      assert.equal(await page.locator(':focus').innerText(),'不感兴趣');
      await page.keyboard.press('End');
      assert.equal(await page.locator(':focus').innerText(),'内容重复');
      await page.keyboard.press('Escape');
      assert(await trigger.evaluate(el=>document.activeElement===el));
      await trigger.click();await panel.waitFor();await page.mouse.click(2,2);
      await panel.waitFor({state:'hidden'});
    }
    await trigger.click();await page.getByRole('button',{name:'调整卡片 告诉 tebb 你希望怎么改',exact:true}).click();
    assert.equal(await page.evaluate(()=>window.feedback.type),'edit-card-preference');
    await page.evaluate(()=>new TodayJournal(document.querySelector('main'),()=>{}).update({
      day:'2026-11-29',online:true,sections:[],questions:[{run:'sample',version:'v1',conversation:'chat',
        asked:Date.now()/1000,prompt:'会议需要多少分钟？',title:'测试会议'}]
    }));
    const questionTrigger=page.getByRole('button',{name:'待答任务卡片选项'});
    for(const width of [320,900]){
      await page.setViewportSize({width,height:480});
      const stamp=await page.locator('.jr-stamp').boundingBox();
      const button=await questionTrigger.boundingBox();
      assert(stamp.x+stamp.width<=button.x,'时间戳与反馈入口需要各自的空间');
      await questionTrigger.click();
      await page.getByRole('button',{name:'信息有误',exact:true}).waitFor();
      await page.keyboard.press('Escape');
    }
    console.log('320px: top/bottom positioning, keyboard, Escape, outside click and preference passed');
  } finally {await browser.close();}
})().catch(e=>{console.error(e);process.exitCode=1;});

