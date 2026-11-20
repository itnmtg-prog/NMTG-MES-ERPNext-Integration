export const MINUTES = [0, 30, 45, 60, 90, 120, 180, 240, 300, 360]

export function indiaToday() {
  const parts = new Intl.DateTimeFormat('en-CA', { timeZone: 'Asia/Kolkata', year: 'numeric', month: '2-digit', day: '2-digit' }).formatToParts(new Date())
  return `${parts.find(p => p.type === 'year')?.value}-${parts.find(p => p.type === 'month')?.value}-${parts.find(p => p.type === 'day')?.value}`
}
export function formatDate(value: string, short = false) {
  return new Intl.DateTimeFormat('en-IN', { day: 'numeric', month: short ? 'short' : 'long', year: 'numeric', timeZone: 'UTC' }).format(new Date(`${value}T12:00:00Z`))
}
export function weekday(value: string) { return new Intl.DateTimeFormat('en-IN', { weekday: 'long', timeZone: 'UTC' }).format(new Date(`${value}T12:00:00Z`)) }
export function formatTime(value: string) { return new Intl.DateTimeFormat('en-IN', { hour: '2-digit', minute: '2-digit', timeZone: 'Asia/Kolkata' }).format(new Date(value)) }
export function duration(minutes: number) { const h = Math.floor(minutes / 60); const m = minutes % 60; return h && m ? `${h} hr ${m} min` : h ? `${h} hr` : m ? `${m} min` : '0 hr' }
export function optionLabel(minutes: number, sign: '+' | '−') { if (!minutes) return 'None'; return `${sign} ${minutes < 60 ? `${minutes} mins` : `${minutes / 60} hr`}` }
export function initials(name: string) { const parts = name.trim().split(/\s+/); return `${parts[0]?.[0] ?? ''}${parts.at(-1)?.[0] ?? ''}`.toUpperCase() }
export function avatarColor(id: string) { const shades = ['mint', 'blue', 'violet', 'amber', 'rose']; return shades[Number(id.replace(/\D/g, '')) % shades.length] }
export function monthStart() { return `${indiaToday().slice(0, 7)}-01` }
