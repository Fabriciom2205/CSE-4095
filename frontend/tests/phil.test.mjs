import assert from 'node:assert/strict';
import test from 'node:test';
import {createElement} from 'react';
import {renderToStaticMarkup} from 'react-dom/server';
import Markdown from 'react-markdown';
import remarkGfm from 'remark-gfm';
import remarkMath from 'remark-math';
import rehypeKatex from 'rehype-katex';
import {normalizePhilMarkdown} from '../src/philMarkdown.ts';
import {apiErrorMessage} from '../src/apiError.ts';
import {streamResearch} from '../src/researchStream.ts';
import {safeHttpUrl} from '../src/safeHttpUrl.ts';

test('direct research links require an absolute HTTP or HTTPS URL', () => {
  assert.equal(safeHttpUrl(' HTTPS://www.sec.gov/Archives/ '), 'https://www.sec.gov/Archives/');
  assert.equal(safeHttpUrl('http://example.com'), 'http://example.com/');
  for (const url of [undefined, '/filing', '//www.sec.gov/filing', 'https://', 'javascript:', 'mailto:sec@example.com', 'data:,text']) {
    assert.equal(safeHttpUrl(url), undefined);
  }
});

test('Phil renders Markdown and equations while preserving currency and code', () => {
  const input = [
    '### 10-K', 'Earnings rose from $5 to $10.',
    '',
    '| Item | Result |', '| --- | --- |', '| Growth | **Up** |', '',
    'Inline \\(r = P_1/P_0\\) and $2 + 2$.', '',
    '\\[\\frac{a}{b}\\]', '',
    '$$x^2$$', '',
    '```text', '\\(literal\\) $5', '```', '',
    'Also `\\(inline code\\)`.',
  ].join('\n');
  const html = renderToStaticMarkup(createElement(Markdown, {
    skipHtml: true, remarkPlugins: [remarkGfm, remarkMath], rehypePlugins: [rehypeKatex],
  }, normalizePhilMarkdown(input)));
  assert.match(html, /<h3>10-K<\/h3>\s*<p>Earnings rose from \$5 to \$10\.<\/p>/);
  assert.match(html, /<table>[\s\S]*<strong>Up<\/strong>/);
  assert.equal((html.match(/class="katex-display"/g) ?? []).length, 2);
  assert.equal((html.match(/class="katex"/g) ?? []).length, 4);
  assert.match(html, /\\\(literal\\\) \$5/);
  assert.match(html, /<code>\\\(inline code\\\)<\/code>/);
});

test('structured replay errors name the invalid field and omit the submitted input', () => {
  assert.equal(apiErrorMessage([
    {loc: ['body', 'start'], msg: 'Enter a valid date', input: ''},
    {loc: ['body', 'strategy'], msg: 'Value error, Use unique symbols'},
  ], 'Bad request'), 'Start date: Enter a valid date · Strategy: Use unique symbols');
  assert.equal(apiErrorMessage('Snapshot not found', 'Bad request'), 'Snapshot not found');
  assert.equal(apiErrorMessage([{type: 'unknown'}], 'Bad request'), 'Bad request');
});

test('Phil streams split frames, resumes a session, and sends no selected asset', async ({mock}) => {
  const result = {session_id: 'previous', answer: 'The café grew.', citations: [], data_apis: ['SEC EDGAR']};
  const encoded = new TextEncoder().encode('event: delta\r\ndata: {"text":"The café"}\r\n\r\n' +
    `event: final\r\ndata: ${JSON.stringify(result)}`);
  const split = encoded.indexOf(0xc3) + 1;
  const body = new ReadableStream({
    start(controller) {
      controller.enqueue(encoded.slice(0, split));
      controller.enqueue(encoded.slice(split, split + 6));
      controller.enqueue(encoded.slice(split + 6));
      controller.close();
    },
  });
  mock.method(globalThis, 'fetch', async (url, init) => {
    assert.equal(url, '/api/research');
    assert.deepEqual(JSON.parse(init.body), {question: 'What grew?', session_id: 'previous'});
    assert.equal(init.headers.get('Authorization'), 'Bearer token');
    assert.equal(init.headers.get('Accept'), 'text/event-stream');
    assert.equal(init.headers.get('Content-Type'), 'application/json');
    return new Response(body);
  });
  const deltas = [];
  assert.deepEqual(await streamResearch('token', 'What grew?', 'previous', delta => deltas.push(delta)), result);
  assert.deepEqual(deltas, ['The café']);
});

test('Phil releases its stream and reports a missing final response', async ({mock}) => {
  const response = new Response('event: delta\ndata: {"text":"Partial answer"}\n\n');
  mock.method(globalThis, 'fetch', async () => response);
  await assert.rejects(streamResearch('', 'Question?', undefined, () => {}), /ended before it was complete/);
  assert.equal(response.body.locked, false);
});

test('strategy feedback reuses the research stream with its own session and mode', async ({mock}) => {
  const result = {session_id: 'strategy', answer: 'Compare against buy and hold.', citations: [], data_apis: []};
  mock.method(globalThis, 'fetch', async (url, init) => {
    assert.equal(url, '/api/research');
    assert.deepEqual(JSON.parse(init.body), {question: 'What is the baseline?', session_id: 'strategy', plan_feedback: true});
    return new Response(`event: final\ndata: ${JSON.stringify(result)}\n\n`);
  });
  assert.deepEqual(await streamResearch('', 'What is the baseline?', 'strategy', () => {}, true), result);
});

test('a stalled second transcription can be retried', async () => {
  const {requestTranscript} = await import('../src/philVoice.ts');
  const audio = new Blob(['speech'], {type: 'audio/webm'});
  const first = await requestTranscript(audio, audio.type, async init => {
    assert.equal(init.body, audio);
    return {transcript: 'First question'};
  }, 50);
  assert.equal(first, 'First question');

  let signal;
  await assert.rejects(requestTranscript(audio, audio.type, init => {
    signal = init.signal;
    return new Promise(() => {});
  }, 5), /timed out/i);
  assert.equal(signal.aborted, true);
  assert.equal(await requestTranscript(audio, audio.type, async init => {
    assert.notEqual(init.signal, signal);
    return {transcript: 'Retry'};
  }, 50), 'Retry');
});
