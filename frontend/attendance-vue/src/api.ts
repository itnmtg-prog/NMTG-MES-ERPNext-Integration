const API_PREFIX = '/attendance/api'
let csrfToken = ''

export class ApiError extends Error {
  status: number
  code?: string
  constructor(message: string, status: number, code?: string) {
    super(message)
    this.name = 'ApiError'
    this.status = status
    this.code = code
  }
}

/** Session token stays in memory, never in URLs, browser storage, or exported drafts. */
export function setCsrfToken(token: string) { csrfToken = typeof token === 'string' ? token : '' }

export function endpoint(path: string) {
  if (path.startsWith('/api/')) return `${API_PREFIX}${path.slice(4)}`
  if (path.startsWith(`${API_PREFIX}/`)) return path
  throw new Error('Attendance requests must use the attendance API.')
}

function sessionError() {
  setCsrfToken('')
  return new ApiError('Your JMS session has expired. Sign in again in another tab, then use Refresh access here. Any unsaved attendance changes are still on this page.', 401, 'session_expired')
}

function responseError(status: number, data: { error?: string; code?: string } | null) {
  if (status === 401) return sessionError()
  if (status === 403) {
    if (/csrf|token/i.test(`${data?.code ?? ''} ${data?.error ?? ''}`)) {
      return new ApiError('Your JMS security token is no longer valid. Use Refresh access, then try again. Your unsaved draft has been kept.', status, data?.code || 'csrf_invalid')
    }
    return new ApiError('Your JMS account does not have permission for this attendance action. Use Refresh access to check your current access. Your unsaved draft has been kept.', status, data?.code || 'forbidden')
  }
  return new ApiError(data?.error || `The request could not be completed (${status}). Please try again.`, status, data?.code)
}

function checkSessionResponse(response: Response) {
  // JMS may redirect an expired browser session to an HTML login page.
  if (response.status === 401 || response.redirected || response.headers.get('Content-Type')?.includes('text/html')) throw sessionError()
}

async function request(path: string, options: RequestInit = {}) {
  const method = (options.method || 'GET').toUpperCase()
  const headers = new Headers(options.headers)
  headers.set('Accept', 'application/json')
  if (options.body != null) headers.set('Content-Type', 'application/json')
  if (!['GET', 'HEAD', 'OPTIONS'].includes(method)) {
    if (!csrfToken) throw new ApiError('Your JMS security token is unavailable. Use Refresh access before saving. Your unsaved draft has been kept.', 403, 'csrf_missing')
    headers.set('X-CSRF-Token', csrfToken)
  }
  let response: Response
  try {
    response = await fetch(endpoint(path), { ...options, method, credentials: 'same-origin', cache: 'no-store', headers })
  } catch (error) {
    if (error instanceof ApiError) throw error
    throw new Error('The attendance server could not be reached. Check your connection and try again. Your unsaved changes are still here.')
  }
  checkSessionResponse(response)
  return response
}

export async function api<T>(path: string, options: RequestInit = {}): Promise<T> {
  const response = await request(path, options)
  const data = await response.json().catch(() => null)
  if (!response.ok) throw responseError(response.status, data)
  if (!data) throw new Error('The attendance server returned an unexpected response. Your unsaved changes have been kept; please try again.')
  return data as T
}

export async function download(path: string, fallbackFilename: string) {
  const response = await request(path)
  if (!response.ok) throw responseError(response.status, await response.json().catch(() => null))
  const blob = await response.blob()
  const url = URL.createObjectURL(blob)
  const link = document.createElement('a')
  link.href = url
  link.download = response.headers.get('Content-Disposition')?.match(/filename="?([^";]+)"?/)?.[1] || fallbackFilename
  const root = document.getElementById('jms-attendance-root')
  root?.appendChild(link)
  link.click(); link.remove()
  setTimeout(() => URL.revokeObjectURL(url), 1000)
}
