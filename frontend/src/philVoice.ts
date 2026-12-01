export async function requestTranscript(
  audio: Blob,
  mime: string,
  send: (init: RequestInit) => Promise<{transcript: string}>,
  timeoutMs = 35_000,
): Promise<string> {
  const controller = new AbortController();
  let timer: ReturnType<typeof setTimeout> | undefined;
  const deadline = new Promise<never>((_, reject) => {
    timer = setTimeout(() => {
      reject(new Error('Transcription timed out. Please record your question again.'));
      controller.abort();
    }, timeoutMs);
  });
  try {
    const result = await Promise.race([
      send({method: 'POST', body: audio, headers: {'Content-Type': mime}, signal: controller.signal}),
      deadline,
    ]);
    return result.transcript;
  } finally {
    clearTimeout(timer);
  }
}
