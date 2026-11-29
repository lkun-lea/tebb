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
