export interface Person { id: string; name: string; department: string; source_sheet: string; source_row: number; is_active?: 0 | 1 }
export type Status = 'present' | 'absent' | null
export interface Entry { person_id: string; status: Status; overtime_minutes: number; short_leave_minutes: number; notes: string; updated_at?: string }
export interface DayResponse { date: string; revision: number; updated_at: string | null; entries: Entry[] }
export interface Bootstrap { people: Person[]; departments: string[]; minute_options: number[]; timezone: string; source: { filename: string; sheet: string; count: number; archived_count: number }; csrf_token: string; can_edit: boolean; current_user: { id: string | number; username: string; full_name: string | null } }
export interface SummaryRow { person_id: string; name: string; department: string; is_active: 0 | 1; present_days: number; absent_days: number; unmarked_days: number; overtime_minutes: number; short_leave_minutes: number }
export interface DailySummary { date: string; present: number; absent: number; unmarked: number; overtime_minutes: number; short_leave_minutes: number }
export interface Report { from: string; to: string; days: number; include_archived: boolean; rows: SummaryRow[]; daily: DailySummary[]; totals: { present_days: number; absent_days: number; unmarked_days: number; overtime_minutes: number; short_leave_minutes: number } }
export interface RecordEntry extends Entry { date: string; name: string; department: string }
export interface Notice { text: string; kind: 'success' | 'error' | 'info' }
export interface AuditChange { id: number; date: string; person_id: string; name: string; previous: Entry | null; current: Entry | null; changed_at: string; actor: string }
