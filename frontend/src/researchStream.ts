import {requestResponse} from './apiClient.ts';
import {apiErrorMessage} from './apiError.ts';

export type Citation = {source: string; headline?: string; url?: string; accession?: string; as_of?: string};
type VisualCell = {
  value: string | null;
  derived: boolean;
  sources: {accession: string; filed_at: string; url: string; role: string}[];
};
export type ResearchVisual = {
  kind: 'table' | 'bar' | 'line';
  symbol: string;
  statement: string;
  title: string;
  unit: string;
  columns: {key: string; label: string}[];
  rows: {period_end: string; period: string; cells: Record<string, VisualCell>}[];
};

type ResearchAnswer = {
  session_id: string;
  answer: string;
  citations: Citation[];
  visuals?: ResearchVisual[];
  data_apis: string[];
};

function parseFrame(frame: string) {
  const lines = frame.split(/\r\n|\n/);
  const kind = lines.find(line => line.startsWith('event:'))?.slice(6).trim();
  const payload = lines.filter(line => line.startsWith('data:')).map(line => line.slice(5).trimStart()).join('\n');
  return kind && payload ? {kind, data: JSON.parse(payload)} : null;
}

export async function streamResearch(
  token: string,
  question: string,
  sessionId: string | undefined,
  onDelta: (text: string) => void,
  planFeedback = false,
): Promise<ResearchAnswer> {
  const response = await requestResponse('/research', token, {
    method: 'POST',
    headers: {Accept: 'text/event-stream'},
    body: JSON.stringify({question, session_id: sessionId, ...(planFeedback && {plan_feedback: true})}),
  });
  if (!response.body) throw new Error('Phil stream is unavailable in this browser');
  const reader = response.body.getReader();
  const decoder = new TextDecoder();
  let buffer = '';

  function consume(frame: string): ResearchAnswer | undefined {
    const event = parseFrame(frame);
    if (event?.kind === 'delta') onDelta(event.data.text ?? '');
    if (event?.kind === 'final') return event.data;
    if (event?.kind === 'error') {
      throw new Error(apiErrorMessage(event.data.detail, 'Phil could not complete that request'));
    }
  }

  try {
    for (;;) {
      const {value, done} = await reader.read();
      buffer += decoder.decode(value, {stream: !done});
      const frames = buffer.split(/\r?\n\r?\n/);
      buffer = frames.pop() ?? '';
      if (done && buffer.trim()) frames.push(buffer);
      for (const frame of frames) {
        const answer = consume(frame);
        if (answer) return answer;
      }
      if (done) throw new Error('Phil’s response ended before it was complete');
    }
  } finally {
    await reader.cancel().catch(() => {});
    reader.releaseLock();
  }
}
