const {test,assert,React,create,act,loader,text}=require('./component-fixture.cjs');
test('chat and Today render saved cards, update one revision and exclude other conversations from chat',async()=>{
  let next;
  const timers=new Map();let seq=0;
  global.window={setTimeout(fn){next=fn;timers.set(++seq,fn);return seq;}};
  const saved=[{id:'a',conversation:'one',kind:'comparison',title:'列车对比',summary:'周末出行',
    items:[{id:'t',label:'早班车',detail:'八点发车'}],updated_at:'',revision:1},
    {id:'b',conversation:'two',kind:'checklist',title:'资料进度',summary:'',
    items:[{id:'s',label:'课程表',detail:'已核对'}],updated_at:'',revision:1}];
  const load=loader({'./api':{rpc:async (_,method,args)=>{
    assert.equal(method,'agent_cards_workspace');assert.deepEqual(args,{});return {cards:structuredClone(saved)};
  }}});
  const Cards=load('agent-cards').AgentCards;
  const card=conversation=>React.createElement(Cards,{conversation,info:{port:1,token:'qa'}});
  let v;
  await act(async()=>{v=create(card('one'));});
  assert.equal(v.root.findAllByType('article').length,1);
  assert.equal(v.root.findAllByType('dl').length,1);assert(!text(v.toJSON()).includes('课程表'));
  saved[0].items[0].detail='九点发车';saved[0].revision++;
  await act(async()=>next());assert(text(v.toJSON()).includes('九点发车'));
  assert.equal(v.root.findAllByType('article').length,1);
  await act(async()=>v.update(card(undefined)));
  assert.equal(v.root.findAllByType('article').length,2);assert.equal(v.root.findAllByType('ol').length,1);
  saved.splice(0);await act(async()=>next());assert.equal(v.toJSON(),null);
  await act(async()=>v.unmount());
});
