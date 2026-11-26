<script setup lang="ts">
import {computed,ref,watch} from 'vue';
import Dialog from 'primevue/dialog';
import Button from 'primevue/button';
import InputText from 'primevue/inputtext';
const props=defineProps<{open:boolean;label:string;values:string[];selected:string[]|undefined}>();
const emit=defineEmits<{close:[];apply:[values:string[]|undefined];sort:[order:'asc'|'desc']}>();
const search=ref(''),draft=ref<string[]>([]);
watch(()=>props.open,open=>{if(open){search.value='';draft.value=[...(props.selected??props.values)]}});
const options=computed(()=>props.values.filter(v=>v.toLocaleLowerCase().includes(search.value.toLocaleLowerCase())));
function selectAll(){draft.value=[...new Set([...draft.value,...options.value])]}
function deselectAll(){draft.value=draft.value.filter(v=>!options.value.includes(v))}
</script>
<template>
<Dialog :visible="open" @update:visible="emit('close')" :header="label" modal :style="{width:'340px'}" :draggable="false" class="cnc-filter-dialog">
 <div class="cnc-filter-sort"><Button label="A → Z" severity="secondary" outlined size="small" @click="emit('sort','asc')"/><Button label="Z → A" severity="secondary" outlined size="small" @click="emit('sort','desc')"/></div>
 <InputText v-model="search" placeholder="Search values…" aria-label="Search filter values" fluid autofocus/>
 <div class="cnc-filter-select"><button @click="selectAll">Select shown</button><button @click="deselectAll">Deselect shown</button></div>
 <div class="cnc-filter-values"><label v-for="value in options" :key="value"><input type="checkbox" :value="value" v-model="draft"><span>{{value || '(Blanks)'}}</span></label><p v-if="!options.length">No matching values.</p></div>
 <template #footer><Button label="Clear column" severity="secondary" outlined @click="emit('apply',undefined)"/><Button label="Apply" @click="emit('apply',draft)"/></template>
</Dialog>
</template>
