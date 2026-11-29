import { useEffect, useState } from 'react';
import { rpc, type BackendInfo } from './api';

type Space = {id:string; title:string; label:string; task:string; paused?:number; documents:number|null};
type Result = {ok:boolean; error?:string; status:string; spaces:Space[]; last_sync?:number;
  unreadable?:number; matches:{node:string; title:string; space_title:string; excerpt:string}[]};

export function WikiSources({info}:{info:BackendInfo}) {
  const [page,setPage]=useState<Result|null>(null), [error,setError]=useState('');
  const [query,setQuery]=useState(''), [hits,setHits]=useState<Result['matches']>([]);
  const [selected,setSelected]=useState(''), [label,setLabel]=useState(''), [task,setTask]=useState('');
  const call=(payload:Record<string,unknown>)=>rpc<Result>(info,'material_operation',{payload});
  useEffect(()=>{
    let active=true;
    let lastSync:number|undefined;
    async function load(){
      try{
        const next=await call({action:'wiki_list'});
        if(active){setPage(next.ok ? next : null);setError(next.error || '');if(next.status!=='已同步' || next.last_sync!==lastSync)setHits([]);lastSync=next.last_sync;}
      }catch{if(active){setPage(null);setHits([]);setError('知识来源状态读取失败');}}
    }
    void load();
    const timer=setInterval(()=>void load(),30000);
    return ()=>{active=false;clearInterval(timer);};
  },[info.port,info.token]);
  async function act(payload:Record<string,unknown>){
    try{const result=await call(payload); if(!result.ok)throw Error(result.error);
      setPage(result);setHits(result.matches);setError('');
    }catch{setError('操作未完成，请重新核对授权和连接。');setHits([]);}
  }
  return <section aria-label="飞书知识空间" className="space-y-2">
    <h3>飞书知识空间</h3><p>同步范围为当前授权账号可列出的空间及其下的云文档正文。暂停某个空间可移除其本地正文。</p><p>{page?.status || error || '读取中'} {page?.last_sync && new Date(page.last_sync*1000).toLocaleString()}</p>
    {Boolean(page?.unreadable) && <p>{page?.unreadable} 篇文档未获正文读取权限</p>}
    <button type="button" className="desk-btn" onClick={()=>void act({action:'wiki_refresh'})}>刷新飞书来源</button>
    {page?.spaces.map(s=><div key={s.id}><button type="button" className="desk-btn" onClick={()=>{
      setSelected(s.id);setLabel(s.label);setTask(s.task);setHits([]);
    }}>{s.label || s.title}</button> {s.label && s.title} · 空间尾号 {s.id.slice(-6)} · {s.paused ? '已暂停' : s.documents == null ? '正在核对文档' : s.documents+' 篇文档'} {s.task && ' · '+s.task}</div>)}
    {page?.spaces.some(s=>s.id===selected) && <div>
      <button type="button" className="desk-btn" onClick={()=>void act({action:page?.spaces.find(s=>s.id===selected)?.paused?'wiki_resume':'wiki_pause',space_id:selected})}>{page?.spaces.find(s=>s.id===selected)?.paused?'恢复同步':'暂停同步并移除本地正文'}</button>
      <label>本地名称<input value={label} onChange={e=>setLabel(e.target.value)}/></label>
      <label>关联任务编号<input value={task} onChange={e=>setTask(e.target.value)}/></label>
      <button type="button" className="desk-btn" onClick={()=>void act({action:'wiki_label',space_id:selected,label,task})}>保存本地关联</button>
      <button type="button" className="desk-btn" onClick={()=>{setSelected('');setHits([]);}}>返回所有空间</button>
    </div>}
    {page?.status === '已同步' && <div>
      <label>{selected ? '搜索该空间' : '搜索所有飞书空间'}<input value={query} onChange={e=>setQuery(e.target.value)}/></label>
      <button type="button" className="desk-btn" onClick={()=>void act({action:'wiki_search',query,space_id:selected})}>搜索正文</button>
      {hits.map(h=><p key={h.node}><strong>{h.title}</strong> {h.excerpt}</p>)}
    </div>}
    {error && page && <p role="alert">{error}</p>}
  </section>;
}
