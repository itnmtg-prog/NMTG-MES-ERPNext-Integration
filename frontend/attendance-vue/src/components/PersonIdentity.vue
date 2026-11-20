<script setup lang="ts">
import { avatarColor, initials } from '../utils'
defineProps<{ id: string; name: string; compact?: boolean }>()
</script>
<template>
  <div class="person-identity">
    <span class="avatar" :class="avatarColor(id)" aria-hidden="true">{{ initials(name) }}</span>
    <div class="person-copy"><span class="person-name">{{ name }}</span><span class="person-id">{{ id }}</span></div>
  </div>
</template>
