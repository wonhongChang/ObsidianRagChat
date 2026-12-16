export async function* streamSSE(
  url: string,
  body: object,
): AsyncGenerator<{ type: string; [key: string]: unknown }> {
  const res = await fetch(url, {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify(body),
  });

  if (!res.ok) {
    throw new Error(`HTTP ${res.status}: ${await res.text()}`);
  }
  if (!res.body) {
    throw new Error('Streaming not supported in this browser');
  }

  const reader = res.body.getReader();
  const decoder = new TextDecoder('utf-8', { fatal: true });
  let buf = '';

  try {
    while (true) {
      const { done, value } = await reader.read();
      if (done) break;
      buf += decoder.decode(value, { stream: true });
      const frames = buf.split(/\r?\n\r?\n/);
      buf = frames.pop()!;
      for (const frame of frames) {
        // The API sends one JSON object per event. Losing even one delta changes the answer.
        const lines = frame.split(/\r?\n/).filter(line => line && !line.startsWith(':'));
        if (!lines.length) continue;
        if (lines.some(line => !line.startsWith('data:'))) throw new Error('Invalid SSE frame');
        yield JSON.parse(lines.map(line => line.slice(5)).join('\n'));
      }
    }
    if ((buf + decoder.decode()).trim()) throw new Error('Incomplete SSE frame');
  } finally {
    await reader.cancel().catch(() => {});
    reader.releaseLock();
  }
}
