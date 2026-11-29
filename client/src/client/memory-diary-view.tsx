import { useEffect, useState } from 'react';
import { readDiary, saveDiary, type DiaryEntry } from './memory-diary';
import { usePageActive } from './page-stack';
import pet from '../journal/art/pet.svg';

function today(){
  const date=new Date();
  return [date.getFullYear(),String(date.getMonth()+1).padStart(2,'0'),String(date.getDate()).padStart(2,'0')].join('-');
}
export function MemoryDiary(){
  const active = usePageActive();
  const [entries,setEntries] = useState<DiaryEntry[]|null>(null);
  const [draft,setDraft] = useState<DiaryEntry|null>(null);
  const [busy,setBusy] = useState(false);
  const [error,setError] = useState('');
  const [revision,setRevision] = useState(0);
  useEffect(()=>{
    if(!active)return;
    let valid=true;
    const refresh=()=>{void readDiary().then(rows=>{if(valid){setEntries(rows);setError('');}}).catch(()=>{if(valid)setError('日记读取失败，请重试。');});};
    refresh();
    window.addEventListener('focus',refresh);
    return ()=>{valid=false;window.removeEventListener('focus',refresh);};
  },[active,revision]);
  async function save(){
    if(!draft||!draft.day||!draft.body.trim()||busy)return;
    setBusy(true);
    try{
      await saveDiary({...draft,body:draft.body.trim()});
      setDraft(null);setRevision(n=>n+1);
    }catch{setError('日记未保存。原文已留在编辑框，可以重试。');}
    finally{setBusy(false);}
  }
  return <>
    <div className="mh-diary-head"><img alt="" src={pet}/><div><h2>tebb 的陪伴日记</h2><small>当前空间 · 仅在本机保存</small></div></div>
    {error&&<p role="alert">{error} <button onClick={()=>setRevision(n=>n+1)}>重新读取</button></p>}
    {draft?<form className="mh-card" onSubmit={e=>{e.preventDefault();void save();}}>
      <label>日期<input type="date" required value={draft.day} onChange={e=>setDraft({...draft,day:e.target.value})}/></label>
      <label>今天想记下什么？<textarea autoFocus required maxLength={6000} rows={4} value={draft.body} onChange={e=>setDraft({...draft,body:e.target.value})}/></label>
      <footer><button type="button" disabled={busy} onClick={()=>setDraft(null)}>取消</button><button className="mh-primary" disabled={busy||!draft.body.trim()||!draft.day}>保存日记</button></footer>
    </form>:<button className="mh-write" onClick={()=>setDraft({id:crypto.randomUUID(),day:today(),created:Date.now(),body:''})}>写一则日记</button>}
    {entries===null?<p role="status">正在读取日记…</p>:entries.length===0?<section className="mh-card"><h2>第一篇日记还没写下</h2><p>留下一段想回看的经历。</p></section>:entries.map(note=>
      <details className="mh-card" key={note.id}><summary><time dateTime={note.day}>{note.day}</time><strong>{note.body.split('\n')[0].slice(0,36)}</strong></summary>
      <p style={{whiteSpace:'pre-wrap'}}>{note.body}</p><small>你写下的日记</small></details>)}
  </>;
}
