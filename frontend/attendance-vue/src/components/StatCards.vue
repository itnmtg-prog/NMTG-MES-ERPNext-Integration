<script setup lang="ts">
import { Users, UserCheck, UserX, Clock3, ClockArrowDown } from 'lucide-vue-next'
import { duration } from '../utils'
defineProps<{ total: number; present: number; absent: number; overtime: number; shortLeave: number; report?: boolean }>()
</script>
<template>
  <div class="stats-grid">
    <article class="stat-card"><div class="stat-top"><span>{{ report ? 'Calendar days' : 'Total people' }}</span><Users :size="17" /></div><strong>{{ total }}</strong><span class="stat-caption">{{ report ? 'Inclusive date range' : 'Employees & operators' }}</span></article>
    <article class="stat-card"><div class="stat-top"><span>{{ report ? 'Present days' : 'Present' }}</span><UserCheck :size="17" class="green-text" /></div><strong>{{ present }}</strong><span class="stat-caption"><span class="legend-dot green"></span>{{ report ? 'Recorded person-days' : 'For the selected date' }}</span></article>
    <article class="stat-card"><div class="stat-top"><span>{{ report ? 'Absent days' : 'Absent' }}</span><UserX :size="17" class="red-text" /></div><strong>{{ absent }}</strong><span class="stat-caption"><span class="legend-dot red"></span>{{ report ? 'Recorded person-days' : 'For the selected date' }}</span></article>
    <article class="stat-card"><div class="stat-top"><span>Overtime</span><Clock3 :size="17" class="green-text" /></div><strong class="time-value">{{ duration(overtime) }}</strong><span class="stat-caption">Additional time recorded</span></article>
    <article class="stat-card"><div class="stat-top"><span>Short leave</span><ClockArrowDown :size="17" class="amber-text" /></div><strong class="time-value">{{ duration(shortLeave) }}</strong><span class="stat-caption">Time away recorded</span></article>
  </div>
</template>
