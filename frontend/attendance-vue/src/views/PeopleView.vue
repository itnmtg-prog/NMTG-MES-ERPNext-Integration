<script setup lang="ts">
import { computed, ref, watch } from 'vue'
import { Building2, FileSpreadsheet, Search, SlidersHorizontal, Users } from 'lucide-vue-next'
import PersonIdentity from '../components/PersonIdentity.vue'
import Pagination from '../components/Pagination.vue'
import type { Bootstrap, Person } from '../types'
const props = defineProps<{ people: Person[]; departments: string[]; source: Bootstrap['source'] }>()
const query = ref('')
const department = ref('')
const page = ref(1)
const filtered = computed(() => props.people.filter(p => (!department.value || p.department === department.value) && `${p.name} ${p.id}`.toLowerCase().includes(query.value.trim().toLowerCase())))
const paged = computed(() => filtered.value.slice((page.value - 1) * 25, page.value * 25))
watch([query, department], () => { page.value = 1 })
</script>
<template>
  <section class="view people-view"><div class="page-heading"><div><div class="eyebrow">THE PEOPLE BEHIND EVERY DAY</div><h1>People directory</h1><p>Your active attendance roster, imported from the supplied workbook.</p></div><span class="heading-chip"><Users :size="16" />{{ people.length }} people</span></div>
    <div class="roster-banner"><div class="roster-icon"><FileSpreadsheet :size="26" /></div><div><h2>{{ source.filename }}</h2><p>{{ source.sheet }} · Names and departments preserved as supplied</p></div><div class="roster-count"><Building2 :size="19" /><strong>{{ departments.length }}</strong><span>departments</span></div></div>
    <div class="register-panel"><div class="register-heading"><div class="register-title"><h2>Active people</h2><span class="soft-badge">{{ people.length }}</span></div><span class="small-muted">Available in the daily register</span></div><div class="filter-bar"><div class="search-field"><Search :size="18" /><input v-model="query" type="search" placeholder="Search by name or ID…" aria-label="Search directory" /></div><div class="department-filter"><SlidersHorizontal :size="16" /><select v-model="department" aria-label="Directory department"><option value="">All departments</option><option v-for="dept in departments" :key="dept" :value="dept">{{ dept }}</option></select></div><span class="filter-caption">{{ filtered.length }} {{ filtered.length === 1 ? 'person' : 'people' }}</span></div>
      <div v-if="paged.length" class="table-scroll"><table class="data-table directory-table"><thead><tr><th scope="col">Person</th><th scope="col">Department</th><th scope="col">Workbook reference</th></tr></thead><tbody><tr v-for="person in paged" :key="person.id"><td><PersonIdentity :id="person.id" :name="person.name" /></td><td><span class="department-label">{{ person.department }}</span></td><td class="muted">{{ person.source_sheet }} · Row {{ person.source_row }}</td></tr></tbody></table></div><div v-else class="empty-state"><Search :size="30" /><h3>No matching people</h3><p>Try a different name or department.</p></div><Pagination :total="filtered.length" :page="page" :page-size="25" @change="page = $event" /></div>
    <div class="report-definition"><strong>About this roster</strong><p>The workbook contains names and departments, without employee/operator categories or employer-issued IDs. Active people appear in the daily register. The EMP IDs shown here are generated application references, and do not replace your existing employee numbers.</p><p v-if="source.archived_count">{{ source.archived_count }} archived {{ source.archived_count === 1 ? 'person is' : 'people are' }} retained with their attendance history. In Reports, select “Include archived people” and apply the filters to review them.</p></div>
  </section>
</template>
