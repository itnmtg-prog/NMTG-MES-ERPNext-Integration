<script setup lang="ts">
import { computed } from 'vue'
const props = defineProps<{ total: number; page: number; pageSize: number }>()
const emit = defineEmits<{ change: [page: number] }>()
const pages = computed(() => Math.max(1, Math.ceil(props.total / props.pageSize)))
const start = computed(() => props.total ? (props.page - 1) * props.pageSize + 1 : 0)
const end = computed(() => Math.min(props.total, props.page * props.pageSize))
</script>
<template>
  <div class="pagination">
    <span>Showing <b>{{ start }}–{{ end }}</b> of <b>{{ total }}</b> people</span>
    <div class="pagination-actions"><button class="button small" :disabled="page <= 1" @click="emit('change', page - 1)">Previous</button><span class="page-count">Page {{ page }} of {{ pages }}</span><button class="button small" :disabled="page >= pages" @click="emit('change', page + 1)">Next</button></div>
  </div>
</template>
