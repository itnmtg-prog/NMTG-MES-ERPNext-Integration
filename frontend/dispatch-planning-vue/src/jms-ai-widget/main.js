import { createApp } from 'vue';
import Widget from './Widget.vue';
import css from './widget.css?inline';

// In a Shadow DOM, our chat styles cannot collide with existing JMS CSS.
if (!document.getElementById('jms-ai-floating-widget-host')) {
  const host = document.createElement('div');
  host.id = 'jms-ai-floating-widget-host';
  host.style.cssText = 'position:fixed;inset:0;pointer-events:none;z-index:2147483000';
  document.body.appendChild(host);
  const shadow = host.attachShadow({ mode: 'open' });
  const style = document.createElement('style');
  style.textContent = css;
  shadow.appendChild(style);
  const appRoot = document.createElement('div');
  appRoot.id = 'jms-ai-chat-root';
  shadow.appendChild(appRoot);
  createApp(Widget).mount(appRoot);
}


// JMS_AI_SHADOW_SHORTCUT_V3
(() => {
  const host = document.getElementById('jms-ai-floating-widget-host');
  const shadow = host && host.shadowRoot;

  if (!shadow) return;
  if (shadow.getElementById('jms-ai-shortcut-hide-v3')) return;

  const style = document.createElement('style');
  style.id = 'jms-ai-shortcut-hide-v3';
  style.textContent =
    '.jms-ai-widget button.launcher { display: none !important; }';

  shadow.appendChild(style);

  let armedUntil = 0;

  document.addEventListener('keydown', (event) => {
    if (event.repeat || event.ctrlKey || event.metaKey) return;

    const key = String(event.key || '').toLowerCase();

    if (event.altKey && key === 'a') {
      armedUntil = Date.now() + 2500;
      event.preventDefault();
      event.stopPropagation();
      return;
    }

    if (key === 'i' && armedUntil && Date.now() <= armedUntil) {
      armedUntil = 0;

      const button =
        shadow.querySelector('.jms-ai-widget button.launcher') ||
        shadow.querySelector(
          '.jms-ai-widget button[aria-label="Minimize"]'
        );

      if (button) {
        event.preventDefault();
        event.stopPropagation();
        button.click();
      }
      return;
    }

    if (key !== 'alt' && key !== 'shift') {
      armedUntil = 0;
    }
  }, true);
})();