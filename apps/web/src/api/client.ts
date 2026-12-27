/* MindMeet AI API İstemcisi — CSRF, HttpOnly oturum çerezi, çalışma alanı başlığı ve yapılandırılmış hata yönetimi */

export class ApiError extends Error {
  status: number;
  code: string;
  field?: string;
  details?: unknown;

  constructor(status: number, code: string, message: string, field?: string, details?: unknown) {
    super(message);
    this.status = status;
    this.code = code;
    this.field = field;
    this.details = details;
  }
}

let activeCsrfToken = '';
let activeWorkspaceId = '';

export function setApiContext(csrf: string, workspaceId: string) {
  if (csrf) activeCsrfToken = csrf;
  if (workspaceId) activeWorkspaceId = workspaceId;
}

export function clearApiContext() {
  activeCsrfToken = '';
  activeWorkspaceId = '';
}

function readCookie(name: string): string {
  const match = document.cookie.match(new RegExp('(?:^|; )' + name + '=([^;]*)'));
  return match ? decodeURIComponent(match[1]) : '';
}

export async function apiRequest<T = any>(
  path: string,
  options: {
    method?: string;
    body?: unknown;
    formData?: FormData;
    headers?: Record<string, string>;
    signal?: AbortSignal;
  } = {}
): Promise<T> {
  const method = options.method || 'GET';
  const headers: Record<string, string> = { ...(options.headers || {}) };

  const csrf = activeCsrfToken || readCookie('mm_csrf');
  if (csrf && !['GET', 'HEAD', 'OPTIONS'].includes(method)) {
    headers['X-CSRF-Token'] = csrf;
  }
  if (activeWorkspaceId) {
    headers['X-Workspace-Id'] = activeWorkspaceId;
  }

  let fetchBody: BodyInit | undefined;
  if (options.formData) {
    fetchBody = options.formData;
  } else if (options.body !== undefined) {
    headers['Content-Type'] = 'application/json';
    fetchBody = JSON.stringify(options.body);
  }

  let resp: Response;
  try {
    resp = await fetch(path, {
      method,
      headers,
      body: fetchBody,
      credentials: 'include',
      signal: options.signal,
    });
  } catch {
    throw new ApiError(0, 'NETWORK_ERROR', 'Sunucuya ulaşılamadı. İnternet bağlantınızı kontrol edip tekrar deneyin.');
  }

  if (resp.status === 204) {
    return {} as T;
  }

  const contentType = resp.headers.get('content-type') || '';
  const isJson = contentType.includes('application/json');
  const data = isJson ? await resp.json().catch(() => null) : await resp.text().catch(() => '');

  if (!resp.ok) {
    const detail = (data && typeof data === 'object' ? (data.detail ?? data) : null) as Record<string, any> | null;
    const code = detail?.code || `HTTP_${resp.status}`;
    const msg =
      detail?.message ||
      (typeof detail === 'string' ? detail : '') ||
      'İşlem tamamlanamadı. Lütfen bilgileri kontrol edip tekrar deneyin.';
    throw new ApiError(resp.status, code, msg, detail?.field, detail);
  }

  return data as T;
}

export const api = {
  get: <T = any>(path: string, headers?: Record<string, string>) => apiRequest<T>(path, { method: 'GET', headers }),
  post: <T = any>(path: string, body?: unknown, headers?: Record<string, string>) =>
    apiRequest<T>(path, { method: 'POST', body, headers }),
  patch: <T = any>(path: string, body?: unknown, headers?: Record<string, string>) =>
    apiRequest<T>(path, { method: 'PATCH', body, headers }),
  delete: <T = any>(path: string, headers?: Record<string, string>) => apiRequest<T>(path, { method: 'DELETE', headers }),
  upload: <T = any>(path: string, formData: FormData) => apiRequest<T>(path, { method: 'POST', formData }),
};
