import { invoke, isTauri } from '@tauri-apps/api/core';
import { LearningPlanForm } from './learning-plan-form';
import { useEffect, useRef, useState } from 'react';
import { rpc, type BackendInfo } from './api';
import type { ReactNode } from 'react';
import './learning-challenge.css';

type Question = { id: string; prompt: string; choices: string[]; branches?: number[] };
type Node = {
  id: string;
  title: string;
  sources: { id: string; title: string; url: string }[];
  question: Question;
  review: Question;
};
type Attempt = {
  id: string;
  node: string;
  question: string;
  date: string;
  choice: number;
  passed: boolean;
  feedback: string;
  source_ids: string[];
  correction?: string;
  original_passed?: boolean;
};
type Plan = {
  source_title?: string;
  id: string;
  title: string;
  version: number;
  nodes: Node[];
  attempts: Attempt[];
  deferred: Record<string, string>;
};
type Board = {
  day: string;
  plans: Plan[];
};
type Page = '今日' | '挑战总览' | '学习路线' | '学习记忆' | '进展分析' | '试答';
const shift = (day: string, n: number) =>
  new Date(Date.parse(day + 'T00:00:00Z') + 86400000 * n).toISOString().slice(0, 10);

function LearningSource({ href, children }: { href: string; children: ReactNode }) {
  const [error, setError] = useState('');
  return (
    <>
      <a
        href={href}
        target="_blank"
        rel="noopener noreferrer"
        onClick={(event) => {
          if (!isTauri()) return;
          event.preventDefault();
          setError('');
          void invoke('open_link', { url: href }).catch((reason) => setError(String(reason)));
        }}
      >
        {children}
      </a>
      {error && <small role="alert">{error}</small>}
    </>
  );
}

export function LearningChallenge({
  info,
  memory = false,
  evidenceId = '',
}: {
  info: BackendInfo;
  memory?: boolean;
  evidenceId?: string;
}) {
  const [creating, setCreating] = useState(false);
  const [board, setBoard] = useState<Board>(),
    [planId, setPlan] = useState(''),
    [nodeId, setNode] = useState('');
  const [page, setPage] = useState<Page>(memory ? '学习记忆' : '今日'),
    [review, setReview] = useState(false),
    [refs, setRefs] = useState(false);
  const [error, setError] = useState(''),
    [busy, setBusy] = useState(false),
    [dayPick, setDayPick] = useState(''),
    [edit, setEdit] = useState(''),
    [note, setNote] = useState(''),
    [passed, setPassed] = useState(false),
    [remove, setRemove] = useState('');
  const revision = useRef(0),
    lock = useRef(false),
    epoch = useRef(0),
    retry = useRef({ signature: '', id: '' });
  useEffect(() => {
    const current = ++epoch.current;
    let timer: number;
    setBoard(undefined);
    setError('');
    setPlan(evidenceId.split(':')[1] || '');
    setNode('');
    setEdit('');
    setRemove('');
    async function load() {
      const before = revision.current;
      try {
        const value = await rpc<Board>(info, 'learning_workspace', {});
        if (current === epoch.current && revision.current === before && !lock.current) {
          setBoard(value);
          setError('');
        }
      } catch (e) {
        if (current === epoch.current) setError(String(e));
      }
      if (current === epoch.current) timer = window.setTimeout(load, 5000);
    }
    void load();
    return () => {
      epoch.current++;
      clearTimeout(timer);
    };
  }, [info.port, info.token, evidenceId]);
  const targetAttempt = evidenceId.split(':')[2];
  const targetRef = useRef<HTMLElement | null>(null);
  const loaded = !!board;
  useEffect(() => {
    if (loaded && targetAttempt) targetRef.current?.scrollIntoView?.({ block: 'nearest' });
  }, [loaded, targetAttempt]);
  const plan =
    board?.plans.find((p) => p.id === planId) ||
    board?.plans.find((p) =>
      p.nodes.some(
        (n) =>
          p.deferred[n.id] !== board.day &&
          !p.attempts.some((a) => a.node === n.id && a.question === n.question.id && a.passed),
      ),
    ) ||
    board?.plans[0];
  const attempts = plan?.attempts || [],
    mastered = new Set(attempts.filter((a) => a.passed).map((a) => a.node));
  const passedChallenge = (n: Node) =>
    attempts.some((a) => a.node === n.id && a.question === n.question.id && a.passed);
  const today = board?.day || '',
    node =
      plan?.nodes.find((n) => n.id === nodeId) ||
      plan?.nodes.find((n) => !passedChallenge(n) && plan.deferred[n.id] !== today) ||
      plan?.nodes[0];
  const q = review ? node?.review : node?.question;
  async function act(type: string, fields: Record<string, unknown> = {}) {
    if (lock.current || !board) return;
    const current = epoch.current;
    lock.current = true;
    revision.current++;
    setBusy(true);
    setError('');
    const payload = {
      type,
      ...(type !== 'create' && plan ? { plan: plan.id, version: plan.version } : {}),
      ...fields,
    };
    const signature = JSON.stringify(payload);
    if (signature !== retry.current.signature)
      retry.current = { signature, id: crypto.randomUUID() };
    try {
      const next = await rpc<Board>(info, 'learning_action', {
        payload: { ...payload, operation_id: retry.current.id },
      });
      if (current === epoch.current) {
        setBoard((prev) => ({ ...prev, ...next }));
        if (type === 'create') {
          setPlan(next.plans.at(-1)?.id || '');
          setNode('');
          setCreating(false);
          setPage('今日');
        }
        setEdit('');
        setRemove('');
        retry.current.signature = '';
        return true;
      }
    } catch (e) {
      if (current === epoch.current) setError(String(e));
    } finally {
      lock.current = false;
      setBusy(false);
    }
  }
  function go(n: Node, r: boolean) {
    if (plan) setPlan(plan.id);
    setNode(n.id);
    setReview(r);
    setRefs(false);
    setPage('试答');
  }
  const nToday = attempts.filter((a) => a.date === today);
  const matching = attempts.filter(
    (a) => a.node === node?.id && a.question === q?.id && (!review || a.date === today),
  );
  const last = matching.find((a) => a.passed) || matching.at(-1);
  const days = new Set(attempts.map((a) => a.date));
  let streak = 0;
  if (today)
    for (let d = days.has(today) ? today : shift(today, -1); days.has(d); d = shift(d, -1))
      streak++;
  const firstPass = new Map<string, string>();
  for (const a of attempts)
    if (a.passed && (!firstPass.has(a.node) || a.date < firstPass.get(a.node)!))
      firstPass.set(a.node, a.date);
  const grouped = new Map<string, { a: Attempt; count: number }>();
  for (const a of attempts) {
    const k = JSON.stringify([a.date, a.node, a.question]);
    grouped.set(k, { a, count: 1 + (grouped.get(k)?.count || 0) });
  }
  const due = plan?.nodes.find(
    (n) =>
      passedChallenge(n) &&
      !nToday.some((a) => a.node === n.id && a.question === n.review.id && a.passed) &&
      plan.deferred[n.id] !== today,
  );
  const active = plan?.nodes.find((n) => !passedChallenge(n) && plan.deferred[n.id] !== today);
  const labels: Page[] = ['挑战总览', '学习路线', '学习记忆', '进展分析'];
  return (
    <section
      className="lc"
      data-view={!plan ? 'empty' : page === '今日' ? 'today' : 'details'}
      aria-label="学习挑战"
    >
      {page !== '今日' && plan && (
        <header>
          <b>{page}</b>
          <button onClick={() => setPage('今日')}>返回今日</button>
          {board && board.plans.length > 1 && (
            <select
              aria-label="学习计划"
              value={plan?.id}
              onChange={(e) => {
                setPlan(e.target.value);
                setNode('');
                setPage(memory ? '学习记忆' : '挑战总览');
              }}
            >
              {board.plans.map((p) => (
                <option key={p.id} value={p.id}>
                  {p.title}
                </option>
              ))}
            </select>
          )}
        </header>
      )}
      {error && <p role="alert">{error}</p>}
      {!board && !error && <p>正在读取学习计划…</p>}
      {board && !plan && (
        <>
          <b className="lc-category">学习挑战</b>
          <p>建立学习计划后，今日在这里出题。</p>
          {!creating && (
            <button className="lc-primary" onClick={() => setCreating(true)}>
              建立学习计划
            </button>
          )}
          {creating && (
            <button disabled={busy} onClick={() => void act('create', { template: 'ai-infra' })}>
              创建 AI-Infra 学习计划
            </button>
          )}
        </>
      )}
      {board && ((!plan && creating) || page === '学习路线') && (
        <LearningPlanForm busy={busy} save={(definition) => act('create', { definition })} />
      )}
      {board && plan && node && (
        <>
          {page === '今日' && (
            <article className="lc-today-card">
              <small className="lc-category">学习挑战 · {plan.title}</small>
              <h3 className="lc-question">
                {active?.question.prompt || due?.review.prompt || '今日学习已安排妥当'}
              </h3>
              <p className="lc-summary">
                {active?.title || due?.title || plan.title} · 已掌握 {mastered.size} /{' '}
                {plan.nodes.length} 节
              </p>
              <div className="lc-actions">
                {active && (
                  <button className="lc-primary" onClick={() => go(active, false)}>
                    开始挑战
                  </button>
                )}
                {due && (
                  <button
                    className={active ? 'lc-review' : 'lc-primary'}
                    onClick={() => go(due, true)}
                  >
                    记忆复习
                  </button>
                )}
                {!due && <small>暂无待复习</small>}
                <button className="lc-details" onClick={() => setPage('挑战总览')}>
                  学习详情 →
                </button>
              </div>
            </article>
          )}
          {page !== '今日' && (
            <nav>
              {labels.map((t) => (
                <button key={t} aria-pressed={page === t} onClick={() => setPage(t)}>
                  {t}
                </button>
              ))}
            </nav>
          )}
          {page !== '今日' && <small>{plan.title}{plan.source_title && ' · 来源：'+plan.source_title}</small>}
          {page === '挑战总览' && (
            <div className="lc-grid">
              <div className="lc-panel">
                <div className="lc-week">
                  {Array.from({ length: 7 }, (_, i) => {
                    const date = shift(today, i - new Date(today + 'T00:00:00Z').getUTCDay());
                    return (
                      <span key={date} aria-current={date === today ? 'date' : undefined}>
                        周{'日一二三四五六'[i]}
                        <b>{date === today ? '今' : date.slice(-2)}</b>
                      </span>
                    );
                  })}
                </div>
                <button
                  className="lc-tile"
                  disabled={!active}
                  onClick={() => active && go(active, false)}
                >
                  <small>◇ 每日挑战</small>
                  <b>{active?.title || '当日关卡已处理'}</b>
                </button>
                <button
                  className="lc-tile recall"
                  disabled={!due}
                  onClick={() => due && go(due, true)}
                >
                  <small>↻ 记忆复习</small>
                  <b>{due?.title || '暂无待复习关卡'}</b>
                </button>
                <button className="lc-wide" onClick={() => setPage('进展分析')}>
                  进展分析 →
                </button>
              </div>
              <div className="lc-panel">
                <div className="lc-stats">
                  <span>
                    连续提交<b>{streak} 天</b>
                  </span>
                  <span>
                    本月掌握
                    <b>
                      {
                        [...firstPass.values()].filter((d) => d.startsWith(today.slice(0, 7)))
                          .length
                      }{' '}
                      项
                    </b>
                  </span>
                  <span>
                    当日进度<b>{nToday.some((a) => a.passed) ? 1 : 0} / 1</b>
                  </span>
                </div>
                <b>近 12 周提交</b>
                <div className="lc-heat">
                  {Array.from({ length: 84 }, (_, i) => {
                    const date = shift(today, i - 83),
                      n = attempts.filter((a) => a.date === date).length;
                    return (
                      <button
                        key={date}
                        aria-label={date + ' · ' + n + ' 次提交'}
                        data-level={Math.min(3, n)}
                        onClick={() => setDayPick(date)}
                      />
                    );
                  })}
                </div>
                <small>
                  {dayPick || today} ·{' '}
                  {attempts.filter((a) => a.date === (dayPick || today)).length} 次提交
                </small>
              </div>
            </div>
          )}
          {page === '学习路线' &&
            plan.nodes.map((n, i) => (
              <section key={n.id}>
                <strong>
                  {i + 1}. {n.title}
                </strong>
                <p>
                  {n.sources.map((s) => (
                    <LearningSource key={s.id} href={s.url}>
                      {s.title} ↗{' '}
                    </LearningSource>
                  ))}
                </p>
                <button onClick={() => go(n, passedChallenge(n))}>
                  {passedChallenge(n) ? '回关复习' : '先试答'}
                </button>
              </section>
            ))}
          {page === '试答' && q && (
            <section>
              <small>
                {review ? '记忆复习' : '每日挑战'} · {node.title}
              </small>
              <h3>{q.prompt}</h3>
              {q.branches?.length === 2 && (
                <div className="lc-graph" aria-label="两支并行后汇合">
                  开始{' '}
                  <svg role="img" aria-label="分支并行后汇合" viewBox="0 0 300 80">
                    <path d="M5 40 H24 L48 16 H220 L244 40 H277 M24 40 L48 64 H220 L244 40 M270 34 L278 40 L270 46" />
                    <rect x="80" y="2" width="100" height="28" rx="6" />
                    <rect x="80" y="50" width="100" height="28" rx="6" />
                    <text x="130" y="21">
                      A　{q.branches[0]} 秒
                    </text>
                    <text x="130" y="69">
                      B　{q.branches[1]} 秒
                    </text>
                  </svg>{' '}
                  合并
                </div>
              )}
              {q.choices.map((c, i) => (
                <button
                  key={i}
                  disabled={busy || !!last?.passed}
                  onClick={() => void act('answer', { node: node.id, question: q.id, choice: i })}
                >
                  {c}
                </button>
              ))}
              {last && (
                <p role="status" data-pass={last.passed}>
                  {last.passed ? '✓ 已通过' : '! 待巩固'} · {last.correction || last.feedback}
                </p>
              )}
              <button onClick={() => setRefs(!refs)}>看资料</button>
              <button
                disabled={busy}
                onClick={async () => {
                  if (await act('defer', { node: node.id })) setPage('挑战总览');
                }}
              >
                改天学
              </button>
              {refs &&
                node.sources.map((s) => (
                  <p key={s.id}>
                    <LearningSource href={s.url}>{s.title} ↗</LearningSource>
                  </p>
                ))}
            </section>
          )}
          {page === '进展分析' && (
            <div className="lc-grid">
              <div className="lc-panel">
                <h3>提交记录</h3>
                <table>
                  <thead>
                    <tr>
                      {['日期', '题目', '最近结果', '次数'].map((t) => (
                        <th key={t}>{t}</th>
                      ))}
                    </tr>
                  </thead>
                  <tbody>
                    {[...grouped.values()].reverse().map(({ a, count }) => {
                      const n = plan.nodes.find((n) => n.id === a.node);
                      return (
                        <tr key={a.id}>
                          <td>{a.date.slice(5)}</td>
                          <td>
                            {n?.title}
                            <small>
                              {n?.review.id === a.question ? n.review.prompt : n?.question.prompt}
                            </small>
                          </td>
                          <td data-pass={a.passed}>{a.passed ? '✓ 通过' : '! 待巩固'}</td>
                          <td>{count}</td>
                        </tr>
                      );
                    })}
                  </tbody>
                </table>
                {!attempts.length && <p>尚无提交。</p>}
              </div>
              <aside className="lc-panel">
                <div className="lc-stats">
                  <span>
                    已掌握<b>{mastered.size} 项</b>
                  </span>
                  <span>
                    提交<b>{attempts.length} 次</b>
                  </span>
                  <span>
                    通过占比
                    <b>
                      {attempts.length
                        ? Math.round(
                            (100 * attempts.filter((a) => a.passed).length) / attempts.length,
                          ) + '%'
                        : '—'}
                    </b>
                  </span>
                </div>
                <h3>知识点分布</h3>
                {plan.nodes.map((n) => {
                  const count = attempts.filter((a) => a.node === n.id).length;
                  return (
                    <div key={n.id}>
                      {n.title} · {count} 次
                      <progress
                        aria-label={n.title + '提交次数'}
                        max={attempts.length || 1}
                        value={count}
                      />
                    </div>
                  );
                })}
              </aside>
            </div>
          )}
          {page === '学习记忆' && (
            <>
              {!attempts.length && <p>提交答案后，这里会显示作答依据。</p>}
              {[...attempts].reverse().map((a) => {
                const n = plan.nodes.find((v) => v.id === a.node);
                const question = n?.review.id === a.question ? n.review : n?.question;
                return (
                  <section key={a.id} ref={a.id === targetAttempt ? targetRef : undefined}>
                    <b>
                      {n?.title} · {a.passed ? '已通过' : '待巩固'}
                    </b>
                    <small>{a.date}</small>
                    <p>
                      {question?.prompt}　作答：{question?.choices[a.choice]}
                    </p>
                    <p>{a.correction ? '用户更正：'+a.correction : a.feedback}</p>
                    {a.correction && <small>原作答{(a.original_passed ?? a.passed) ? '通过' : '待巩固'} · {a.feedback}</small>}
                    {n?.sources
                      .filter((s) => a.source_ids.includes(s.id))
                      .map((s) => (
                        <LearningSource key={s.id} href={s.url}>
                          {s.title} ↗{' '}
                        </LearningSource>
                      ))}
                    <div>
                      <button
                        onClick={() => {
                          setEdit(a.id);
                          setRemove('');
                          setPassed(a.passed);
                          setNote(a.correction || '');
                        }}
                      >
                        纠正依据
                      </button>
                      <button
                        onClick={() => {
                          setRemove(a.id);
                          setEdit('');
                        }}
                      >
                        移除记录
                      </button>
                    </div>
                    {edit === a.id && (
                      <>
                        <input
                          aria-label="纠正说明"
                          value={note}
                          onChange={(e) => setNote(e.target.value)}
                        />
                        <label>
                          <input
                            type="checkbox"
                            checked={passed}
                            onChange={(e) => setPassed(e.target.checked)}
                          />
                          已掌握
                        </label>
                        <button
                          disabled={busy || !note.trim()}
                          onClick={() =>
                            void act('correct', { attempt: a.id, correction: note, passed })
                          }
                        >
                          保存纠正
                        </button>
                        <button onClick={() => setEdit('')}>取消</button>
                      </>
                    )}
                    {remove === a.id && (
                      <>
                        <p>移除此条作答依据，重新计算进度。</p>
                        <button
                          disabled={busy}
                          onClick={() => void act('remove', { attempt: a.id })}
                        >
                          确认移除
                        </button>
                        <button onClick={() => setRemove('')}>取消</button>
                      </>
                    )}
                  </section>
                );
              })}
            </>
          )}
        </>
      )}
    </section>
  );
}
