import assert from 'node:assert/strict';
import { after, beforeEach, test } from 'node:test';
import { createServer } from 'vite';

// Load the real TypeScript store without starting an HTTP listener.
const vite = await createServer({
  configFile: false, envDir: false,
  server: { middlewareMode: true, hmr: false, watch: null },
  optimizeDeps: { noDiscovery: true },
});
after(() => vite.close());
const { useChatStore } = await vite.ssrLoadModule('/src/hooks/useChat.ts');
const chat = useChatStore.getState;
beforeEach(() => chat().clearMessages());

const send = query => chat().sendMessage(query, { topK: 5, responseLanguage: 'ko', ignoreTokenLimit: false });
const frame = event => 'data: ' + JSON.stringify(event) + '\n\n';
const token = content => frame({ type: 'token', content });
const sources = [{ filename: '시각.md', text: '출발 9시', tags: ['기록'], score: 1 }];
const refs = frame({ type: 'sources', sources });
const answer = '출발 9시 [1]';
const body = token('출발 ') + token('9시 [1]');
const done = frame({ type: 'done', answer });
const cached = token(answer) + refs + frame({ type: 'done', cached: true });

test('split UTF-8, CRLF, keepalive, cache hit and history all preserve the final answer', async t => {
  const bytes = new TextEncoder().encode((': ping\n\n' + body + refs + done).replaceAll('\n', '\r\n'));
  const stream = new ReadableStream({
    start(controller) {
      for (const byte of bytes) controller.enqueue(Uint8Array.of(byte));
      controller.close();
    },
  });
  const fetch = t.mock.method(globalThis, 'fetch', async () => new Response(cached));
  fetch.mock.mockImplementationOnce(async () => new Response(stream));
  await send('질문');
  await send('후속');
  assert.deepEqual(JSON.parse(fetch.mock.calls[1].arguments[1].body).history, [
    { role: 'user', content: '질문' }, { role: 'assistant', content: answer },
  ]);
  for (const message of chat().messages.filter(m => m.role === 'assistant')) {
    assert.equal(message.content, answer);
    assert.equal(message.streaming, false);
    assert.deepEqual(message.sources, sources);
  }
  assert.equal(chat().messages.at(-1).cached, true);
});

for (const [name, stream] of Object.entries({
  'dropped JSON': body + 'data: {bad\n\n' + refs + done,
  'invalid token': token(null) + body + refs + done,
  'wrong final answer': token('출발') + refs + done,
  'missing sources': body + done,
  'bad source': body + frame({ type: 'sources', sources: [{ filename: 'x', tags: 'bad' }] }) + done,
  'missing done': body + refs,
  'unterminated done': body + refs + done.trimEnd(),
  'duplicate done': body + refs + done + done,
  'token after done': body + refs + done + token('more'),
  'empty answer': refs + frame({ type: 'done', answer: '' }),
  'server error': body + frame({ type: 'error' }),
})) {
  test(name + ': remove failed pair from history, keep earlier turns', async t => {
    const fetch = t.mock.method(globalThis, 'fetch', async () => new Response(cached));
    fetch.mock.mockImplementationOnce(async () => new Response(stream), 1);
    await send('first');
    await send('broken');
    const failed = chat().messages.at(-1);
    assert.equal(failed.error, true);
    assert.equal(failed.content, '');
    assert.equal(failed.sources, undefined);
    assert.equal(chat().isStreaming, false);
    await send('retry');
    assert.deepEqual(JSON.parse(fetch.mock.calls[2].arguments[1].body).history, [
      { role: 'user', content: 'first' }, { role: 'assistant', content: answer },
    ]);
  });
}

test('stop an open response immediately on bad data', async t => {
  let cancelled = false;
  const stream = new ReadableStream({
    start(controller) { controller.enqueue(new TextEncoder().encode(body + 'data: {bad\n\n')); },
    cancel() { cancelled = true; },
  });
  t.mock.method(globalThis, 'fetch', async () => new Response(stream));
  await send('test');
  assert.equal(cancelled, true);
  assert.equal(chat().messages.at(-1).error, true);
});

test('ordinary deltas remain live but a disconnect after done is not a success', async t => {
  let controller;
  const stream = new ReadableStream({
    start(c) {
      controller = c;
      c.enqueue(new TextEncoder().encode(body + refs + done));
    },
  });
  t.mock.method(globalThis, 'fetch', async () => new Response(stream));
  const pending = send('test');
  await new Promise(resolve => setImmediate(resolve));
  assert.equal(chat().messages.at(-1).content, answer);
  assert.equal(chat().messages.at(-1).streaming, true);
  controller.error(new Error('Connection lost'));
  await pending;
  assert.equal(chat().messages.at(-1).error, true);
  assert.equal(chat().messages.at(-1).content, '');
  assert.equal(chat().isStreaming, false);
});
