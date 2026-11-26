<script setup>
import { computed, nextTick, ref, watch } from 'vue';

const open = ref(false);
const busy = ref(false);
const draft = ref('');
const format = ref('auto');
const thread = ref([]);
const messageList = ref(null);
const editor = ref(null);
const error = ref('');
let counter = 0;

const canSend = computed(() => !busy.value && !!draft.value.trim());
const welcome = 'Ask about a Job Card, Work Order, WIP status or production report. I use read-only JMS data.';
const examples = [
  'What is the WIP status of JC 117740?',
  'Show details of WO W000067519',
  'How many pending CNC Job Card items are there?',
  'Generate a stage-wise pending production report'
];

function toggle() {
  open.value = !open.value;
  if (open.value) nextTick(() => editor.value?.focus());
}
function clearChat() {
  if (busy.value) return;
  thread.value = [];
  error.value = '';
  draft.value = '';
}
function toText(value) { return value === null || value === undefined ? '—' : String(value); }
function columnsOf(message) {
  return message.preview?.length ? Object.keys(message.preview[0]).slice(0, 7) : [];
}
function inputSuggestion(text) {
  draft.value = text;
  nextTick(() => editor.value?.focus());
}
async function send() {
  const question = draft.value.trim();
  if (!question || busy.value) return;
  const mode = format.value;
  thread.value.push({ id: ++counter, author: 'user', content: question });
  draft.value = '';
  busy.value = true;
  error.value = '';
  const history = thread.value.filter(x => x.author === 'user').slice(-4, -1).map(x => x.content);
  await nextTick();
  jumpToBottom();
  try {
    const response = await fetch('/api/jms-ai/ask', {
      method: 'POST',
      credentials: 'same-origin',
      headers: { 'Content-Type': 'application/json', 'X-JMS-AI-Report': '1' },
      body: JSON.stringify({ message: question, format: mode, history })
    });
    const data = await response.json();
    if (!response.ok || !data.success) throw new Error(data.error || 'Could not complete the request.');
    thread.value.push({
      id: ++counter,
      author: 'assistant',
      content: data.answer || 'Request completed.',
      kind: data.kind || 'answer',
      download_url: data.download_url,
      file_type: data.file_type,
      preview: Array.isArray(data.preview) ? data.preview : [],
      summary: data.summary || null
    });
  } catch (err) {
    thread.value.push({ id: ++counter, author: 'error', content: err.message || 'Request failed.' });
  } finally {
    busy.value = false;
    await nextTick();
    jumpToBottom();
    editor.value?.focus();
  }
}
function jumpToBottom() {
  if (messageList.value) messageList.value.scrollTop = messageList.value.scrollHeight;
}
function download(url) {
  if (typeof url !== 'string' || !url.startsWith('/api/ai-reports/download/')) return;
  window.open(url, '_blank', 'noopener,noreferrer');
}
watch(() => thread.value.length, () => nextTick(jumpToBottom));
</script>

<template>
  <div class="jms-ai-widget">
    <button v-if="!open" class="launcher" type="button" title="JMS AI Assistant" aria-label="Open JMS AI Assistant" @click="toggle">
      <span class="spark">✦</span><span>JMS AI</span>
    </button>
    <section v-else class="panel" role="dialog" aria-modal="false" aria-label="JMS AI Assistant">
      <header class="panel-header">
        <div class="identity"><span class="logo">✦</span><div><strong>JMS AI Assistant</strong><small>Reports &amp; live status</small></div></div>
        <div class="tools"><button type="button" :disabled="busy" title="New chat" aria-label="New chat" @click="clearChat">↺</button><button type="button" title="Minimize" aria-label="Minimize" @click="toggle">✕</button></div>
      </header>
      <main ref="messageList" class="messages" aria-live="polite">
        <div v-if="!thread.length" class="welcome">
          <span class="welcome-icon">✦</span><h3>What can I check in JMS?</h3><p>{{ welcome }}</p>
          <button v-for="example in examples" :key="example" class="example" type="button" @click="inputSuggestion(example)">{{ example }}</button>
        </div>
        <div v-for="item in thread" :key="item.id" class="bubble-wrap" :class="item.author">
          <div class="bubble">{{ item.content }}</div>
          <div v-if="item.author === 'assistant' && item.preview?.length" class="preview">
            <div class="preview-title">JMS Data Preview <small>First {{ item.preview.length }} rows</small></div>
            <div class="table-wrap"><table><thead><tr><th v-for="col in columnsOf(item)" :key="col">{{ col }}</th></tr></thead>
              <tbody><tr v-for="(row,index) in item.preview.slice(0,8)" :key="index"><td v-for="col in columnsOf(item)" :key="col">{{ toText(row[col]) }}</td></tr></tbody></table></div>
          </div>
          <button v-if="item.download_url" class="download" type="button" @click="download(item.download_url)">↓ Download {{ item.file_type === 'pdf' ? 'PDF' : 'Excel' }}</button>
        </div>
        <div v-if="busy" class="busy-line"><span class="spinner"></span>Checking JMS…</div>
      </main>
      <footer class="compose">
        <textarea ref="editor" v-model="draft" rows="2" maxlength="1200" :disabled="busy" placeholder="Ask about a JC, WO, status or report…" @keydown.enter.exact.prevent="send"></textarea>
        <div class="compose-footer"><label>Reply as
          <select v-model="format" :disabled="busy"><option value="auto">Chat</option><option value="xlsx">Excel</option><option value="pdf">PDF</option></select>
          </label><button type="button" class="send" :disabled="!canSend" @click="send">Send <span>➤</span></button></div>
        <p>Read-only JMS · AI can interpret requests; figures come from the database</p>
      </footer>
    </section>
  </div>
</template>
