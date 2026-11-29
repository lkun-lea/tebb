const {
  test,
  assert,
  React,
  create,
  act,
  loader,
  text,
  button,
} = require('./component-fixture.cjs');
test('study answers belong to the selected plan; viewing sources does not submit, corrections preserve the answer history', async () => {
  global.window = { setTimeout: () => 1 };
  global.crypto = require('node:crypto').webcrypto;
  const q = { id: 'first', prompt: '何时合并？', choices: ['7 秒', '10 秒'], branches: [3, 7] };
  const node = {
    id: 'cpu',
    title: 'CPU 并行',
    question: q,
    review: { ...q, id: 'review' },
    sources: [{ id: 'mit', url: 'https://ocw.mit.edu/', title: '固定资料' }],
  };
  const plan = {
    id: 'p',
    title: '计划',
    conversation: 'chat',
    version: 1,
    nodes: [node],
    attempts: [],
    deferred: {},
  };
  const board = {
    conversation: 'chat',
    day: '2026-11-29',
    conversations: [{ id: 'chat', title: '当前会话' }],
    plans: [],
  };
  const writes = [];
  const load = loader({
    './api': {
      rpc: async (_, method, args) => {
        if (method === 'learning_workspace') {
          assert.deepEqual(args, {});
          return structuredClone(board);
        }
        const a = args.payload;
        assert.equal(a.conversation, undefined);
        assert(a.operation_id);
        writes.push(a);
        if (a.type === 'create') board.plans = [plan];
        else {
          assert.equal(a.plan, 'p');
          assert.equal(a.version, plan.version++);
          if (a.type === 'correct')
            Object.assign(
              plan.attempts.find((item) => item.id === a.attempt),
              { passed: a.passed, correction: a.correction },
            );
          if (a.type === 'remove')
            plan.attempts = plan.attempts.filter((item) => item.id !== a.attempt);
          if (a.type === 'answer')
            plan.attempts.push({
              id: a.operation_id,
              node: 'cpu',
              question: a.question,
              date: board.day,
              choice: a.choice,
              passed: a.choice === 0,
              feedback: a.choice === 0 ? '掌握同步点' : '两支同时运行',
              source_ids: ['mit'],
            });
        }
        return structuredClone(board);
      },
    },
  });
  const card = (theme, chat) =>
    React.createElement(
      'div',
      { 'data-theme': theme, 'data-selected-chat': chat },
      React.createElement(load('learning-challenge').LearningChallenge, {
        info: { token: 't', port: 1 },
      }),
    );
  let view;
  await act(async () => {
    view = create(card('light', 'chat-one'));
  });
  const click = async (label) => {
    const b = button(view, label);
    assert(b, label);
    await act(async () => b.props.onClick());
  };
  assert.equal(view.toJSON().children, null);
  board.plans = [plan]; // Product data arrived from the conversation.
  await act(async () => { view.unmount(); });
  await act(async () => { view = create(card('light', 'chat-one')); });
  assert(!button(view, '学习路线'));
  await click('开始挑战');
  await click('看资料');
  assert.equal(writes.length, 0);
  assert.equal(view.root.findByType('a').props.href, node.sources[0].url);
  await click('10 秒');
  assert(text(view.toJSON()).includes('! 待巩固'));
  await act(async () => view.update(card('dark', 'chat-two')));
  assert(text(view.toJSON()).includes('! 待巩固'));
  assert.equal(writes.length, 1);
  await act(async () => view.update(card('light', 'chat-three')));
  assert.equal(view.root.findByType('a').props.href, node.sources[0].url);
  await click('7 秒');
  assert(button(view, '7 秒').props.disabled);
  await click('进展分析');
  assert(text(view.toJSON()).includes('50%'));
  await click('学习记忆');
  assert.equal(view.root.findAllByType('button').filter((x) => text(x) === '纠正依据').length, 2);
  await click('纠正依据');
  const input = view.root.findByProps({ 'aria-label': '纠正说明' });
  await act(async () => input.props.onChange({ target: { value: '已复核题意' } }));
  await click('保存纠正');
  assert(text(view.toJSON()).includes('已复核题意'));
  await click('移除记录');
  await click('取消');
  assert.equal(plan.attempts.length, 2);
  await click('移除记录');
  await click('确认移除');
  assert.equal(plan.attempts.length, 1);
  await click('进展分析');
  assert(text(view.toJSON()).includes('0%'));
  await act(async () => view.unmount());
});
