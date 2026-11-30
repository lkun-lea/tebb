/* Windows 与 Android 的今日手记阅读器。宿主负责身份、来源校验和提交回执。 */
class TodayJournal {
  constructor(root, action, mode = 'desktop', learningSlot = null) {
    this.root = root;
    this.learningSlot = learningSlot;
    this.action = action;
    this.mode = mode;
    this.drafts = new Map();
    this.fingerprint = '';
  }
  update(data) {
    const hour = new Date().getHours();
    const light = this.mode === 'desktop'
      ? (this.root.ownerDocument.documentElement.classList.contains('dark') ? 'moon' : 'sun')
      : (hour >= 6 && hour < 18 ? 'sun' : 'moon');
    const fingerprint = light + JSON.stringify(data);
    if (fingerprint === this.fingerprint) return;
    this.fingerprint = fingerprint;
    this.data = data;
    const root = this.root;
    const editing = !this.learningSlot?.contains(document.activeElement) && root.contains(document.activeElement) && ['TEXTAREA','INPUT'].includes(document.activeElement.tagName);
    const editingField = editing && document.activeElement.dataset.question;
    const selection = editing && [document.activeElement.selectionStart, document.activeElement.selectionEnd];
    const previousKey = this.activeKey;
    if(this.mode==='desktop')root.querySelector('.jr-feedback-panel:popover-open')?.hidePopover();
    // Keep the React-owned learning slot connected while rebuilding journal rows.
    if (!this.page) root.replaceChildren();
    let beforeLearning = true;
    root.className = 'journal';
    root.dataset.light = light;
    if (this.mode === 'mobile') root.dataset.reduceMotion = String(Boolean(data.reduceMotion));
    const make = (parent, tag, style, text) => {
      const node = document.createElement(tag);
      node.className = style;
      if (text !== undefined) node.textContent = text;
      if (beforeLearning && this.learningSlot && parent === this.content) {
        parent.insertBefore(node, this.learningSlot);
      } else {
        parent.append(node);
      }
      return node;
    };
    const button = globalThis.createJournalButton;
    const q = data.questions[0];
    const record = q || data.receipt;
    const stamp = t => t ? new Date(t*1000).toLocaleTimeString('zh-CN',{hour:'2-digit',minute:'2-digit',hour12:false}) : '';
    const receivedToday = data.receipt && data.receipt.day === data.day;
    const state = q ? 'pending' : receivedToday ? 'received' : 'quiet';
    const stateChanged = root.dataset.state && root.dataset.state !== state;
    root.dataset.state = state;
    root.dataset.solo = String(Boolean(data.solo));
    const keys = new Set(data.questions.map(row => JSON.stringify([row.conversation,row.run,row.version])));
    for (const key of this.drafts.keys()) if (!keys.has(key)) this.drafts.delete(key);
    const main = this.page ||= make(root,'div','jr-page');
    const top = this.nav ||= make(main,'nav','jr-nav');
    top.replaceChildren();
    if(this.mode==='mobile') button(top,'返回主聊',()=>this.action({type:'chat'}));
    if(this.mode==='desktop') button(top,data.solo?'双栏':'独立阅读',()=>this.action({type:'layout'}));
    if(data.profiles) button(top,'个人资料',()=>this.action({type:'profiles'}));
    if(data.settings) button(top,'偏好',()=>this.action({type:'settings'})).classList.add('jr-prefs');
    const content = this.content ||= make(main,'div','jr-content');
    for (const child of [...content.children]) {
      if (child !== this.learningSlot) child.remove();
    }
    if (this.learningSlot && this.learningSlot.parentNode !== content) content.append(this.learningSlot);
    const head = make(content,'header','jr-head');
    make(head,'small','jr-date',new Date(data.day+'T12:00:00').toLocaleDateString('zh-CN',{month:'long',day:'numeric',weekday:'long'}));
    make(head,'h1','',state==='quiet'?'今天，慢一点。':(data.greeting || '你好')+(data.name?'，'+data.name:'。'));
    make(head,'p','',q?'有一件事，需要你定下来。':receivedToday?'原任务已经收到你的答复。':'今天还没有新的待答任务。');
    make(head,'span','jr-mascot').ariaHidden='true';
    const card = (label,title,source=record?.run) => {
      const a=make(content,'article','jr-card');
      if (label === '项目进展') a.classList.add('jr-project');
      if (stateChanged && record && a === content.querySelector('.jr-card')) a.classList.add('jr-arrival');
      if (this.mode==='desktop' && source && data.online) {
        const trigger=make(a,'button','jr-feedback-trigger','⋯');
        trigger.type='button';
        trigger.setAttribute('aria-label',label+'卡片选项');
        trigger.dataset.feedbackSource=source;
        const panel=make(a,'div','jr-feedback-panel');
        panel.popover='auto';
        trigger.popoverTargetElement=panel;
        const submit=(reason,text)=>{
          panel.hidePopover();
          return this.action({type:'card-feedback',run:source,reason,text});
        };
        const actions=[
          ['adjust','调整卡片','M15 4l5 5M3 21l5-1 13-13a2 2 0 0 0-5-5L3 16z'],
          ['irrelevant','不感兴趣','M7 3H3v11h4z M7 13l5 8c2 0 3-1 2-5l-.5-2H20a2 2 0 0 0 2-2l-2-8a2 2 0 0 0-2-1H7'],
          ['incorrect','信息有误','M22 12a10 10 0 1 1-20 0 10 10 0 1 1 20 0z M12 7v6 M12 16v.5'],
          ['duplicate','内容重复','M3 11V9a4 4 0 0 1 4-4h13m-4-4 4 4-4 4 M21 13v2a4 4 0 0 1-4 4H4m4-4-4 4 4 4']
        ];
        const position=()=>{
          const box=trigger.getBoundingClientRect(), gap=6, edge=8;
          const below=innerHeight-box.bottom-gap-edge, above=box.top-gap-edge;
          const up=below<panel.scrollHeight && above>below;
          panel.style.maxHeight=Math.max(40,up?above:below)+'px';
          panel.style.left=Math.max(edge,Math.min(box.right-panel.offsetWidth,innerWidth-panel.offsetWidth-edge))+'px';
          panel.style.top=Math.max(edge,up?box.top-gap-panel.offsetHeight:box.bottom+gap)+'px';
        };
        const editor=()=>{
          panel.hidePopover();trigger.focus();
          this.action({type:'edit-card-preference',run:source,text:trigger.getAttribute('aria-label')});
        };
        const populate=()=>{
          panel.replaceChildren();
          for(const [reason,name,path] of actions){
            const row=make(panel,'button','jr-feedback-row');row.type='button';
            const svg=document.createElementNS('http://www.w3.org/2000/svg','svg');
            svg.setAttribute('viewBox','0 0 24 24');svg.setAttribute('aria-hidden','true');
            const line=document.createElementNS(svg.namespaceURI,'path');line.setAttribute('d',path);
            svg.append(line);row.append(svg);
            const text=make(row,'span','',name);
            if(reason==='adjust')make(text,'small','','告诉 tebb 你希望怎么改');
            row.onclick=reason==='adjust'?editor:()=>submit(reason);
          }
        };
        let watching;
        panel.ontoggle=()=>{
          watching?.abort();
          if(!panel.matches(':popover-open'))return;
          populate();position();panel.firstElementChild.focus({preventScroll:true});
          watching=new AbortController();
          window.addEventListener('resize',position,{signal:watching.signal});
          window.addEventListener('scroll',position,{capture:true,signal:watching.signal});
        };
        panel.onkeydown=e=>{
          const rows=[...panel.querySelectorAll('.jr-feedback-row')];
          if(!rows.length || !['ArrowDown','ArrowUp','Home','End'].includes(e.key))return;
          e.preventDefault();
          const i=rows.indexOf(document.activeElement);
          rows[e.key==='Home'?0:e.key==='End'?rows.length-1:(i+(e.key==='ArrowDown'?1:-1)+rows.length)%rows.length].focus();
        };
      }
      make(a,'small','jr-kicker',label);
      make(a,'h2','',title);
      return a;
    };
    if (this.mode !== 'desktop') for (const product of data.agent_cards || []) {
      if (!['comparison','checklist'].includes(product.kind) || !Array.isArray(product.items)) continue;
      const panel = card(product.kind === 'comparison' ? '比较' : '清单',product.title,null);
      panel.dataset.cardId = product.id;
      panel.dataset.revision = String(product.revision);
      make(panel,'p','jr-card-summary',product.summary);
      const rows = make(panel,product.kind === 'comparison' ? 'dl' : 'ul',product.kind === 'comparison' ? 'jr-comparison' : 'jr-checklist');
      for (const item of product.items) {
        if (product.kind === 'comparison') {
          const col = make(rows,'div','');
          make(col,'dt','',item.label); make(col,'dd','',item.detail);
        } else {
          const row = make(rows,'li',''); make(row,'strong','',item.label);
          make(row,'p','',item.detail);
          if (item.status) make(row,'small','',({pending:'待处理',running:'进行中',returned:'工具已返回',success:'已完成',failed:'失败'})[item.status] || item.status);
        }
      }
      const source = product.conversation_title ? `来自「${product.conversation_title}」` : '来自共享对话';
      make(panel,'small','',`${source} · ${product.revision > 1 ? '已更新' : '已保存'}`);
    }

    if (data.notice) make(content,'p','jr-notice',data.notice).setAttribute('role','status');
    const open = () => this.action({type:'source',conversation:record.conversation,run:record.run});
    if(q) {
      this.activeKey = JSON.stringify([q.conversation,q.run,q.version]);
      const key = this.activeKey;
      const draft = this.drafts.get(key) || q.draft || {choice:'', note:''};
      this.drafts.set(key,draft);
      const saveDraft = () => {
        if (this.mode === 'mobile') this.action({type:'draft',conversation:q.conversation,
          run:q.run,version:q.version,choice:draft.choice,note:draft.note});
      };
      const questionEnd = q.prompt.search(/[？?]/);
      const heading = questionEnd < 0 ? q.prompt : q.prompt.slice(0, questionEnd + 1);
      const detail = q.prompt.slice(heading.length).trim();
      const a=card('待答任务',heading);
      if (detail) make(a,'p','jr-context',detail);
      make(a,'time','jr-stamp',stamp(q.asked));
      make(a,'p','jr-context','Windows 上的原任务正在等你的答复。');
      if (q.form && this.mode === 'desktop') {
        const answers = draft.answers ||= {};
        const controls = [];
        for (const field of q.form.questions) {
          const group = make(a,'fieldset','jr-form-field');
          make(group,'legend','',field.question);
          const chips = make(group,'div','jr-choices');
          const custom = make(group,'input','jr-note');
          custom.setAttribute('aria-label',field.question+' · 自定义答复');
          custom.placeholder='自定义答复';
          custom.maxLength=500;
          custom.dataset.question=field.id;
          custom.value=answers[field.id]?.custom || '';
          for (const option of field.options) {
            const chip=button(chips,option.label,()=>{
              answers[field.id]={option_id:option.id};
              custom.value='';
              sync();
            },'choice');
            controls.push(()=>chip.setAttribute('aria-pressed',String(answers[field.id]?.option_id===option.id)));
          }
          if(editingField===field.id && previousKey===key){
            custom.focus({preventScroll:true});
            custom.setSelectionRange(...selection);
          }
          custom.oninput=()=>{answers[field.id]={custom:custom.value};sync();};
        }
        const actions=make(a,'div','jr-actions');
        const send=button(actions,'回复原任务',()=>{
          if(send.disabled)return;
          send.disabled=true;
          Promise.resolve(this.action({type:'form-answer',conversation:q.conversation,run:q.run,version:q.version,answers}))
            .finally(()=>{if(send.isConnected)sync();});
        },'primary');
        function sync(){
          controls.forEach(update=>update());
          send.disabled=!data.online||data.busy||!q.form.questions.every(field=>{
            const value=answers[field.id];
            return value && (value.custom?.trim() || field.options.some(option=>option.id===value.option_id));
          });
        }
        sync();
        button(actions,'查看上下文',open);
      } else {
        const choices=make(a,'div','jr-choices');
        const durations = q.choices || [];
        if (!durations.includes(draft.choice)) draft.choice = '';
        const chips=[];
        for(const value of durations){
          const chip=button(choices,value,()=>{
            draft.choice=draft.choice===value?'':value;
            saveDraft();
            for(const c of chips)c.setAttribute('aria-pressed',String(c.textContent===draft.choice));
            enable();
          }, 'choice');
          chip.setAttribute('aria-pressed',String(draft.choice===value));chips.push(chip);
        }
        const note=make(a,'textarea','jr-note');
        note.placeholder=durations.length?'自行填写，或补充说明…':'填写答复…';
        note.setAttribute('aria-label','自行补充');note.rows=2;note.maxLength=4000;note.value=draft.note;
        const actions=make(a,'div','jr-actions');
        const answer=()=>[draft.choice,draft.note.trim()].filter(Boolean).join('，');
        const send=button(actions,'回复原任务',()=>{
          if (send.disabled) return;
          send.disabled = true;
          Promise.resolve(this.action({type:'answer',conversation:q.conversation,run:q.run,version:q.version,text:answer()}))
            .finally(() => { if (send.isConnected) enable(); });
        } ,'primary');
        function enable(){send.disabled=!data.online || data.busy || !answer() || answer().length>4000}
        note.oninput=()=>{draft.note=note.value;saveDraft();enable()};enable();
        button(actions,'查看上下文',open);
        if(editing && previousKey===key){note.focus({preventScroll:true});note.setSelectionRange(...selection)}
      }
      for(const other of data.questions.slice(1)){
        const pending = button(content,other.prompt,()=>this.action({type:'select',run:other.run,version:other.version}));
        if (this.learningSlot) content.insertBefore(pending,this.learningSlot);
      }
    }
    beforeLearning = false;
    if(!q && record) {
      const a=card(receivedToday?'任务回执':'上次的事',receivedToday?'Windows 收到了你的答复':record.title);
      make(a,'strong','jr-answer',record.answer + (record.truncated ? '…' : ''));
      make(a,'p','jr-context',record.day+'  '+stamp(record.accepted)+' · 原任务已接收');
      button(a,'打开原会话',open);
    }
    if(record && state!=='quiet'){
      const a=card('项目进展',q?'任务走到了确认这一步':'这轮答复如何回到电脑');
      const rail=make(a,'ol','jr-rail');
      for(const [label,time] of [['开始任务',record.created],['发来追问',record.asked],['收到答复',record.accepted]]){
        const item=make(rail,'li',label==='收到答复' && q?'is-pending':'');
        make(item,'b','',label);make(item,'small','',stamp(time)||(label==='收到答复'&&q?'等待中':''));
      }
    }
    if(record){
      const a=card('简报记录',record.title);
      button(a,'查看来源会话 ↗',open);
    }
    for(const section of data.sections || []){
      const a=card('今日手记',section.title,section.key);
      if(!section.rows.length)make(a,'p','jr-context',section.empty || '暂无符合偏好的记录。');
      for(const row of section.rows){
        if(row.conversation)button(a,row.title,()=>this.action({type:'source',conversation:row.conversation,run:row.run ?? row.source}));
        else make(a,'p','jr-context',row.title);
      }
    }
  }
}
globalThis.TodayJournal = TodayJournal;
