import { useCallback, useEffect, useRef, useState } from 'react';
import { readDiary, type DiaryEntry } from './memory-diary';
import { rpc, type BackendInfo } from './api';
import { usePageActive } from './page-stack';
import pet from '../journal/art/pet.svg';

type Source = {conversation:string; message:string; quote:string};
type Entry = {id:string; day:string; title:string; summary:string; body:string; sources:Source[]};
type DiaryPage = {entries:Entry[]; conversations:{id:string;title:string;enabled:boolean}[]};

function handwritten(note:DiaryEntry):Entry {
  const [first,...rest]=note.body.split(/\r?\n/);
  return {id:'manual:'+note.id,day:note.day,title:first.slice(0,36)||'手写日记',
    summary:(rest.join(' ').trim()||note.body).slice(0,100),body:note.body,sources:[]};
}

export function MemoryDiary({info}:{info:BackendInfo|null}){
  const active=usePageActive();
  const [legacy,setLegacy]=useState<DiaryEntry[]>([]);
  const [page,setPage]=useState<DiaryPage|null>(null);
  const [settings,setSettings]=useState(false);
  const [pending,setPending]=useState('');
  const [legacyError,setLegacyError]=useState(''),[error,setError]=useState('');
  const [loaded,setLoaded]=useState(false);
  const [revision,setRevision]=useState(0);
  const generation=useRef(0),writing=useRef(false);
  const canRead=!!info&&info.scope!=='collaboration';
  const refresh=useCallback(async()=>{
    if(writing.current)return;
    const version=++generation.current;
    const accepted=()=>generation.current===version;
    await Promise.all([
      readDiary().then(rows=>{if(accepted()){setLegacy(rows);setLegacyError('')}})
        .catch(()=>{if(accepted())setLegacyError('本机手写日记读取失败。')}),
      canRead&&rpc<DiaryPage>(info,'load_companion_diary',{}).then(next=>{
        if(accepted()){setPage(next);setError('')}
      }).catch(e=>{if(accepted())setError(String(e))}),
    ]);
    if(accepted())setLoaded(true);
  },[info,canRead]);
  useEffect(()=>{
    if(!active)return;
    void refresh();
    window.addEventListener('focus',refresh);
    const timer=canRead?window.setInterval(refresh,60000):undefined;
    return ()=>{generation.current++;window.removeEventListener('focus',refresh);window.clearInterval(timer)};
  },[active,canRead,refresh,revision]);

  async function consent(conversation:string,enabled:boolean){
    if(!canRead||writing.current)return;
    const version=++generation.current;
    writing.current=true;setPending(conversation);
    try{
      const next=await rpc<DiaryPage>(info,'set_companion_diary_consent',{conversation,enabled});
      if(version===generation.current){setPage(next);setError('')}
    }catch(e){if(version===generation.current)setError(String(e))}
    finally{writing.current=false;setPending('')}
  }
  const conversations=canRead?page?.conversations||[]:[];
  const rows=[...(canRead?page?.entries||[]:[]).map(entry=>({entry,manual:false})),
              ...legacy.map(note=>({entry:handwritten(note),manual:true}))].sort((a,b)=>b.entry.day.localeCompare(a.entry.day));
  return <>
    <div className="mh-diary-head"><img alt="" src={pet}/><div><h2>tebb 的陪伴日记</h2><small>把值得记住的日子留下来</small></div>
      {canRead&&<button aria-expanded={settings} onClick={()=>setSettings(!settings)}>日记来源</button>}</div>
    {settings&&canRead&&<section className="mh-card"><h2>日记来源</h2><p>仅从启用时起，tebb 使用当前配置的模型，在每天 22:00 后整理所选私聊中你发出的内容。默认关闭。</p>
      {conversations.map(c=><label key={c.id} className="mh-consent"><input type="checkbox" checked={c.enabled} disabled={!!pending} onChange={e=>void consent(c.id,e.target.checked)}/>{c.title}</label>)}
      {loaded&&!error&&!conversations.length&&<p>暂无可选的本人私聊。</p>}</section>}
    {(error||legacyError)&&<p role="alert">{[error,legacyError].filter(Boolean).join(' ')} <button onClick={()=>setRevision(n=>n+1)}>重新读取</button></p>}
    {!loaded&&!rows.length?<p role="status">正在读取日记…</p>:rows.length===0&&!error&&!legacyError?<section className="mh-card"><h2>还没有陪伴日记</h2>
      <p>{canRead?(conversations.some(c=>c.enabled)?'有新的已授权内容时，tebb 将在 22:00 后整理。':'选好日记来源后，tebb 会从新对话中整理。'):'连接当前工作区后可选择日记来源。'}</p>
      {canRead&&!settings&&<button onClick={()=>setSettings(true)}>选择日记来源</button>}</section>:rows.map(({entry,manual})=>
      <details className="mh-card mh-diary-entry" key={(manual?'local:':'auto:')+entry.id}><summary><time dateTime={entry.day}>{entry.day}</time><strong>{entry.title}</strong>{entry.summary&&<span>{entry.summary}</span>}</summary>
        <div className="mh-diary-body"><p>{entry.body}</p><h3>来源</h3>{manual?<small>你保存在本机的手写日记</small>:entry.sources.length?entry.sources.map((s,i)=><blockquote key={s.conversation+':'+s.message+':'+i}><small>{conversations.find(c=>c.id===s.conversation)?.title||'本人私聊'}</small>{s.quote}</blockquote>):<small>未提供来源摘录</small>}</div></details>)}
  </>;
}
