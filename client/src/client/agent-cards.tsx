import { useEffect, useState } from 'react';
import { rpc, type BackendInfo } from './api';
import './agent-cards.css';

type Item = {id:string; label:string; detail:string; status?:string};
const statusLabel:Record<string,string>={pending:'待处理',running:'进行中',returned:'工具已返回',success:'已完成',failed:'失败'};
export type AgentCard = {id:string; kind:'learning_route'|'comparison'|'checklist'; title:string; summary:string;
  items:Item[]; revision:number; conversation:string; conversation_title?:string; updated_at:string; plan_id?:string};

export function AgentCards({info, conversation, sourceTitle, onPlan}:{
  info:BackendInfo; conversation?:string; sourceTitle?:string; onPlan?:(id:string)=>void;
}) {
  const [cards,setCards]=useState<AgentCard[]>([]);
  useEffect(()=>{
    let active=true, timer:number;
    async function load(){
      try {
        const result=await rpc<{cards:AgentCard[]}>(info,'agent_cards_workspace',{});
        if(active)setCards(result.cards.filter(card=>card.conversation && (!conversation || card.conversation===conversation)));
      } catch { if(active)setCards([]); }
      if(active)timer=window.setTimeout(load,5000);
    }
    void load();
    return ()=>{active=false;clearTimeout(timer);};
  },[info.port,info.token,conversation]);
  if(!cards.length)return null;
  return <section className="agent-cards" aria-label="对话产物">{cards.map(card=>
    <article className="agent-card" key={card.id} data-card-id={card.id} data-revision={card.revision}>
      <header><small>{card.kind==='comparison'?'比较':card.kind==='learning_route'?'学习路线':'清单'}</small><h3>{card.title}</h3></header>
      {card.summary && <p>{card.summary}</p>}
      {card.kind==='comparison' ? <dl className="agent-comparison">{card.items.map(item=><div key={item.id}><dt>{item.label}</dt><dd>{item.detail}</dd></div>)}</dl> :
       <ol className={card.kind==='learning_route'?'agent-route':'agent-checklist'}>{card.items.map(item=><li key={item.id}><strong>{item.label}</strong>{item.detail && <p>{item.detail}</p>}{item.status && <small>{statusLabel[item.status] || item.status}</small>}</li>)}</ol>}
      <footer><small>{(sourceTitle || card.conversation_title) ? `来自「${sourceTitle || card.conversation_title}」` : '来自对话'} · {card.revision > 1 ? '已更新' : '已保存'}</small>
        {card.plan_id && onPlan && <button type="button" onClick={()=>onPlan(card.plan_id!)}>查看练习</button>}</footer>
    </article>
  )}</section>;
}
