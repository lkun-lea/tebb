import { useState, type FormEvent } from 'react';

export function LearningPlanForm({
  busy,
  save,
}: {
  busy: boolean;
  save: (definition: Record<string, unknown>) => Promise<boolean | undefined>;
}) {
  const [open, setOpen] = useState(false),
    [count, setCount] = useState(1);
  async function submit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    const data = new FormData(event.currentTarget);
    const value = (name: string) => String(data.get(name) || '').trim();
    const nodes = Array.from({ length: count }, (_, i) => {
      const at = (key: string) => value(i + '-' + key);
      const question = (key: string) => {
        const correct = at(key + '-correct');
        const choices = [correct, at(key + '-other')].sort((a,b)=>a.localeCompare(b,'zh-CN'));
        return {
          id: key,
          prompt: at(key),
          choices,
          answer: choices.indexOf(correct),
          hint: at('hint'),
          mastery: at('mastery'),
        };
      };
      return {
        id: 'node-' + i,
        title: at('title'),
        sources: [{ id: 'source-' + i, title: at('source'), url: at('url') }],
        question: question('challenge'),
        review: question('review'),
      };
    });
    if (await save({ title: value('title'), nodes })) {
      setOpen(false);
      setCount(1);
    }
  }
  return (
    <div>
      <button type="button" disabled={busy} aria-expanded={open} onClick={() => setOpen(!open)}>
        {open ? '收起新计划' : '自定义学习计划'}
      </button>
      {open && (
        <form className="lc-author" onSubmit={(e) => void submit(e)}>
          <label>
            计划名称
            <input name="title" required maxLength={600} />
          </label>
          {Array.from({ length: count }, (_, i) => (
            <fieldset key={i}>
              <legend>第 {i + 1} 节</legend>
              {[
                ['title', '节点名称'],
                ['source', '固定资料名称'],
                ['url', '资料 HTTPS 地址'],
                ['challenge', '关卡题目'],
                ['challenge-correct', '正确选项'],
                ['challenge-other', '另一选项'],
                ['review', '复习题目'],
                ['review-correct', '复习正确选项'],
                ['review-other', '复习另一选项'],
                ['hint', '答错时的提示'],
                ['mastery', '通过后记录的掌握点'],
              ].map(([key, label]) => (
                <label key={key}>
                  {label}
                  <input
                    name={i + '-' + key}
                    type={key === 'url' ? 'url' : 'text'}
                    pattern={key === 'url' ? 'https://.+' : undefined}
                    required
                    maxLength={key === 'url' ? 2048 : 600}
                  />
                </label>
              ))}
            </fieldset>
          ))}
          <button type="button" disabled={count >= 40 || busy} onClick={() => setCount(count + 1)}>
            添加节点
          </button>
          <button disabled={busy}>创建计划</button>
        </form>
      )}
    </div>
  );
}
