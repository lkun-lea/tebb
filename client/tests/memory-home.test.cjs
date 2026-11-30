const {test,assert,React,create,act,loader,text,button}=require('./component-fixture.cjs');

test('memory home selects only active personal evidence and edits the versioned account preference',async()=>{
  const values=new Map(),writes=[];
  global.window={addEventListener(){},removeEventListener(){}};
  global.localStorage={getItem:key=>values.get(key)??null,setItem:(k,v)=>values.set(k,v),removeItem:k=>values.delete(k)};
  global.crypto=require('node:crypto').webcrypto;
  const personal={id:'pref',version:4,category:'communication',kind:'preference',text:'先给结论',scope:'user',state:'active',sync_state:'synced',updated:'2026-11-29'};
  const page={ok:true,mode:'account',account:{key:'owner'},revision:1,records:[personal,
    {...personal,id:'project',scope:'project',text:'限项目的内容'}, {...personal,id:'old',state:'deleted',text:'旧偏好'}]};
  const load=loader({'./personalization':{},'./memory-diary-view':{},'./page-stack':{usePageActive:()=>true},
    './api':{rpc:async(_,method,args)=>{
      if(method==='personalization_action'){writes.push(args.payload);return {...page,revision:2,receipt:{id:args.payload.request_id}};}
      return page;
    }}});
  const {MemoryHome}=load('memory-home');
  let view;await act(async()=>{view=create(React.createElement(MemoryHome,{info:{port:1,token:'qa'},onAccount(){}}));});
  assert(!text(view.root).includes('限项目的内容'));assert(!text(view.root).includes('旧偏好'));
  await act(async()=>button(view,'沟通偏好先给结论').props.onClick());
  await act(async()=>view.root.findByType('textarea').props.onChange({target:{value:'先列依据'}}));
  await act(async()=>view.root.findByType('form').props.onSubmit({preventDefault(){}}));
  assert.equal(writes.length,1);
  assert.equal(writes[0].id,'pref');assert.equal(writes[0].version,4);
  assert.equal(writes[0].payload.text,'先列依据');assert.equal(writes[0].payload.scope,'user');
  assert(!values.has('tebb.memory.portrait.v1'));
  view.unmount();
});

test('guest edits a legacy portrait without changing other stored fields or creating diary entries',async()=>{
  const key='tebb.memory.portrait.v1';
  const values=new Map([[key,JSON.stringify({activity:'旧目标',habit:'',summary:'旧摘要',updated:{activity:'2026-11-28'},birthday:'06-18'})]]);
  global.window={addEventListener(){},removeEventListener(){}};
  global.localStorage={getItem:k=>values.get(k)??null,setItem:(k,v)=>values.set(k,v),removeItem:k=>values.delete(k)};
  const load=loader({'./personalization':{},'./memory-diary-view':{},'./page-stack':{usePageActive:()=>true},
    './api':{rpc:async()=>({ok:true,mode:'local',account:{key:'local'},revision:1,records:[]})}});
  let view;await act(async()=>{view=create(React.createElement(load('memory-home').MemoryHome,{info:{port:1,token:'qa'},onAccount(){}}));});
  await act(async()=>button(view,'＋ 补充近况').props.onClick());
  await act(async()=>view.root.findByType('textarea').props.onChange({target:{value:'新目标'}}));
  await act(async()=>view.root.findByType('form').props.onSubmit({preventDefault(){}}));
  const record=JSON.parse(values.get(key));
  assert.equal(record.activity,'新目标');assert.equal(record.summary,'');
  assert.equal(record.birthday,'06-18');assert.deepEqual(record.updated,{activity:'2026-11-28'});
  view.unmount();
});
test('diary is read-only, merges personal handwritten history and renders generated quotes; consent requires a user action',async()=>{
 let calls=[],enabled=false;
 const source={id:'chat-1',title:'资料整理',enabled:false};
 const entry={id:'auto',day:'2026-11-30',title:'一次资料整理',summary:'整理了公开课程',body:'今天梳理了公开课程笔记。',sources:[{conversation:'chat-1',message:'m1',quote:'把公开课程笔记归档'}]};
 global.window={setInterval(){return 1},clearInterval(){},addEventListener(){},removeEventListener(){}};
 const load=loader({'../journal/art/pet.svg':'pet','./page-stack':{usePageActive:()=>true},'./memory-diary':{readDiary:async()=>[{id:'auto',day:'2026-11-29',created:1,body:'旧手写标题\n旧手写正文'}]},'./api':{rpc:async(_info,method,args)=>{
  calls.push({method,args});if(method==='set_companion_diary_consent')enabled=args.enabled;
  return {entries:[entry],conversations:[{...source,enabled}]};
 }}});
 const {MemoryDiary}=load('memory-diary-view');const info={port:1,token:'qa'};
 let view;await act(async()=>{view=create(React.createElement(MemoryDiary,{info}))});
 assert.deepEqual(calls.map(c=>c.method),['load_companion_diary']);
 assert(!button(view,'写一则日记'));
 assert.equal(view.root.findAllByType('summary').length,2);
 assert(text(view.root).includes(entry.body));assert(text(view.root).includes(entry.sources[0].quote));assert(text(view.root).includes('旧手写正文'));
 await act(async()=>button(view,'日记来源').props.onClick());
 const box=()=>view.root.findByType('input');assert.equal(box().props.checked,false);
 await act(async()=>box().props.onChange({target:{checked:true}}));
 assert.deepEqual(calls.at(-1),{method:'set_companion_diary_consent',args:{conversation:'chat-1',enabled:true}});
 assert.equal(box().props.checked,true);
 await act(async()=>view.update(React.createElement(MemoryDiary,{info:{...info,scope:'collaboration'}})));
 assert(!text(view.root).includes(entry.body));assert(text(view.root).includes('旧手写正文'));
 assert.equal(calls.length,2);await act(async()=>view.unmount());
});
