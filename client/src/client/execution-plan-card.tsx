import { useEffect, useLayoutEffect, useRef, useState, type ReactNode } from 'react';
import type { DemoRun } from './chat-prototype-state';
import './execution-plan-card.css';

const PREPARATION_DELAY_MS = 500;

export function ExecutionPlanCard({run, seen, children}: {run: DemoRun; seen: Set<string>; children?: ReactNode}) {
  const steps = run.execution_steps;
  const routing = !run.parent && run.kind === 'route' && ['pending','queued','waiting','running'].includes(run.state);
  const remaining = () => Math.max(0, (run.created ?? 0) * 1000 + PREPARATION_DELAY_MS - Date.now());
  const [delayPassed, setDelayPassed] = useState(() => remaining() === 0);
  useEffect(() => {
    if (!routing || delayPassed) return;
    const timer = window.setTimeout(() => setDelayPassed(true), remaining());
    return () => window.clearTimeout(timer);
  }, [routing, delayPassed, run.created]);
  const visible = !!steps?.length || (routing && delayPassed);
  const panel = useRef<HTMLElement>(null);
  useLayoutEffect(() => {
    if (!visible || seen.has(run.id)) return;
    seen.add(run.id);
    panel.current?.setAttribute('data-enter', '');
  }, [visible, run.id, seen]);
  if (!visible) return null;
  return <section ref={panel} className="cp-execution-plan" aria-label={steps?.length ? '执行清单' : '准备中'}>
    <strong aria-live="polite">{steps?.length ? '执行清单' : run.require_execution ? '已受理，正在准备执行清单' : '已收到，正在确认如何处理'}</strong>
    {!!steps?.length && <><ol>{steps.map((step,index)=><li key={index}>
      <strong>{step.action}</strong> · {step.outcome}
      {step.effect !== 'read' && <small>（{{write:'写入文档或数据',schedule:'写入安排',send:'对外发送'}[step.effect]}）</small>}
      {step.revisions?.map(change=><p key={change.version}>修订 {change.version} · {change.note}</p>)}
      {step.calls?.map(call=><small key={call.task+':'+call.call_id}> · {call.tool}（{{running:'进行中',returned:'已返回',failed:'失败'}[call.state]}）</small>)}
    </li>)}</ol>
    {run.updates.length > 0 && <div><strong>用户修订</strong><ol>{run.updates.map((update,index)=>
      <li key={index}>{update}（{index < run.applied ? '已接收处理' : '等待应用'}）</li>)}</ol></div>}
    {children}</>}
  </section>;
}
