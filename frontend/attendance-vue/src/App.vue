<script setup>
// ATTENDANCE_HEADER_DIRECT_DRAG_V1
import { ref, computed, watch, onMounted, onBeforeUnmount } from 'vue';
import Button from 'primevue/button';
import InputText from 'primevue/inputtext';
import Select from 'primevue/select';
import Dialog from 'primevue/dialog';

const API = '/api/attendance/day';
// NMTG_ATTENDANCE_PA_DRAWER_V1
// This UI uses the separate, revision-protected /api/attendance/drawer API.
const attendanceDrawer = ref({
  open: false, opening: false, saving: false,
  employeeId: null, employeeName: '', department: '',
  date: '', revision: 0, mode: 'Present', csrf: '', error: '',
  form: null
});
const drawerMinutes = [0, 30, 45, 60, 90, 120, 150, 180, 240, 300, 360];

// NMTG_ATTENDANCE_LATE_UI_V1
function setDrawerLate(value) {
  const form = attendanceDrawer.value.form;
  if (!form) return;

  form.late_coming = value;

  if (value === 0) {
    form.late_minutes = 0;
    form.late_intimation_status = null;
  }

  attendanceDrawer.value.error = '';
}
// NMTG_ATTENDANCE_LAYOUT_38_V1
function drawerShortLeaveChange() {
  const state = attendanceDrawer.value;
  const form = state.form;

  if (!form) return;

  if (Number(form.short_leave_minutes || 0) === 0) {
    form.gate_pass_type = 'None';
    form.gate_out_at = '';
    form.gate_in_at = '';
  }

  state.error = '';
}

function drawerTime(value) {
  return typeof value === 'string' && value ? value.replace(' ', 'T').slice(0, 16) : '';
}

// NMTG_ATTENDANCE_DRAWER_LATE_CLOCK_V3
const drawerShiftClock = {
  General: {in: '09:00', out: '18:30'},
  Day: {in: '08:00', out: '19:00'},
  Night: {in: '19:00', out: '06:00'}
};

function drawerClock(value) {
  const text = String(value || '').replace(' ', 'T');
  const match = text.match(/T(\d{2}:\d{2})/);
  return match ? match[1] : '';
}

function drawerNextDate(date) {
  const [year, month, day] = date.split('-').map(Number);
  return new Date(
    Date.UTC(year, month - 1, day + 1)
  ).toISOString().slice(0, 10);
}

function drawerOutTimestamp(date, shift, inTime, outTime) {
  if (!outTime) return '';

  const overnight = shift === 'Night' &&
    Boolean(inTime) &&
    outTime <= inTime;

  const outDate = overnight
    ? drawerNextDate(date)
    : date;

  return `${outDate}T${outTime}`;
}

function setDrawerShiftTime(shift) {
  const drawer = attendanceDrawer.value;
  const form = drawer.form;

  if (!form) return;

  form.shift = shift || null;

  const defaults = drawerShiftClock[form.shift];

  if (!defaults) {
    form.actual_in_at = '';
    form.actual_out_at = '';
    return;
  }

  form.actual_in_at =
    `${drawer.date}T${defaults.in}`;

  form.actual_out_at = drawerOutTimestamp(
    drawer.date,
    form.shift,
    defaults.in,
    defaults.out
  );

  drawer.error = '';
}

const drawerActualInClock = computed({
  get() {
    return drawerClock(
      attendanceDrawer.value.form?.actual_in_at
    );
  },

  set(clock) {
    const drawer = attendanceDrawer.value;
    const form = drawer.form;

    if (!form) return;

    form.actual_in_at = clock
      ? `${drawer.date}T${clock}`
      : '';

    const outClock = drawerClock(form.actual_out_at);

    if (outClock) {
      form.actual_out_at = drawerOutTimestamp(
        drawer.date,
        form.shift,
        clock,
        outClock
      );
    }
  }
});

const drawerActualOutClock = computed({
  get() {
    return drawerClock(
      attendanceDrawer.value.form?.actual_out_at
    );
  },

  set(clock) {
    const drawer = attendanceDrawer.value;
    const form = drawer.form;

    if (!form) return;

    form.actual_out_at = drawerOutTimestamp(
      drawer.date,
      form.shift,
      drawerClock(form.actual_in_at),
      clock
    );
  }
});

function drawerDuration(start, end) {
  if (!start || !end) return null;
  const minutes = (new Date(end).getTime() - new Date(start).getTime()) / 60000;
  return Number.isFinite(minutes) && minutes > 0 ? Math.floor(minutes) : null;
}
const drawerNet = computed(() => {
  const drawer = attendanceDrawer.value;

  if (
    !drawer.open ||
    drawer.mode !== 'Present' ||
    !drawer.form
  ) return null;

  const form = drawer.form;

  const standard = {
    General: 570,
    Day: 480,
    Night: 480
  }[form.shift] || 0;

  const base = Math.max(
    0,
    standard +
    Number(form.overtime_minutes || 0) -
    Number(form.short_leave_minutes || 0)
  );

  const late = Number(form.late_coming) === 1
    ? Math.max(0, Number(form.late_minutes || 0))
    : 0;

  const actual = drawerDuration(
    form.actual_in_at,
    form.actual_out_at
  );

  const shortfall = actual === null
    ? 0
    : Math.max(0, base - actual - late);

  const gateDeduction =
    form.gate_pass_type === 'Personal'
      ? (
          drawerDuration(
            form.gate_out_at,
            form.gate_in_at
          ) || 0
        )
      : 0;

  const penalty =
    late > 0 &&
    form.late_intimation_status === 'Uninformed'
      ? late + 90
      : 0;

  return {
    minutes: Math.max(
      0,
      base - shortfall - gateDeduction - penalty
    ),
    mode: 'Shift standard with adjustments'
  };
});
function drawerHours(minutes) {
  const m = Math.max(0, Math.round(Number(minutes || 0)));
  return `${Math.floor(m / 60)}h ${String(m % 60).padStart(2, '0')}m`;
}
function closeAttendanceDrawer() {
  if (attendanceDrawer.value.saving || attendanceDrawer.value.opening) return;
  attendanceDrawer.value.open = false;
  attendanceDrawer.value.error = '';
}
async function openAttendanceDrawer(row, next) {
  if (!canEdit.value || busy.value || !token.value ||
      attendanceDrawer.value.opening || attendanceDrawer.value.saving) return;
  if (dirtyRows.value.length) {
    setNotice('Save or discard existing unsaved table changes first.', 'warn');
    return;
  }
  if (selectedDate.value !== loadedDate.value) {
    setNotice('Load the selected date before entering attendance.', 'warn');
    return;
  }
  const id = Number(row.employee_id);
  const date = loadedDate.value;
  attendanceDrawer.value.opening = true;
  try {
    const res = await fetch(
      `/api/attendance/drawer?employee_id=${encodeURIComponent(id)}&date=${encodeURIComponent(date)}`,
      {credentials: 'same-origin', cache: 'no-store'}
    );
    const body = await res.json();
    if (!res.ok || !body.success) throw Error(body.error || `HTTP ${res.status}`);
    if (loadedDate.value !== date) throw Error('Attendance date changed. Reopen the drawer.');
    const old = body.entry || {};
    const sameStatus = old.status === next;
    const isPresent = next === 'Present';
    attendanceDrawer.value = {
      open: true, opening: false, saving: false,
      employeeId: id, employeeName: body.employee.name,
      department: body.employee.department,
      date, revision: body.expected_revision, mode: next,
      csrf: body.csrf_token, error: '',
      form: {
        shift: isPresent && sameStatus ? old.shift : null,
        actual_in_at: isPresent && sameStatus ? drawerTime(old.actual_in_at) : '',
        actual_out_at: isPresent && sameStatus ? drawerTime(old.actual_out_at) : '',
        prior_late_intimation: isPresent && sameStatus ? old.prior_late_intimation || '' : '',
        late_coming: isPresent && sameStatus ? Number(old.late_coming || 0) : 0,
        late_minutes: isPresent && sameStatus ? Number(old.late_minutes || 0) : 0,
        late_intimation_status: isPresent && sameStatus
          ? (old.late_intimation_status || null) : null,
        gate_pass_type: isPresent && sameStatus ? old.gate_pass_type || 'None' : 'None',
        gate_out_at: isPresent && sameStatus ? drawerTime(old.gate_out_at) : '',
        gate_in_at: isPresent && sameStatus ? drawerTime(old.gate_in_at) : '',
        overtime_minutes: isPresent && sameStatus ? Number(old.overtime_minutes || 0) : 0,
        short_leave_minutes: isPresent && sameStatus ? Number(old.short_leave_minutes || 0) : 0,
        hod_notes: isPresent && sameStatus ? old.hod_notes || '' : '',
        remarks: isPresent && sameStatus ? old.remarks || '' : '',
        absence_reason: !isPresent && sameStatus ? old.absence_reason || '' : ''
      }
    };

    if (isPresent && attendanceDrawer.value.form.shift) {
      const form = attendanceDrawer.value.form;
      const defaults = drawerShiftClock[form.shift];

      if (defaults) {
        if (!form.actual_in_at) {
          form.actual_in_at = `${date}T${defaults.in}`;
        }

        if (!form.actual_out_at) {
          form.actual_out_at = drawerOutTimestamp(
            date,
            form.shift,
            drawerClock(form.actual_in_at),
            defaults.out
          );
        }
      }
    }
  } catch (error) {
    attendanceDrawer.value.opening = false;
    setNotice(error.message, 'error');
  }
}
async function saveAttendanceDrawer() {
  const state = attendanceDrawer.value;
  if (!state.open || state.saving || !state.form || !canEdit.value || busy.value) return;
  if (loadedDate.value !== state.date) {
    state.error = 'The loaded attendance date changed. Close and reopen the drawer.';
    return;
  }
  const f = state.form;
  if (state.mode === 'Present') {
    if (!f.shift) { state.error = 'Select a shift.'; return; }
    if (f.gate_pass_type !== 'None' && (!f.gate_out_at || !f.gate_in_at)) {
      state.error = 'Enter both Gate Pass OUT and Gate Pass IN.';
      return;
    }

    if (Number(f.late_coming) === 1) {
      const minutesLate = Number(f.late_minutes);

      if (!Number.isInteger(minutesLate) ||
          minutesLate < 1 || minutesLate > 1440) {
        state.error = 'Enter valid late-coming minutes (1 to 1440).';
        return;
      }

      if (!['Informed', 'Uninformed'].includes(
        f.late_intimation_status
      )) {
        state.error = 'Select Informed or Uninformed.';
        return;
      }
    }
  } else if (!f.absence_reason.trim()) {
    state.error = 'Enter a reason for absence.';
    return;
  }
  state.error = '';
  const present = state.mode === 'Present';
  const gate = present ? f.gate_pass_type : 'None';
  const payload = {
    date: state.date,
    employee_id: state.employeeId,
    expected_revision: state.revision,
    status: state.mode,
    shift: present ? f.shift : null,
    overtime_minutes: present ? Number(f.overtime_minutes || 0) : 0,
    short_leave_minutes: present ? Number(f.short_leave_minutes || 0) : 0,
    remarks: present ? f.remarks.trim() : '',
    actual_in_at: present ? f.actual_in_at || null : null,
    actual_out_at: present ? f.actual_out_at || null : null,
    gate_pass_type: gate,
    gate_out_at: gate !== 'None' ? f.gate_out_at || null : null,
    gate_in_at: gate !== 'None' ? f.gate_in_at || null : null,
    prior_late_intimation: present ? f.prior_late_intimation.trim() : '',
    late_coming: present && Number(f.late_coming) === 1 ? 1 : 0,
    late_minutes: present && Number(f.late_coming) === 1
      ? Number(f.late_minutes) : 0,
    late_intimation_status:
      present && Number(f.late_coming) === 1
        ? f.late_intimation_status
        : null,
    hod_notes: present ? f.hod_notes.trim() : '',
    absence_reason: present ? '' : f.absence_reason.trim()
  };
  state.saving = true;
  try {
    const res = await fetch('/api/attendance/drawer', {
      method: 'POST', credentials: 'same-origin',
      headers: {'Content-Type': 'application/json', 'X-Attendance-CSRF': state.csrf},
      body: JSON.stringify(payload)
    });
    const body = await res.json();
    if (!res.ok || !body.success) throw Error(body.error || `HTTP ${res.status}`);
    state.open = false;
    const refreshed = await loadDay(false);
    if (refreshed === false) {
      setNotice('Attendance saved, but page refresh failed. Reload the date.', 'warn');
    } else {
      setNotice('Attendance saved successfully.', 'success');
    }
  } catch (error) {
    if (state.open) state.error = error.message;
    else setNotice(error.message, 'error');
  } finally {
    state.saving = false;
  }
}

function localDate() {
  const d = new Date();
  const p = n => String(n).padStart(2, '0');
  return `${d.getFullYear()}-${p(d.getMonth()+1)}-${p(d.getDate())}`;
}

const selectedDate = ref(localDate());
const loadedDate = ref('');
const employees = ref([]);
const summary = ref(null);
const token = ref('');

// ATTENDANCE_EMPLOYEE_CONTROLS_V1

const canManageEmployees = ref(false);
const employeeMaster = ref([]);
const employeeEditorVisible = ref(false);
const employeeEditorBusy = ref(false);

// ATTENDANCE_OEE_MODAL_AND_SELECT_V1
const archiveDialog = ref({
  open: false,
  employee: null,
  busy: false
});
const showArchived = ref(false);
const employeeForm = ref({
  id: null, revision: 0, name: '', department: ''
});

const archivedEmployees = computed(() =>
  employeeMaster.value.filter(e => !e.is_active)
);

const employeeDepartments = computed(() =>
  [...new Set(employeeMaster.value.map(e => e.department))].sort()
);

async function refreshEmployeeMaster() {
  const response = await fetch('/api/attendance/employees', {
    credentials: 'same-origin',
    cache: 'no-store'
  });
  const result = await response.json();
  if (!response.ok || !result.success)
    throw Error(result.error || `HTTP ${response.status}`);

  employeeMaster.value = result.employees;
  canManageEmployees.value = !!result.can_manage;
}

function guardEmployeeEdit() {
  if (!canManageEmployees.value || busy.value || employeeEditorBusy.value)
    return false;

  if (dirtyRows.value.length) {
    setNotice(
      'Save or discard unsaved attendance changes first.',
      'warn'
    );
    return false;
  }
  return true;
}

function openEmployeeAdd() {
  if (!guardEmployeeEdit()) return;
  employeeForm.value = {
    id: null, revision: 0, name: '', department: ''
  };
  showArchived.value = false;
  employeeEditorVisible.value = true;
}

async function openEmployeeEdit(row) {
  if (!guardEmployeeEdit()) return;
  try {
    let person = employeeMaster.value.find(
      e => e.id === row.employee_id
    );

    if (!person) {
      await refreshEmployeeMaster();
      person = employeeMaster.value.find(
        e => e.id === row.employee_id
      );
    }

    if (!person || !person.is_active)
      throw Error('Employee unavailable. Refresh the page.');

    employeeForm.value = {
      id: person.id,
      revision: person.revision,
      name: person.employee_name,
      department: person.department
    };
    showArchived.value = false;
    employeeEditorVisible.value = true;
  } catch (error) {
    setNotice(error.message, 'error');
  }
}

async function mutateEmployee(method, path, data) {
  if (!token.value)
    throw Error('Refresh Attendance before making changes.');

  const response = await fetch(path, {
    method,
    credentials: 'same-origin',
    cache: 'no-store',
    headers: {
      'Content-Type': 'application/json',
      'X-Attendance-CSRF': token.value
    },
    body: JSON.stringify(data)
  });

  const result = await response.json();
  if (!response.ok || !result.success)
    throw Error(result.error || `HTTP ${response.status}`);
  return result;
}

async function reloadAfterEmployeeMutation() {
  await refreshEmployeeMaster();
  if (!await loadDay(false))
    throw Error(
      'Employee saved. Reload Attendance to refresh the list.'
    );
}

async function saveEmployee() {
  if (!guardEmployeeEdit()) return;

  const name = employeeForm.value.name.trim();
  const departmentName = employeeForm.value.department.trim();

  if (!name || name.length > 255 ||
      !departmentName || departmentName.length > 100) {
    setNotice(
      'Enter employee name and department (maximum 255 / 100 characters).',
      'warn'
    );
    return;
  }

  employeeEditorBusy.value = true;
  const editing = employeeForm.value.id !== null;

  try {
    if (editing) {
      await mutateEmployee(
        'PATCH',
        `/api/attendance/employees/${employeeForm.value.id}`,
        {
          employee_name: name,
          department: departmentName,
          expected_revision: employeeForm.value.revision
        }
      );
    } else {
      await mutateEmployee('POST', '/api/attendance/employees', {
        employee_name: name,
        department: departmentName
      });
    }

    employeeEditorVisible.value = false;
    await reloadAfterEmployeeMutation();
    setNotice(
      editing ? 'Employee updated successfully.' : 'Employee added successfully.',
      'success'
    );
  } catch (error) {
    setNotice(error.message, 'error');
  } finally {
    employeeEditorBusy.value = false;
  }
}


async function archiveEmployee(row) {
  if (!guardEmployeeEdit()) return;

  try {
    let person = employeeMaster.value.find(
      e => e.id === row.employee_id
    );

    if (!person) {
      await refreshEmployeeMaster();

      person = employeeMaster.value.find(
        e => e.id === row.employee_id
      );
    }

    if (!person || !person.is_active) {
      throw Error('Employee already archived or unavailable.');
    }

    archiveDialog.value = {
      open: true,
      employee: { ...person },
      busy: false
    };
  } catch (error) {
    setNotice(error.message, 'error');
  }
}

function closeArchiveDialog() {
  if (archiveDialog.value.busy) return;
  archiveDialog.value.open = false;
}

async function confirmArchiveEmployee() {
  const person = archiveDialog.value.employee;

  if (!person || !archiveDialog.value.open ||
      archiveDialog.value.busy) return;

  archiveDialog.value.busy = true;
  employeeEditorBusy.value = true;

  try {
    await mutateEmployee(
      'POST',
      `/api/attendance/employees/${person.id}/archive`,
      { expected_revision: person.revision }
    );

    archiveDialog.value.open = false;

    await reloadAfterEmployeeMutation();

    setNotice(
      'Employee archived. Attendance history preserved.',
      'success'
    );
  } catch (error) {
    setNotice(error.message, 'error');
  } finally {
    archiveDialog.value.busy = false;
    employeeEditorBusy.value = false;
  }
}



async function reactivateEmployee(person) {
  if (!guardEmployeeEdit()) return;
  employeeEditorBusy.value = true;

  try {
    await mutateEmployee(
      'POST',
      `/api/attendance/employees/${person.id}/reactivate`,
      { expected_revision: person.revision }
    );
    await reloadAfterEmployeeMutation();
    setNotice('Employee reactivated.', 'success');
  } catch (error) {
    setNotice(error.message, 'error');
  } finally {
    employeeEditorBusy.value = false;
  }
}

const canEdit = ref(false);
const loading = ref(false);
const saving = ref(false);
const notice = ref('');
const noticeType = ref('info');

const search = ref('');
const department = ref(null);
const excelFilters = ref({});
const excelPopup = ref({
  key: null,
  label: '',
  options: [],
  left: 0,
  top: 0,
  maxHeight: 400
});
const excelSearch = ref('');
const excelDraft = ref([]);
const page = ref(1);
const perPage = ref(25);
const sortField = ref('displayOrder');
const sortAsc = ref(true);

const pageSizes = [25, 50, 100, 148];

const shifts = ref([
  { label: 'General · 9.5h', value: 'General' },
  { label: 'Day · 8h', value: 'Day' },
  { label: 'Night · 8h', value: 'Night' }
]);

function adjustmentLabel(minutes) {
  if (minutes === 0) return 'None';
  if (minutes < 60) return `${minutes} min`;
  return `${Number((minutes / 60).toFixed(2))} hr`;
}

const adjustments = ref(
  [0, 30, 45, 60, 90, 120, 150, 180, 240, 300, 360]
    .map(value => ({
      label: adjustmentLabel(value),
      value
    }))
);

const columns = ref([
  { field: 'employee_name', label: 'Employee' },
  { field: 'department', label: 'Department' },
  { field: 'status', label: 'Attendance' },
  { field: 'shift', label: 'Shift' },
  { field: 'overtime_minutes', label: 'Overtime' },
  { field: 'short_leave_minutes', label: 'Short leave' },
  { field: 'net_minutes', label: 'Net time' }
]);

const columnWidths = ref({
  employee_name: 270,
  department: 205,
  status: 140,
  shift: 190,
  overtime_minutes: 160,
  short_leave_minutes: 160,
  net_minutes: 120
});

const minWidths = {
  employee_name: 170,
  department: 125,
  status: 110,
  shift: 140,
  overtime_minutes: 120,
  short_leave_minutes: 120,
  net_minutes: 95
};

const draggingColumn = ref(null);

const tableMinWidth = computed(() =>
  columns.value.reduce(
    (sum, col) => sum + columnWidths.value[col.field], 0
  )
);

const layoutKey = 'jms-attendance-column-layout-v1';


const kpis = [
  { label: 'Employees', field: 'total' },
  { label: 'Present', field: 'present' },
  { label: 'Absent', field: 'absent' },
  { label: 'Unrecorded', field: 'unrecorded' },
  { label: 'Overtime', field: 'overtime_minutes' },
  { label: 'Short leave', field: 'short_leave_minutes' },
  { label: 'Net time', field: 'net_minutes' }
];

function timeLabel(value) {
  if (value === null || value === undefined) return '—';
  const n = Number(value);
  if (!Number.isFinite(n)) return '—';
  const sign = n < 0 ? '−' : '';
  const abs = Math.abs(n);
  return `${sign}${Math.floor(abs/60)}h ${String(abs%60).padStart(2,'0')}m`;
}

function netMinutes(row) {
  if (row.status === 'Absent') return 0;
  if (row.status !== 'Present' || !row.shift) return null;

  const base = row.shift === 'General' ? 570 : 480;

  return base +
    Number(row.overtime_minutes || 0) -
    Number(row.short_leave_minutes || 0);
}

function snapshot(row) {
  return JSON.stringify([
    row.status,
    row.shift,
    row.overtime_minutes,
    row.short_leave_minutes,
    row.remarks
  ]);
}

function dirty(row) {
  return snapshot(row) !== row._saved;
}

const dirtyRows = computed(() => employees.value.filter(dirty));
const busy = computed(() => loading.value || saving.value);

const departmentOptions = computed(() =>
  [...new Set(employees.value.map(r => r.department))]
    .sort()
    .map(value => ({ label: value, value }))
);

/* NMTG_ATTENDANCE_EXCEL_FILTER_V2 */
function matchesTopFilters(row) {
  const query = search.value.trim().toLowerCase();

  return (
    (!query ||
      `${row.employee_name} ${row.department}`
        .toLowerCase().includes(query)) &&
    (!department.value || row.department === department.value)
  );
}

function excelValue(row, field) {
  if (field === 'status') {
    return row.status || 'Unrecorded';
  }

  if (field === 'shift') {
    return row.shift || '(Blanks)';
  }

  if (field === 'net_minutes') {
    const minutes = netMinutes(row);
    return minutes === null ? '(Blanks)' : timeLabel(minutes);
  }

  if (field === 'overtime_minutes' ||
      field === 'short_leave_minutes') {
    const minutes = Number(row[field] || 0);
    return adjustmentLabel(minutes);
  }

  return String(row[field] ?? '').trim() || '(Blanks)';
}

function matchesExcelFilters(row, exceptField = null) {
  return Object.entries(excelFilters.value).every(([key, values]) =>
    key === exceptField || values.includes(excelValue(row, key))
  );
}

const filteredRows = computed(() => {
  const result = employees.value.filter(row =>
    matchesTopFilters(row) && matchesExcelFilters(row)
  );

  const field = sortField.value;

  return result.sort((a, b) => {
    let av = field === 'net_minutes' ? netMinutes(a) : a[field];
    let bv = field === 'net_minutes' ? netMinutes(b) : b[field];

    if (typeof av === 'number' || typeof bv === 'number') {
      av = av == null ? -99999 : Number(av);
      bv = bv == null ? -99999 : Number(bv);

      return (av - bv) * (sortAsc.value ? 1 : -1);
    }

    return String(av ?? '').localeCompare(
      String(bv ?? ''),
      undefined,
      { numeric: true }
    ) * (sortAsc.value ? 1 : -1);
  });
});
const pageCount = computed(() =>
  Math.max(1, Math.ceil(filteredRows.value.length / perPage.value))
);

const actualPage = computed(() =>
  Math.min(page.value, pageCount.value)
);

const firstRow = computed(() =>
  filteredRows.value.length
    ? (actualPage.value - 1) * perPage.value + 1
    : 0
);

const lastRow = computed(() =>
  Math.min(actualPage.value * perPage.value, filteredRows.value.length)
);

const visibleRows = computed(() =>
  filteredRows.value.slice(
    firstRow.value ? firstRow.value - 1 : 0,
    lastRow.value
  )
);

watch([search, department, perPage, excelFilters], () => { page.value = 1; });

/* NMTG_ATTENDANCE_TOAST_V1 */
function setNotice(message, type='info') {
  const text = String(message || '');

  // Routine loading messages should not generate notifications.
  if (!text || text === 'Loading attendance…' ||
      /^\d+ employees loaded for /.test(text)) {
    return;
  }

  if (window.ERP && typeof window.ERP.toast === 'function') {
    window.ERP.toast(text, type);
  } else if (typeof window.showToast === 'function') {
    window.showToast(text, type);
  } else {
    console.warn(`[Attendance ${type}] ${text}`);
  }
}

const visibleExcelOptions = computed(() => {
  const q = excelSearch.value.trim().toLowerCase();
  return excelPopup.value.options.filter(v =>
    !q || String(v).toLowerCase().includes(q)
  );
});

function closeExcelFilter() {
  excelPopup.value = { ...excelPopup.value, key: null };
}

function openExcelFilter(event, column) {
  if (excelPopup.value.key === column.field) {
    closeExcelFilter();
    return;
  }

  const rect = event.currentTarget.getBoundingClientRect();
  const width = Math.min(310, window.innerWidth - 16);
  const maxHeight = Math.min(430, window.innerHeight - 20);

  const sourceRows = employees.value.filter(row =>
    matchesTopFilters(row) &&
    matchesExcelFilters(row, column.field)
  );

  const options = [...new Set(
    sourceRows.map(row => excelValue(row, column.field))
  )].sort((a, b) =>
    a.localeCompare(b, undefined, { numeric: true })
  );

  excelSearch.value = '';
  excelDraft.value = [
    ...(excelFilters.value[column.field] || [])
  ];

  excelPopup.value = {
    key: column.field,
    label: column.label,
    options,
    left: Math.max(
      8, Math.min(rect.left, window.innerWidth - width - 8)
    ),
    top: Math.max(
      8, Math.min(rect.bottom + 6,
        window.innerHeight - maxHeight - 8)
    ),
    maxHeight
  };
}

function toggleExcelValue(value, checked) {
  if (checked) {
    excelDraft.value = [...new Set([...excelDraft.value, value])];
  } else {
    excelDraft.value = excelDraft.value.filter(v => v !== value);
  }
}

function selectAllVisibleExcel() {
  excelDraft.value = [
    ...new Set([...excelDraft.value, ...visibleExcelOptions.value])
  ];
}

function applyExcelFilter() {
  const key = excelPopup.value.key;
  if (!key) return;

  const next = { ...excelFilters.value };
  const draft = [...excelDraft.value];

  if (!draft.length ||
      (draft.length === excelPopup.value.options.length &&
       excelPopup.value.options.every(v => draft.includes(v)))) {
    delete next[key];
  } else {
    next[key] = draft;
  }

  excelFilters.value = next;
  page.value = 1;
  closeExcelFilter();
}

function clearExcelFilter() {
  const key = excelPopup.value.key;
  if (!key) return;

  const next = { ...excelFilters.value };
  delete next[key];

  excelFilters.value = next;
  page.value = 1;
  closeExcelFilter();
}

function sortExcelColumn(ascending) {
  if (!excelPopup.value.key) return;
  sortField.value = excelPopup.value.key;
  sortAsc.value = ascending;
  page.value = 1;
  closeExcelFilter();
}
function sortBy(field) {
  if (sortField.value === field) {
    sortAsc.value = !sortAsc.value;
  } else {
    sortField.value = field;
    sortAsc.value = true;
  }

  page.value = 1;
}

function sortIcon(field) {
  if (sortField.value !== field) return 'pi pi-sort-alt';
  return sortAsc.value
    ? 'pi pi-sort-amount-up-alt'
    : 'pi pi-sort-amount-down';
}

// ATTENDANCE_DRAG_RESIZE_V1

let resizing = null;

function dragStart(event, field) {
  draggingColumn.value = field;

  if (event.dataTransfer) {
    event.dataTransfer.setData('text/plain', field);
    event.dataTransfer.effectAllowed = 'move';
  }
}

function dragEnd() {
  draggingColumn.value = null;
}

function dropColumn(event, target) {
  event.preventDefault();

  const from = columns.value.findIndex(
    c => c.field === draggingColumn.value
  );
  const to = columns.value.findIndex(
    c => c.field === target
  );

  if (from >= 0 && to >= 0 && from !== to) {
    const next = columns.value.slice();
    next.splice(to, 0, next.splice(from, 1)[0]);
    columns.value = next;
  }

  dragEnd();
}

function keyboardMove(event, field) {
  if (!event.altKey ||
      !['ArrowLeft', 'ArrowRight'].includes(event.key)) return;

  event.preventDefault();

  const from = columns.value.findIndex(
    c => c.field === field
  );

  const to = from + (
    event.key === 'ArrowLeft' ? -1 : 1
  );

  if (from < 0 || to < 0 || to >= columns.value.length) return;

  const next = columns.value.slice();
  [next[from], next[to]] = [next[to], next[from]];
  columns.value = next;
}

function resizeMove(event) {
  if (!resizing) return;

  const width =
    resizing.width + event.clientX - resizing.x;

  columnWidths.value = {
    ...columnWidths.value,
    [resizing.field]: Math.max(
      minWidths[resizing.field],
      Math.min(650, Math.round(width))
    )
  };
}

function resizeStop() {
  resizing = null;
  window.removeEventListener('pointermove', resizeMove);
  window.removeEventListener('pointerup', resizeStop);
  window.removeEventListener('blur', resizeStop);
}

function resizeStart(event, field) {
  if (event.button !== 0) return;

  resizeStop();

  resizing = {
    field,
    x: event.clientX,
    width: columnWidths.value[field]
  };

  window.addEventListener('pointermove', resizeMove);
  window.addEventListener('pointerup', resizeStop);
  window.addEventListener('blur', resizeStop);
}

function restoreLayout() {
  try {
    const saved = JSON.parse(
      localStorage.getItem(layoutKey) || 'null'
    );

    if (!saved) return;

    const keys = columns.value.map(c => c.field);

    if (
      Array.isArray(saved.order) &&
      saved.order.length === keys.length &&
      keys.every(key => saved.order.includes(key))
    ) {
      columns.value = saved.order.map(key =>
        columns.value.find(c => c.field === key)
      );
    }

    for (const key of keys) {
      const width = saved.widths?.[key];

      if (Number.isFinite(width)) {
        columnWidths.value[key] = Math.max(
          minWidths[key],
          Math.min(650, width)
        );
      }
    }
  } catch (_) {
    // Browser storage is optional.
  }
}

watch([columns, columnWidths], () => {
  try {
    localStorage.setItem(layoutKey, JSON.stringify({
      order: columns.value.map(c => c.field),
      widths: columnWidths.value
    }));
  } catch (_) {
    // The table remains functional without browser storage.
  }
}, { deep: true });


function setStatus(row, next) {
  if (!canEdit.value || busy.value) return;

  if (row.status === next) {
    // An unsaved selection can be returned to Unrecorded.
    // A saved attendance record cannot be erased by deselection.
    if (!row.revision) {
      row.status = null;
      row.remarks = '';
    }
  } else {
    row.status = next;
  }

  if (row.status !== 'Present') {
    row.shift = null;
    row.overtime_minutes = 0;
    row.short_leave_minutes = 0;
  }
}

function clearFilters() {
  search.value = '';
  department.value = null;
  excelFilters.value = {};
}

function confirmDiscard() {
  return !dirtyRows.value.length ||
    window.confirm(
      `Discard ${dirtyRows.value.length} unsaved attendance change(s)?`
    );
}

async function loadDay(prompt = true) {
  if (prompt && !confirmDiscard()) {
    selectedDate.value = loadedDate.value || localDate();
    return false;
  }

  if (!/^\d{4}-\d{2}-\d{2}$/.test(selectedDate.value)) {
    selectedDate.value = loadedDate.value || localDate();
    setNotice('Select a valid date.', 'error');
    return false;
  }

  loading.value = true;
  setNotice('Loading attendance…');

  try {
    const response = await fetch(
      `${API}?date=${encodeURIComponent(selectedDate.value)}`,
      { credentials: 'same-origin', cache: 'no-store' }
    );

    const data = await response.json();

    if (!response.ok || !data.success) {
      throw Error(data.error || `HTTP ${response.status}`);
    }

    employees.value = data.rows.map((source, index) => {
      const row = {
        ...source,
        displayOrder: index + 1,
        status: source.status || null,
        shift: source.shift || null,
        overtime_minutes: Number(source.overtime_minutes || 0),
        short_leave_minutes: Number(source.short_leave_minutes || 0),
        remarks: source.remarks || ''
      };

      row._saved = snapshot(row);
      return row;
    });

    token.value = data.csrf_token;
    canEdit.value = !!data.can_edit;
    loadedDate.value = data.date;
    summary.value = data.summary;

    shifts.value = Object.entries(data.shifts || {
      General: 570, Day: 480, Night: 480
    }).map(([value, minutes]) => ({
      label: `${value} · ${Number(minutes) / 60}h`,
      value
    }));

    adjustments.value = (
      data.adjustments ||
      [0, 30, 45, 60, 90, 120, 150, 180, 240, 300, 360]
    ).map(value => ({
      label: adjustmentLabel(Number(value)),
      value: Number(value)
    }));

    page.value = 1;

    setNotice(
      `${employees.value.length} employees loaded for ${loadedDate.value}.`,
      'success'
    );

    return true;
  } catch (error) {
    employees.value = [];
    summary.value = null;
    token.value = '';
    canEdit.value = false;
    setNotice(`Could not load attendance: ${error.message}`, 'error');
    return false;
  } finally {
    loading.value = false;
  }
}

async function saveChanges() {
  if (!canEdit.value || busy.value || !token.value) return;

  const edits = dirtyRows.value;
  if (!edits.length) return;

  const invalid = edits.find(row =>
    !row.status ||
    (row.status === 'Present' && !row.shift)
  );

  if (invalid) {
    setNotice(
      `Select attendance status and shift for ${invalid.employee_name}.`,
      'error'
    );
    return;
  }

  saving.value = true;
  setNotice(`Saving ${edits.length} attendance record(s)…`);

  try {
    const entries = edits.map(row => ({
      employee_id: Number(row.employee_id),
      expected_revision: Number(row.revision || 0),
      status: row.status,
      shift: row.shift,
      overtime_minutes: Number(row.overtime_minutes),
      short_leave_minutes: Number(row.short_leave_minutes),
      remarks: row.remarks
    }));

    const response = await fetch(API, {
      method: 'POST',
      credentials: 'same-origin',
      cache: 'no-store',
      headers: {
        'Content-Type': 'application/json',
        'X-Attendance-CSRF': token.value
      },
      body: JSON.stringify({
        date: loadedDate.value,
        entries
      })
    });

    const result = await response.json();

    if (!response.ok || !result.success) {
      throw Error(result.error || `HTTP ${response.status}`);
    }

    const count = edits.length;

    // The server confirmed the save.
    // Retrieve the new revision numbers from the backend.
    edits.forEach(row => {
      row._saved = snapshot(row);
    });

    const refreshed = await loadDay(false);

    if (refreshed) {
      setNotice(`${count} attendance record(s) saved.`, 'success');
    } else {
      setNotice(
        'Attendance saved, but refreshing the page failed. Use Reload.',
        'error'
      );
    }
  } catch (error) {
    setNotice(`Save failed: ${error.message}`, 'error');
  } finally {
    saving.value = false;
  }
}

function beforeLeave(event) {
  if (!dirtyRows.value.length) return;
  event.preventDefault();
  event.returnValue = '';
}

onMounted(() => {
  restoreLayout();
  window.addEventListener('beforeunload', beforeLeave);
  void loadDay(false);
  void refreshEmployeeMaster().catch(
    error => setNotice(error.message, 'error')
  );
});

onBeforeUnmount(() => {
  resizeStop();
  window.removeEventListener('beforeunload', beforeLeave);
});
</script>

<template>
  <main class="am-host">
    <header class="am-heading">
      <div>
        <div class="am-breadcrumb">
          <span>NMTG / WORKFORCE</span>
          <i class="pi pi-angle-right" aria-hidden="true"></i>
          <span>ATTENDANCE</span>
        </div>
        <div class="am-title-row">
          <h1>Daily Attendance</h1>
          <span class="am-subtitle">Employees &amp; operators</span>
        </div>
      </div>

      <div class="am-heading-actions">
        <label class="am-date-field">
          <span>Attendance date</span>
          <input
            v-model="selectedDate"
            type="date"
            aria-label="Attendance date"
            :disabled="busy"
            @change="loadDay(true)"
          >
        </label>

        <Button
          label="Add Employee"
          icon="pi pi-plus"
          severity="success"
          size="small"
          :disabled="busy || employeeEditorBusy || !canManageEmployees || !token"
          @click="openEmployeeAdd"
        />

        <Button
          label="Save changes"
          icon="pi pi-check"
          size="small"
          :loading="saving"
          :disabled="busy || !canEdit || !dirtyRows.length"
          @click="saveChanges"
        />
      </div>
    </header>


    

    

    <div class="am-toolbar">
      <div class="am-search">
        <i class="pi pi-search"></i>
        <InputText
          v-model="search"
          placeholder="Search employee or department..."
          aria-label="Search employee or department"
        />
        <button
          v-if="search"
          type="button"
          aria-label="Clear search"
          @click="search = ''"
        >
          <i class="pi pi-times"></i>
        </button>
      </div>

      <Select
        v-model="department"
        :options="departmentOptions"
        optionLabel="label"
        optionValue="value"
        showClear
        filter
        placeholder="All departments"
        aria-label="Department filter"
        appendTo="body"
        class="am-department"
      />


    </div>

    <section class="am-table-card">
      <div class="am-table-top">
        <div>
          <strong>Attendance register</strong>

        </div>
        <div>
          <span v-if="dirtyRows.length" class="am-unsaved">
            <i class="pi pi-pencil"></i>
            {{ dirtyRows.length }} unsaved changes
          </span>

        </div>
      </div>

      <div class="am-table-scroll">
        <table
  class="am-table"
  :style="{ minWidth: (tableMinWidth + 88) + 'px' }"
>
  <colgroup>
    <col
      v-for="col in columns"
      :key="col.field"
      :style="{ width: columnWidths[col.field] + 'px' }"
    />
  <col style="width:88px" />
</colgroup>
          <thead>
            <tr>
              <th
      v-for="col in columns"
      :key="col.field"
      :class="{ 'am-col-dragging': draggingColumn === col.field }"
      @dragover.prevent
      @drop.prevent="dropColumn($event, col.field)"
    
                draggable="true"
                tabindex="0"
                title="Drag to reorder; Alt+arrows also work"
                @dragstart="dragStart($event, col.field)"
                @dragend="dragEnd"
                @keydown="keyboardMove($event, col.field)"
              >
                <div class="am-excel-header">

                  <span class="am-header-label">{{ col.label }}</span>

                  <button
                    type="button"
                    class="am-excel-filter-btn"
                    :class="{ active: !!excelFilters[col.field] }"
                    :title="`Filter ${col.label}`"
                    :aria-label="`Filter ${col.label}`"
                    @click.stop="openExcelFilter($event, col)"
                  >
                    <svg class="am-filter-svg" width="19" height="19" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2.7" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><path d="M4 5h16l-6.5 7.5V19l-3 1.5v-8L4 5Z"/></svg>
                  </button>
                </div>
<span
  class="am-resize-handle"
  role="separator"
  :aria-label="`Resize ${col.label} column`"
  @pointerdown.stop.prevent="resizeStart($event, col.field)"

                  @dragstart.stop.prevent></span>
              </th>
<th class="am-action-head">Actions</th>
            </tr>
          </thead>

          <tbody>
            <tr v-if="loading && !employees.length">
              <td colspan="8" class="am-empty">
                Loading employee list...
              </td>
            </tr>

            <tr v-else-if="!visibleRows.length">
              <td colspan="8" class="am-empty">
                No employees match the selected filters.
              </td>
            </tr>

            <tr
              v-for="row in visibleRows"
              :key="row.employee_id"
              :class="{ 'am-row-dirty': dirty(row) }"
            >
              <template v-for="col in columns" :key="col.field">
<td v-if="col.field === 'employee_name'" class="am-employee">
                {{ row.employee_name }}
                <span
                  v-if="dirty(row)"
                  class="am-changed-mark"
                  title="Unsaved change"
                ></span>
              </td>
<td v-else-if="col.field === 'department'" class="am-dept">{{ row.department }}</td>
<td v-else-if="col.field === 'status'">
                <div class="am-pa-group">
                  <button
                    type="button"
                    class="am-pa-present"
                    :class="{ selected: row.status === 'Present' }"
                    :aria-pressed="row.status === 'Present'"
                    :aria-label="`Present for ${row.employee_name}`"
                    :disabled="!canEdit || busy"
                    @click="openAttendanceDrawer(row, 'Present')"
                  >
                    <i class="pi pi-check"></i> P
                  </button>

                  <button
                    type="button"
                    class="am-pa-absent"
                    :class="{ selected: row.status === 'Absent' }"
                    :aria-pressed="row.status === 'Absent'"
                    :aria-label="`Absent for ${row.employee_name}`"
                    :disabled="!canEdit || busy"
                    @click="openAttendanceDrawer(row, 'Absent')"
                  >
                    <i class="pi pi-times"></i> A
                  </button>
                </div>

                <small v-if="!row.status" class="am-unrecorded">
                  Unrecorded
                </small>
              </td>
<td v-else-if="col.field === 'shift'">
                <Select
                  v-model="row.shift"
                  :options="shifts"
                  optionLabel="label"
                  optionValue="value"
                  placeholder="Choose shift"
                  appendTo="body"
                  class="am-cell-select"
                  :disabled="!canEdit || busy || row.status !== 'Present'"
                />
              </td>
<td v-else-if="col.field === 'overtime_minutes'">
                <Select
                  v-model="row.overtime_minutes"
                  :options="adjustments"
                  optionLabel="label"
                  optionValue="value"
                  appendTo="body"
                  class="am-cell-select"
                  :disabled="!canEdit || busy || row.status !== 'Present'"
                />
              </td>
<td v-else-if="col.field === 'short_leave_minutes'">
                <Select
                  v-model="row.short_leave_minutes"
                  :options="adjustments"
                  optionLabel="label"
                  optionValue="value"
                  appendTo="body"
                  class="am-cell-select"
                  :disabled="!canEdit || busy || row.status !== 'Present'"
                />
              </td>
<td v-else-if="col.field === 'net_minutes'" class="am-net">
                {{ timeLabel(netMinutes(row)) }}
              </td>
</template>
      <td class="am-row-actions">
        <button
          type="button"
          title="Edit employee"
          :aria-label="`Edit ${row.employee_name}`"
          :disabled="!canManageEmployees || busy || employeeEditorBusy || !token"
          @click.stop="openEmployeeEdit(row)"
        ><i class="pi pi-pencil"></i></button>
        <button
          type="button"
          title="Archive employee"
          :aria-label="`Archive ${row.employee_name}`"
          :disabled="!canManageEmployees || busy || employeeEditorBusy || !token"
          @click.stop="archiveEmployee(row)"
        ><i class="pi pi-trash"></i></button>
      </td>


              
            </tr>
          </tbody>
        </table>
      </div>

      <footer class="am-pagination">
        <div>
          Showing <b>{{ firstRow }}–{{ lastRow }}</b>
          of <b>{{ filteredRows.length }}</b>
        </div>

        <div class="am-page-controls">
          <span>Rows</span>

          <Select
            v-model="perPage"
            :options="pageSizes"
            appendTo="body"
            class="am-page-select"
          />

          <Button
            icon="pi pi-angle-double-left"
            outlined
            size="small"
            :disabled="actualPage === 1"
            @click="page = 1"
          />

          <Button
            icon="pi pi-angle-left"
            outlined
            size="small"
            :disabled="actualPage === 1"
            @click="page = actualPage - 1"
          />

          <span class="am-page-name">
            Page <b>{{ actualPage }}</b> / {{ pageCount }}
          </span>

          <Button
            icon="pi pi-angle-right"
            outlined
            size="small"
            :disabled="actualPage === pageCount"
            @click="page = actualPage + 1"
          />

          <Button
            icon="pi pi-angle-double-right"
            outlined
            size="small"
            :disabled="actualPage === pageCount"
            @click="page = pageCount"
          />
        </div>
      </footer>
    </section>

      <Teleport to="body">
      <div
        v-if="excelPopup.key"
        class="am-excel-backdrop"
        @click="closeExcelFilter"
      ></div>

      <div
        v-if="excelPopup.key"
        class="am-excel-popup"
        :style="{
          left: excelPopup.left + 'px',
          top: excelPopup.top + 'px',
          maxHeight: excelPopup.maxHeight + 'px'
        }"
        role="dialog"
        :aria-label="`Filter ${excelPopup.label}`"
        @keydown.esc.stop.prevent="closeExcelFilter"
      >
        <div class="am-excel-popup-title">
          <strong>{{ excelPopup.label }}</strong>
          <button
            type="button"
            aria-label="Close filter"
            @click="closeExcelFilter"
          >
            <i class="pi pi-times"></i>
          </button>
        </div>

        <div class="am-excel-sort-actions">
          <button type="button" @click="sortExcelColumn(true)">
            <i class="pi pi-sort-amount-up-alt"></i> Sort A to Z
          </button>
          <button type="button" @click="sortExcelColumn(false)">
            <i class="pi pi-sort-amount-down"></i> Sort Z to A
          </button>
        </div>

        <div class="am-excel-search">
          <i class="pi pi-search"></i>
          <input
            v-model="excelSearch"
            type="search"
            placeholder="Search values..."
            aria-label="Search filter values"
          >
        </div>

        <div class="am-excel-select-actions">
          <button type="button" @click="selectAllVisibleExcel">
            Select All
          </button>
          <button type="button" @click="excelDraft = []">
            Deselect All
          </button>
        </div>

        <div class="am-excel-values">
          <label
            v-for="option in visibleExcelOptions"
            :key="String(option)"
          >
            <input
              type="checkbox"
              :checked="excelDraft.includes(option)"
              @change="toggleExcelValue(option, $event.target.checked)"
            >
            <span>{{ option }}</span>
          </label>
          <p v-if="!visibleExcelOptions.length">
            No matching values.
          </p>
        </div>

        <div class="am-excel-footer">
          <button
            type="button"
            class="am-excel-clear"
            @click="clearExcelFilter"
          >
            Clear
          </button>
          <button
            type="button"
            class="am-excel-apply"
            @click="applyExcelFilter"
          >
            Apply
          </button>
        </div>
      </div>
    </Teleport>
  
    <Dialog
      v-model:visible="employeeEditorVisible"
      modal
      :header="employeeForm.id === null ? 'Add Employee' : 'Edit Employee'"
      :style="{ width: 'min(480px, 95vw)' }"
      :closable="!employeeEditorBusy"
      :dismissableMask="false"
    >
      <div class="am-master-form">
        <label for="am-employee-name">Employee name</label>
        <InputText
          id="am-employee-name"
          v-model="employeeForm.name"
          maxlength="255"
          :disabled="employeeEditorBusy"
        />

        <label for="am-employee-dept">Department</label>
        
<Select
  id="am-employee-dept"
  v-model="employeeForm.department"
  :options="employeeDepartments"
  editable
  filter
  showClear
  appendTo="body"
  placeholder="Select or type department"
  class="am-master-dept-select"
  :disabled="employeeEditorBusy"
/>


        <div class="am-master-buttons">
          <Button
            label="Cancel"
            severity="secondary"
            outlined
            :disabled="employeeEditorBusy"
            @click="employeeEditorVisible = false"
          />
          <Button
            :label="employeeForm.id === null ? 'Add Employee' : 'Save Employee'"
            icon="pi pi-check"
            :loading="employeeEditorBusy"
            @click="saveEmployee"
          />
        </div>

        <template v-if="employeeForm.id === null">
          <div class="am-archive-toggle">
            <button
              type="button"
              :disabled="employeeEditorBusy"
              @click="showArchived = !showArchived"
            >
              {{ showArchived ? 'Hide archived employees' :
                 `Archived employees (${archivedEmployees.length})` }}
            </button>
          </div>

          <div v-if="showArchived" class="am-archive-list">
            <div
              v-for="person in archivedEmployees"
              :key="person.id"
              class="am-archive-person"
            >
              <span>
                {{ person.employee_name }}
                <small>? {{ person.department }}</small>
              </span>
              <Button
                label="Reactivate"
                size="small"
                outlined
                :disabled="employeeEditorBusy"
                @click="reactivateEmployee(person)"
              />
            </div>
            <p v-if="!archivedEmployees.length">
              No archived employees.
            </p>
          </div>
        </template>
      </div>
    </Dialog>


    <!-- OEE Summary-style archive confirmation -->
    <Dialog
      v-model:visible="archiveDialog.open"
      modal
      class="am-oee-archive-dialog"
      :style="{ width: '440px', maxWidth: '94vw' }"
      :closable="!archiveDialog.busy"
      :closeOnEscape="!archiveDialog.busy"
      :dismissableMask="false"
    >
      <template #header>
        <div class="am-oee-archive-heading">
          <strong>Archive employee</strong>
          <span>
            {{ archiveDialog.employee?.employee_name }}
            ? {{ archiveDialog.employee?.department }}
          </span>
        </div>
      </template>

      <div class="am-oee-archive-body">
        <p>
          This removes the employee from the active
          Attendance register.
        </p>
        <p>
          Existing attendance history will be preserved,
          and the employee can be reactivated later.
        </p>
      </div>

      <template #footer>
        <Button
          label="Cancel"
          severity="secondary"
          outlined
          size="small"
          :disabled="archiveDialog.busy"
          @click="closeArchiveDialog"
        />
        <Button
          label="Archive"
          icon="pi pi-trash"
          severity="danger"
          size="small"
          :loading="archiveDialog.busy"
          @click="confirmArchiveEmployee"
        />
      </template>
    </Dialog>

  </main>
  <!-- NMTG_ATTENDANCE_PA_DRAWER_V1 -->
  <div v-if="attendanceDrawer.open" class="am-pa-backdrop"
       @click.self="closeAttendanceDrawer">
    <aside class="am-pa-panel" role="dialog" aria-modal="true"
           :aria-label="attendanceDrawer.mode === 'Present' ? 'Mark Present' : 'Mark Absent'"
           tabindex="-1" @keydown.esc="closeAttendanceDrawer">
      <header class="am-pa-head">
        <div>
          <div class="am-pa-eyebrow">WORKFORCE / DAILY ATTENDANCE</div>
          <h2>{{ attendanceDrawer.mode === 'Present' ? 'Mark Present' : 'Mark Absent' }}</h2>
          <p>{{ attendanceDrawer.employeeName }} · {{ attendanceDrawer.department }}</p>
          <div class="am-pa-head-stats">
            <span class="am-pa-date">
              <i class="pi pi-calendar"></i>
              {{ attendanceDrawer.date }}
            </span>

            <div v-if="drawerNet"
                 class="am-pa-head-net"
                 aria-live="polite">
              <span>{{ drawerNet.mode }} · Net working time</span>
              <strong>{{ drawerHours(drawerNet.minutes) }}</strong>
            </div>
          </div>
        </div>
        <button type="button" class="am-pa-close" aria-label="Close drawer"
                :disabled="attendanceDrawer.saving" @click="closeAttendanceDrawer">
          <i class="pi pi-times"></i>
        </button>
      </header>

      <div class="am-pa-scroll">
        <div class="am-pa-status" :class="attendanceDrawer.mode === 'Present' ? 'is-present' : 'is-absent'">
          <i :class="attendanceDrawer.mode === 'Present' ? 'pi pi-check-circle' : 'pi pi-times-circle'"></i>
          {{ attendanceDrawer.mode }}
        </div>

        <template v-if="attendanceDrawer.mode === 'Present'">
          <section class="am-pa-section">
            <h3>Shift &amp; timings</h3>
            <label class="am-pa-field">
              <span>Shift <b>*</b></span>
              <select v-model="attendanceDrawer.form.shift" @change="setDrawerShiftTime($event.target.value)">
                <option :value="null">Select shift</option>
                <option value="General">General · 9.5 hours</option>
                <option value="Day">Day · 8 hours</option>
                <option value="Night">Night · 8 hours</option>
              </select>
            </label>
            <div class="am-pa-grid">
              <label class="am-pa-field">
                <span>Actual IN <small>(editable)</small></span>
                <input v-model="drawerActualInClock" type="time" step="60" />
              </label>
              <label class="am-pa-field">
                <span>Actual OUT <small>(editable)</small></span>
                <input v-model="drawerActualOutClock" type="time" step="60" />
              </label>
            </div>
            <p class="am-pa-help">Times are editable. Night Shift OUT is calculated internally on the next morning, but attendance stays recorded against its selected date.</p>
            <div class="am-pa-field">
              <span>Late Coming?</span>

              <div class="am-pa-late-options"
                   role="radiogroup"
                   aria-label="Late Coming">

                <button type="button"
                        class="am-pa-late-option"
                        role="radio"
                        :class="{ 'is-selected': attendanceDrawer.form.late_coming === 0 }"
                        :aria-checked="attendanceDrawer.form.late_coming === 0"
                        @click="setDrawerLate(0)">
                  <i class="pi pi-check-circle"></i>
                  No
                </button>

                <button type="button"
                        class="am-pa-late-option"
                        role="radio"
                        :class="{ 'is-selected': attendanceDrawer.form.late_coming === 1 }"
                        :aria-checked="attendanceDrawer.form.late_coming === 1"
                        @click="setDrawerLate(1)">
                  <i class="pi pi-clock"></i>
                  Yes
                </button>

              </div>
            </div>

            <label v-if="attendanceDrawer.form.late_coming === 1"
                   class="am-pa-field">
              <span>How many minutes late? <b>*</b></span>

              <input
                v-model.number="attendanceDrawer.form.late_minutes"
                type="number"
                min="1"
                max="1440"
                step="1"
                inputmode="numeric"
                placeholder="Enter minutes, e.g. 25"
              />
            </label>

            <p v-else class="am-pa-help">
              No late coming selected. Zero late minutes will be saved automatically.
            </p>

            <div
              v-if="attendanceDrawer.form.late_coming === 1 &&
                    Number(attendanceDrawer.form.late_minutes) > 0"
              class="am-pa-field">

              <span>Late Intimation <b>*</b></span>

              <div class="am-pa-late-options"
                   role="radiogroup"
                   aria-label="Late Intimation">

                <button
                  type="button"
                  class="am-pa-late-option"
                  role="radio"
                  :class="{
                    'is-selected':
                      attendanceDrawer.form.late_intimation_status === 'Informed'
                  }"
                  :aria-checked="
                    attendanceDrawer.form.late_intimation_status === 'Informed'
                  "
                  @click="attendanceDrawer.form.late_intimation_status = 'Informed'">
                  <i class="pi pi-check-circle"></i>
                  Informed
                </button>

                <button
                  type="button"
                  class="am-pa-late-option"
                  role="radio"
                  :class="{
                    'is-selected':
                      attendanceDrawer.form.late_intimation_status === 'Uninformed'
                  }"
                  :aria-checked="
                    attendanceDrawer.form.late_intimation_status === 'Uninformed'
                  "
                  @click="attendanceDrawer.form.late_intimation_status = 'Uninformed'">
                  <i class="pi pi-exclamation-circle"></i>
                  Uninformed
                </button>

              </div>

              <p class="am-pa-help"
                 v-if="
                   attendanceDrawer.form.late_intimation_status === 'Uninformed'
                 ">
                Penalty:
                {{ Number(attendanceDrawer.form.late_minutes) + 90 }}
                minutes (late time + 90 minutes).
              </p>

              <p class="am-pa-help"
                 v-else-if="
                   attendanceDrawer.form.late_intimation_status === 'Informed'
                 ">
                No additional late-coming deduction.
              </p>

            </div>

          </section>

          <section class="am-pa-section">
            <h3>Time adjustments</h3>
            <div class="am-pa-grid">
              <label class="am-pa-field">
                <span>Overtime</span>
                <select v-model.number="attendanceDrawer.form.overtime_minutes">
                  <option v-for="m in drawerMinutes" :key="'ot-'+m" :value="m">{{ adjustmentLabel(m) }}</option>
                </select>
              </label>
              <label class="am-pa-field">
                <span>Short Leave</span>
                <select v-model.number="attendanceDrawer.form.short_leave_minutes"
                        @change="drawerShortLeaveChange">
                  <option v-for="m in drawerMinutes" :key="'sl-'+m" :value="m">{{ adjustmentLabel(m) }}</option>
                </select>
              </label>
            </div>

            <p class="am-pa-help">When both Actual IN and OUT are available, their duration is used. Manual adjustments remain recorded without double counting.</p>
          </section>

          <section
            v-if="Number(attendanceDrawer.form.short_leave_minutes) > 0 || attendanceDrawer.form.gate_pass_type !== 'None'"
            class="am-pa-section">
            <h3>Gate pass details</h3>
            <label class="am-pa-field">
              <span>Gate Pass Type <b>*</b></span>
              <select v-model="attendanceDrawer.form.gate_pass_type">
                <option value="None">No Gate Pass</option>
                <option value="Personal">For Personal Work</option>
                <option value="Company">For Company Work</option>
              </select>
            </label>
            <template v-if="attendanceDrawer.form.gate_pass_type !== 'None'">
              <div class="am-pa-grid">
                <label class="am-pa-field">
                  <span>Gate Pass OUT <b>*</b></span>
                  <input v-model="attendanceDrawer.form.gate_out_at" type="datetime-local" />
                </label>
                <label class="am-pa-field">
                  <span>Gate Pass IN <b>*</b></span>
                  <input v-model="attendanceDrawer.form.gate_in_at" type="datetime-local" />
                </label>
              </div>
              <p class="am-pa-help">
                {{ attendanceDrawer.form.gate_pass_type === 'Personal'
                  ? 'Personal gate pass duration is deducted from net working time.'
                  : 'Company gate pass duration does not reduce net working time.' }}
              </p>
            </template>
            <p v-else class="am-pa-help"><i class="pi pi-check-circle"></i> No gate pass times required.</p>
          </section>

          <section class="am-pa-section">
            <h3>Notes &amp; remarks</h3>
            <label class="am-pa-field">
              <span>HOD Notes / Reason <small>(optional)</small></span>
              <textarea v-model="attendanceDrawer.form.hod_notes" rows="2" maxlength="1000"
                        placeholder="Enter HOD notes, if any"></textarea>
            </label>
            <label class="am-pa-field">
              <span>Other Remark <small>(optional)</small></span>
              <textarea v-model="attendanceDrawer.form.remarks" rows="2" maxlength="1000"
                        placeholder="Enter additional remarks"></textarea>
            </label>
          </section>
        </template>
        <section v-else class="am-pa-section">
          <h3>Absence details</h3>
          <label class="am-pa-field">
            <span>Reason for Absence <b>*</b></span>
            <textarea v-model="attendanceDrawer.form.absence_reason" rows="5"
                      maxlength="1000" placeholder="Enter the reason for absence"></textarea>
          </label>
          <p class="am-pa-help">Absent attendance does not require shift, timings, gate pass, overtime or short leave.</p>
        </section>
      </div>

      <footer class="am-pa-footer">
        <p v-if="attendanceDrawer.error" class="am-pa-error" role="alert">
          <i class="pi pi-exclamation-circle"></i> {{ attendanceDrawer.error }}
        </p>
        <div class="am-pa-footer-actions">
          <button type="button" class="am-pa-cancel" :disabled="attendanceDrawer.saving"
                  @click="closeAttendanceDrawer">Cancel</button>
          <button type="button" class="am-pa-save" :disabled="attendanceDrawer.saving"
                  @click="saveAttendanceDrawer">
            <i :class="attendanceDrawer.saving ? 'pi pi-spin pi-spinner' : 'pi pi-check'"></i>
            {{ attendanceDrawer.saving ? 'Saving…' : 'Save Attendance' }}
          </button>
        </div>
      </footer>
    </aside>
  </div>
</template>