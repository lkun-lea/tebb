import {X} from 'lucide-react';
import {useState} from 'react';
import {WorkspaceDialog} from './workspace-dialog';
import './card-preference-dialog.css';

const limit=2000;
export function CardPreferenceDialog({initial,close,save}:{initial:string;close:()=>void;save:(text:string)=>Promise<void>}){
  const [text,setText]=useState(initial),[busy,setBusy]=useState(false),[error,setError]=useState('');
  const count=Array.from(text).length;
  const changed=text.trim()!==initial.trim();
  async function submit(){
    if(busy||!changed||count>limit)return;
    setBusy(true);setError('');
    try{await save(text.trim());close();}
    catch(e){setError(String(e));setBusy(false);}
  }
  return <WorkspaceDialog title="调整卡片" hideHeader closeDisabled={busy} onClose={close} className="card-pref-dialog">
    <header><h2>调整卡片</h2><button type="button" className="workspace-dialog-icon" aria-label="关闭调整卡片" disabled={busy} onClick={close}><X size={18} strokeWidth={1.6} aria-hidden="true"/></button></header>
    <section>
      <label htmlFor="card-pref-text">调整方向</label>
      <p id="card-pref-help">关注词用空格分隔，匹配的内容会在当前空间的看板和早晚报中优先展示。</p>
      <div className="card-pref-field ui-composite-field"><textarea id="card-pref-text" aria-describedby="card-pref-help card-pref-count" autoFocus disabled={busy} value={text}
        placeholder="希望优先看到哪些内容？例如：会议安排 项目进度"
        onChange={e=>setText(Array.from(e.target.value).slice(0,limit).join(''))}/>
        <small id="card-pref-count">{count} / {limit}</small></div>
      <div className="card-pref-tags">{['持续关注','优先展示'].map(tag=><button type="button" key={tag}
        disabled={busy||text.trim().split(/\s+/).includes(tag)||Array.from((text.trim()+' '+tag).trim()).length>limit}
        onClick={()=>setText((text.trim()+' '+tag).trim())}>＋ {tag}</button>)}</div>
      {error&&<p role="alert">{error}</p>}
    </section>
    <footer><button type="button" disabled={busy} onClick={close}>取消</button><button type="button" disabled={!changed||busy||count>limit} onClick={()=>void submit()}>{busy?'正在保存…':'保存更改'}</button></footer>
  </WorkspaceDialog>;
}
