import { useEffect, useMemo, useState, type ReactNode } from 'react';
import { ChevronRight } from 'lucide-react';
import { accountStorage, accountStorageKey } from './account-storage';
import { rpc, type BackendInfo } from './api';
import { PersonalizationPane } from './personalization';
import { PersonalizationController } from './personalization-state';
import { profileCategories, profileUsable } from './profile-records';
import { usePageActive } from './page-stack';
import { MemoryDiary } from './memory-diary-view';
import './memory-home.css';

const storageKey = 'tebb.memory.portrait.v1';
const fields = {activity:'近期项目', habit:'沟通偏好', birthday:'生日'};
type Field = keyof typeof fields;
type Local = Record<Field | 'summary', string>;
function readLocal(): Local {
  const raw = JSON.parse(accountStorage().getItem(storageKey) || '{}');
  const local = {activity:'', habit:'', birthday:'', summary:''} as Local;
  for (const key of ['activity','habit','birthday','summary'] as const) {
    if (typeof raw[key] === 'string') local[key] = raw[key];
  }
  return local;
}

export function MemoryHome({info,onAccount,children}: {info:BackendInfo|null;onAccount:()=>void;children?:ReactNode}) {
  const active = usePageActive();
  const [tab,setTab] = useState<'about'|'diary'>('about');
  const [editor,setEditor] = useState<Field|null>(null);
  const [value,setValue] = useState('');
  const [first,setFirst] = useState('');
  const [editingRecord,setEditingRecord] = useState<{id:string;version:number}|null>(null);
  const [original,setOriginal] = useState('');
  const [local,setLocal] = useState<Local|null>(null);
  const [error,setError] = useState('');
  const [manage,setManage] = useState(false);
  const [basis,setBasis] = useState(false);
  const controller = useMemo(()=>new PersonalizationController((method,args)=>{
    if (!info) return Promise.reject(Error('等待本地助手连接'));
    return rpc(info,method,args);
  },accountStorage()),[info]);
  const [,render] = useState(0);
  useEffect(()=>controller.subscribe(()=>render(n=>n+1)),[controller]);
  useEffect(()=>{
    if (!active) return;
    function load() {
      try { setLocal(readLocal()); setError(''); } catch {setError('本机资料读取失败，请核对原记录。');}
    }
    load();
    if (info) void controller.read();
    const sync=(e:StorageEvent)=>{if(e.key===accountStorageKey(storageKey)||!e.key)load();};
    window.addEventListener('storage',sync);
    return ()=>window.removeEventListener('storage',sync);
  },[active,info,controller]);
  const records = (controller.page?.records || []).filter(r=>r.scope==='user'&&profileUsable(r));
  const facts = records.map(r=>({id:r.id,label:profileCategories[r.category]||'已确认资料',text:r.text,source:r.source_ref||'当前账号的已确认资料'}));
  if(local) for(const field of Object.keys(fields) as Field[]){
    if(local[field]) facts.push({id:field,label:fields[field],text:local[field],source:'你填写的本机资料'});
  }
  const personal = facts.filter(r=>r.id!=='birthday');
  const preferences = records.filter(r=>r.category==='communication'||r.kind==='preference');
  const extraPreferences=local?.habit?preferences:preferences.slice(1);
  const projects = records.filter(r=>r.kind!=='preference'&&(r.category==='goal'||r.category==='project'));
  function edit(field:Field, record?:typeof records[number]){
    if(!local) return;
    const current=record?.text ?? local[field];
    setEditingRecord(record?{id:record.id,version:record.version}:null);
    setEditor(field);setOriginal(current);setValue(current);setError('');
  }
  const accountField=(field:Field)=>field!=='birthday' && controller.page?.mode==='account' && (!!editingRecord || !local?.[field]);
  const useAccount=editor && accountField(editor);
  async function save(field=editor, input=value){
    if(!field||controller.busy)return;
    if(accountField(field)){
      const text=input.trim();
      if(!text){setError('请输入内容。删除资料可在「管理已有资料」中确认。');return;}
      const existing=editingRecord && records.find(r=>r.id===editingRecord.id);
      const payload={kind:(existing && existing.kind)||(field==='habit'?'preference':'profile'),category:(existing && existing.category)||(field==='habit'?'communication':'goal'),scope:'user',scope_id:'',text};
      if(await controller.act('save',{...editingRecord,payload})){setEditor(null);setFirst('');}
      return;
    }
    try {
      const latest=readLocal();
      if(latest[field]!==(editor?original:'')){setLocal(latest);setEditor(null);setError('这项资料已在其他窗口更新，请重新打开核对。');return;}
      const next=input.trim();
      if(field==='birthday' && next && next!==(editor?original:'')){
        const match=/^(\d{2})-(\d{2})$/.exec(next);
        const date=match && new Date(Date.UTC(2000,Number(match[1])-1,Number(match[2])));
        if(!date || date.toISOString().slice(5,10)!==next){setError('请按月-日填写有效日期，例如 06-18。');return;}
      }
      if(next!==latest[field]){
        latest[field]=next;
        if(field!=='birthday') latest.summary='';
        accountStorage().setItem(storageKey,JSON.stringify({...JSON.parse(accountStorage().getItem(storageKey)||'{}'),...latest}));
      }
      setLocal(latest);setEditor(null);setFirst('');setError('');
    }catch{setError('资料未保存，请检查本机存储后重试。');}
  }
  return <main className="memory-home" aria-label="记忆"><div className="mh-content">
    <header><div><small>个人空间</small><h1>记忆</h1></div>{tab==='about'&&local&&facts.length>0&&<button onClick={()=>edit('activity')}>＋ 补充近况</button>}</header>
    <nav aria-label="记忆视图">{(['about','diary'] as const).map(key=><button key={key} aria-pressed={tab===key} onClick={()=>{setTab(key);setEditor(null);}}>{key==='about'?'关于你':'日记'}</button>)}</nav>
    {error&&<p role="alert">{error}</p>}{controller.error&&<p role="alert">{controller.error} <button onClick={()=>void controller.read()}>重试</button></p>}
    {tab==='diary'?<MemoryDiary key={info?.token} info={info}/>:editor?<form className="mh-card" onSubmit={e=>{e.preventDefault();void save();}}><label><h2>{fields[editor]}</h2>{editor==='birthday'?<input type="text" placeholder="06-18" aria-label="生日（月-日）" value={value} onChange={e=>setValue(e.target.value)}/>:<textarea autoFocus maxLength={240} rows={3} value={value} onChange={e=>setValue(e.target.value)}/>}</label><small>{useAccount?'保存到当前账号的个人资料，沿用已有同步设置。':'仅保存在当前空间的本机资料里。'}</small><footer><button type="button" onClick={()=>setEditor(null)}>取消</button><button disabled={controller.busy||(!controller.page && editor!=='birthday'&&!local?.[editor])} className="mh-primary">保存</button></footer></form>:<>
      {personal.length||local?.summary?<section className="mh-card"><small>{local?.summary?'本机缓存 · 上次生成':'已确认的资料'}</small><h2>我对你的了解</h2><p>{local?.summary||personal.slice(0,2).map(r=>r.text).join(' · ')}</p><button onClick={()=>setBasis(!basis)} aria-expanded={basis}>查看资料依据</button>{basis&&<ul>{(local?.summary?personal.filter(r=>r.id==='activity'||r.id==='habit'):personal).map(r=><li key={r.id}>{r.label} · {r.text}<small>{r.source}</small></li>)}</ul>}</section>:<section className="mh-card"><small>认识你</small><h2>最近，你最想推进哪件事？</h2><p>写一句就好，以后也可以回来改。</p><form onSubmit={e=>{e.preventDefault();void save('activity',first);}}><textarea aria-label="最近想推进的事" placeholder="例如，周五前整理好评审材料" rows={2} maxLength={240} value={first} onChange={e=>setFirst(e.target.value)}/><button className="mh-primary" disabled={!local||!controller.page||controller.busy||!first.trim()}>记下来</button></form></section>}
      {(local?.activity||projects.length>0)&&<section><h2>近期关注</h2>{projects.map(r=><details className="mh-project" key={r.id}><summary>{r.text}</summary><small>{r.source_ref||'当前账号的已确认资料'}</small><button onClick={()=>edit('activity',r)}>纠正这条记录</button></details>)}{local?.activity&&<details className="mh-project"><summary>{local.activity}</summary><small>你填写的本机资料</small><button onClick={()=>edit('activity')}>纠正这条记录</button></details>}</section>}
      <section><h2>习惯与偏好</h2><div className="mh-grid">{(['habit','birthday'] as const).map(k=><button className="mh-card" key={k} disabled={!local} onClick={()=>edit(k,k==='habit'&&!local?.habit?preferences[0]:undefined)}><small>{fields[k]}</small><strong>{local?.[k]||(k==='habit'?preferences[0]?.text:'')||'未填写'}</strong><ChevronRight size={18}/></button>)}{extraPreferences.map(record=><button className="mh-card" key={record.id} onClick={()=>edit('habit',record)}><small>{profileCategories[record.category]||'已确认偏好'}</small><strong>{record.text}</strong><ChevronRight size={18}/></button>)}</div></section>
      <button aria-expanded={manage} onClick={()=>{if(manage){void controller.read();try{setLocal(readLocal());}catch{setError('本机资料读取失败。');}}setManage(!manage);}}>管理已有资料</button>
      {manage&&<><PersonalizationPane info={info} onAccount={onAccount} initialView="records"/>{children}</>}
    </>}
  </div></main>;
}
