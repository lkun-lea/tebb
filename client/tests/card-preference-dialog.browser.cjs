const assert=require('node:assert/strict');
const path=require('node:path');
const {chromium}=require(process.env.UI_PLAYWRIGHT_CORE_PATH||'playwright-core');
const esbuild=require(require.resolve('esbuild',{paths:[path.dirname(require.resolve('vite'))]}));

(async()=>{
  const client=path.resolve(__dirname,'..');
  const bundle=await esbuild.build({stdin:{resolveDir:client,loader:'tsx',contents:`
    import React from 'react';
    import {createRoot} from 'react-dom/client';
    import {CardPreferenceDialog} from './src/client/card-preference-dialog';
    const root=createRoot(document.querySelector('main'));
    root.render(<CardPreferenceDialog initial="" close={()=>root.unmount()} save={async text=>{
      window.attempts=(window.attempts||0)+1;
      if(window.attempts===1)throw Error('隔离测试：暂时离线');
      window.saved=text;
    }}/>);
  `},jsx:'automatic',bundle:true,write:false,outdir:'out',define:{'process.env.NODE_ENV':'"production"'}});
  const browser=await chromium.launch({headless:true,executablePath:process.env.UI_CHROMIUM_PATH});
  try{
    const page=await browser.newPage({viewport:{width:330,height:265}});
    await page.setContent('<main class="tebb-workspace"></main>');
    await page.addStyleTag({path:path.join(client,'src/client/ui-foundations.css')});
    for(const file of bundle.outputFiles){
      if(file.path.endsWith('.css'))await page.addStyleTag({content:file.text});
      else await page.addScriptTag({content:file.text});
    }
    const input=page.getByRole('textbox'),save=page.getByRole('button',{name:'保存更改'});
    await input.click();
    for(const keyboard of [false,true]){
      if(keyboard){await page.keyboard.press('Shift+Tab');await page.keyboard.press('Tab');}
      await page.waitForFunction(()=>getComputedStyle(document.querySelector('textarea')).boxShadow==='none');
      assert(await input.evaluate(el=>document.activeElement===el && getComputedStyle(el).outlineStyle==='none'
        && getComputedStyle(el.parentElement).outlineStyle==='solid'));
    }
    const centered=await page.getByRole('button',{name:'关闭调整卡片'}).evaluate(el=>{
      const button=el.getBoundingClientRect(),icon=el.querySelector('svg').getBoundingClientRect();
      return Math.abs(icon.x+icon.width/2-button.x-button.width/2)<=.5
        && Math.abs(icon.y+icon.height/2-button.y-button.height/2)<=.5;
    });
    assert(centered);
    assert(await save.isDisabled());
    const box=await save.boundingBox();assert(box.y>=0&&box.y+box.height<=265);
    await input.fill('课🌙'.repeat(1000)+'超');
    assert.equal(Array.from(await input.inputValue()).length,2000);
    await input.fill('会议');const tag=page.getByRole('button',{name:'＋ 优先展示'});
    await tag.click();assert(await tag.isDisabled());
    await save.click();await page.getByRole('alert').waitFor();
    assert.equal(await input.inputValue(),'会议 优先展示');
    await save.click();await page.getByRole('dialog').waitFor({state:'hidden'});
    assert.equal(await page.evaluate(()=>window.saved),'会议 优先展示');
    console.log('Short-window footer, Unicode limit, duplicate shortcut, failed save and retry passed');
  }finally{await browser.close();}
})().catch(error=>{console.error(error);process.exitCode=1});
