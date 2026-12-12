export const evidenceBase = '/integrations/engine/api/evidence';

export async function evidenceApi<T>(path: string, payload?: unknown, signal?: AbortSignal, plan?: Record<string,string>): Promise<T> {
  const response = await fetch(evidenceBase + path, {
    method: payload === undefined ? 'GET' : 'POST', signal,
    headers: payload === undefined ? undefined : {'Content-Type': 'application/json'},
    body: payload === undefined ? undefined : JSON.stringify({payload, plan}),
  });
  let body: Record<string,unknown>;
  try { body = await response.json() as Record<string,unknown>; }
  catch { throw new Error('Research engine unavailable. Start the local terminal and try again.'); }
  if (!response.ok) throw new Error(typeof body?.detail === 'string' ? body.detail :
    typeof body?.error === 'string' ? body.error : JSON.stringify(body?.detail) || 'Research request failed');
  return body as T;
}
