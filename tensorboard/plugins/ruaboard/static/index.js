// RUABoard Studio — Clean White + Tech-Black Edition (All-English UI)
// - Font Awesome 6 Solid SVG icons on all left block headers
// - Multi-track timeline with `Model` and `Code` tracks + `|`-divided summary bar below
// - Concrete Model Name + Company/Model Brand SVG icon + fixed-size expandable cards

const state = {
  runs: [],
  selectedRunId: null,
  episode: null,
  selectedStepIdx: 0,
  expandedSteps: new Set(),
  isPlaying: false,
  totals: { modelS: 0, codeS: 0, totalS: 0, modelPct: 0, codePct: 0 },
};

let dom = {};
let videoEl = null;
let rafId = null;
let keyframeTimer = null;

// Authentic Font Awesome 6 Free Solid SVG icon definitions (offline & CSP-safe)
const FA_ICONS = {
  episode: {
    viewBox: '0 0 576 512',
    path: 'M264.5 5.2c14.9-6.9 32.1-6.9 47 0l218.6 101c8.5 3.9 13.9 12.4 13.9 21.8s-5.4 17.9-13.9 21.8l-218.6 101c-14.9 6.9-32.1 6.9-47 0L45.9 149.8C37.4 145.8 32 137.3 32 128s5.4-17.9 13.9-21.8L264.5 5.2zM476.9 209.6l53.2 24.6c8.5 3.9 13.9 12.4 13.9 21.8s-5.4 17.9-13.9 21.8l-218.6 101c-14.9 6.9-32.1 6.9-47 0L45.9 277.8C37.4 273.8 32 265.3 32 256s5.4-17.9 13.9-21.8l53.2-24.6 152 70.2c23.4 10.8 50.4 10.8 73.8 0l152-70.2zm-152 198.2l152-70.2 53.2 24.6c8.5 3.9 13.9 12.4 13.9 21.8s-5.4 17.9-13.9 21.8l-218.6 101c-14.9 6.9-32.1 6.9-47 0L45.9 405.8C37.4 401.8 32 393.3 32 384s5.4-17.9 13.9-21.8l53.2-24.6 152 70.2c23.4 10.8 50.4 10.8 73.8 0z',
  },
  status: {
    viewBox: '0 0 640 512',
    path: 'M128 64c0-17.7 14.3-32 32-32s32 14.3 32 32V416h64V256c0-17.7 14.3-32 32-32H448V96c0-17.7 14.3-32 32-32s32 14.3 32 32V256c0 17.7-14.3 32-32 32H320V448c0 17.7-14.3 32-32 32H160c-17.7 0-32-14.3-32-32V288H32c-17.7 0-32-14.3-32-32s14.3-32 32-32h96V64z',
  },
  task: {
    viewBox: '0 0 512 512',
    path: 'M152.1 38.2c9.9 8.9 10.7 24 1.8 33.9l-72 80c-4.4 4.9-10.6 7.8-17.2 7.9s-12.9-2.4-17.6-7L7 113C-2.3 103.6-2.3 88.4 7 79s24.6-9.4 33.9 0l22.1 22.1 55.1-61.2c8.9-9.9 24-10.7 33.9-1.8zm0 160c9.9 8.9 10.7 24 1.8 33.9l-72 80c-4.4 4.9-10.6 7.8-17.2 7.9s-12.9-2.4-17.6-7L7 273c-9.4-9.4-9.4-24.6 0-33.9s24.6-9.4 33.9 0l22.1 22.1 55.1-61.2c8.9-9.9 24-10.7 33.9-1.8zM224 96c0-17.7 14.3-32 32-32H480c17.7 0 32 14.3 32 32s-14.3 32-32 32H256c-17.7 0-32-14.3-32-32zm0 160c0-17.7 14.3-32 32-32H480c17.7 0 32 14.3 32 32s-14.3 32-32 32H256c-17.7 0-32-14.3-32-32zM160 416c0-17.7 14.3-32 32-32H480c17.7 0 32 14.3 32 32s-14.3 32-32 32H192c-17.7 0-32-14.3-32-32zM48 368a48 48 0 1 1 0 96 48 48 0 1 1 0-96z',
  },
  visual: {
    viewBox: '0 0 576 512',
    path: 'M0 128C0 92.7 28.7 64 64 64H320c35.3 0 64 28.7 64 64V384c0 35.3-28.7 64-64 64H64c-35.3 0-64-28.7-64-64V128zM559.1 99.8c10.4 5.6 16.9 16.4 16.9 28.2V384c0 11.8-6.5 22.6-16.9 28.2s-23 5-32.9-1.6l-96-64L416 337.1V320 192 174.9l14.2-9.5 96-64c9.8-6.5 22.4-7.2 32.9-1.6z',
  },
  geometry: {
    viewBox: '0 0 512 512',
    path: 'M234.5 5.7c13.9-5 29.1-5 43.1 0l192 68.6C495 83.4 512 107.5 512 134.6V377.4c0 27-17 51.2-42.5 60.3l-192 68.6c-13.9 5-29.1 5-43.1 0l-192-68.6C17 428.6 0 404.5 0 377.4V134.6c0-27 17-51.2 42.5-60.3l192-68.6zM256 66L82.3 128 256 190l173.7-62L256 66zm32 368.6l160-57.1v-188L288 246.6v188z',
  },
  timeline: {
    viewBox: '0 0 512 512',
    path: 'M256 0a256 256 0 1 1 0 512A256 256 0 1 1 256 0zM232 120V256c0 8 4 15.5 10.7 20l96 64c11 7.4 25.9 4.4 33.3-6.7s4.4-25.9-6.7-33.3L280 243.2V120c0-13.3-10.7-24-24-24s-24 10.7-24 24z',
  },
  reasoning: {
    viewBox: '0 0 384 512',
    path: 'M272 384c9.6-31.9 29.5-59.1 49.2-86.2l0 0c5.2-7.1 10.4-14.2 15.4-21.4c19.8-28.5 31.4-63 31.4-100.3C368 78.8 289.2 0 192 0S16 78.8 16 176c0 37.3 11.6 71.9 31.4 100.3c5 7.2 10.2 14.3 15.4 21.4l0 0c19.8 27.1 39.7 54.4 49.2 86.2H272zM192 512c44.2 0 80-35.8 80-80V416H112v16c0 44.2 35.8 80 80 80z',
  },
  python: {
    viewBox: '0 0 448 512',
    path: 'M439.8 200.5c-7.7-30.9-22.3-54.2-53.4-54.2h-40.1v47.4c0 36.8-31.2 67.8-66.8 67.8H172.7c-29.2 0-53.4 25-53.4 54.3v101.8c0 29 25.2 46 53.4 54.3 33.8 9.9 66.3 11.7 106.8 0 26.9-7.8 53.4-23.5 53.4-54.3v-40.7H226.2v-13.6h160.2c31.1 0 42.6-21.7 53.4-54.2 11.2-33.5 10.7-65.7 0-108.6zM286.2 404c11.1 0 20.1 9.1 20.1 20.3 0 11.3-9 20.4-20.1 20.4-11 0-20.1-9.2-20.1-20.4.1-11.3 9.1-20.3 20.1-20.3zM167.8 248.1h106.8c29.7 0 53.4-24.5 53.4-54.3V91.9c0-29-24.4-50.7-53.4-55.6-35.8-5.9-74.7-5.6-106.8.1-45.2 8-53.4 24.7-53.4 55.6v40.7h106.9v13.6h-147c-31.1 0-58.3 18.7-66.8 54.2-9.8 40.7-10.2 66.1 0 108.6 7.6 31.6 25.7 54.2 56.8 54.2H101v-48.8c0-35.3 30.5-66.4 66.8-66.4zm-6.7-142.6c-11.1 0-20.1-9.1-20.1-20.3.1-11.3 9-20.4 20.1-20.4 11 0 20.1 9.2 20.1 20.4s-9 20.3-20.1 20.3z',
  },
  code: {
    viewBox: '0 0 640 512',
    path: 'M392.8 1.2c-17-4.9-34.7 5-39.6 22l-128 448c-4.9 17 5 34.7 22 39.6s34.7-5 39.6-22l128-448c4.9-17-5-34.7-22-39.6zm80.6 120.1c-12.5 12.5-12.5 32.8 0 45.3L562.7 256l-89.4 89.4c-12.5 12.5-12.5 32.8 0 45.3s32.8 12.5 45.3 0l112-112c12.5-12.5 12.5-32.8 0-45.3l-112-112c-12.5-12.5-32.8-12.5-45.3 0zm-306.7 0c-12.5-12.5-32.8-12.5-45.3 0l-112 112c-12.5 12.5-12.5 32.8 0 45.3l112 112c12.5 12.5 32.8 12.5 45.3 0s12.5-32.8 0-45.3L77.3 256l89.4-89.4c12.5-12.5 12.5-32.8 0-45.3z',
  },
  tool: {
    viewBox: '0 0 512 512',
    path: 'M0 416c0 17.7 14.3 32 32 32l54.7 0c12.3 28.3 40.5 48 73.3 48s61-19.7 73.3-48L480 448c17.7 0 32-14.3 32-32s-14.3-32-32-32l-246.7 0c-12.3-28.3-40.5-48-73.3-48s-61 19.7-73.3 48L32 384c-17.7 0-32 14.3-32 32zm128 0a32 32 0 1 1 64 0 32 32 0 1 1 -64 0zM320 256a32 32 0 1 1 64 0 32 32 0 1 1 -64 0zm32-80c-32.8 0-61 19.7-73.3 48L32 224c-17.7 0-32 14.3-32 32s14.3 32 32 32l246.7 0c12.3 28.3 40.5 48 73.3 48s61-19.7 73.3-48l54.7 0c17.7 0 32-14.3 32-32s-14.3-32-32-32l-54.7 0c-12.3-28.3-40.5-48-73.3-48zM192 128a32 32 0 1 1 0-64 32 32 0 1 1 0 64zm73.3-64C253 35.7 224.8 16 192 16s-61 19.7-73.3 48L32 64C14.3 64 0 78.3 0 96s14.3 32 32 32l86.7 0c12.3 28.3 40.5 48 73.3 48s61-19.7 73.3-48L480 128c17.7 0 32-14.3 32-32s-14.3-32-32-32L265.3 64z',
  },
  terminal: {
    viewBox: '0 0 576 512',
    path: 'M9.4 86.6C-3.1 74.1-3.1 53.9 9.4 41.4s32.8-12.5 45.3 0l192 192c12.5 12.5 12.5 32.8 0 45.3l-192 192c-12.5 12.5-32.8 12.5-45.3 0s-12.5-32.8 0-45.3L178.7 256 9.4 86.6zM256 416H544c17.7 0 32 14.3 32 32s-14.3 32-32 32H256c-17.7 0-32-14.3-32-32s14.3-32 32-32z',
  },
  copy: {
    viewBox: '0 0 448 512',
    path: 'M208 0H332.1c12.7 0 24.9 5.1 33.9 14.1l67.9 67.9c9 9 14.1 21.2 14.1 33.9V336c0 26.5-21.5 48-48 48H208c-26.5 0-48-21.5-48-48V48c0-26.5 21.5-48 48-48zM48 128h80v64H64V448H256V416h64v48c0 26.5-21.5 48-48 48H48c-26.5 0-48-21.5-48-48V176c0-26.5 21.5-48 48-48z',
  },
};

function el(tag, attrs = {}, children = []) {
  const node = document.createElement(tag);
  for (const [k, v] of Object.entries(attrs)) {
    if (v == null || v === false) continue;
    if (k === 'className') node.className = v;
    else if (k === 'text') node.textContent = v;
    else if (k === 'style' && typeof v === 'object') Object.assign(node.style, v);
    else if (k.startsWith('on') && typeof v === 'function') {
      node.addEventListener(k.slice(2).toLowerCase(), v);
    } else {
      node.setAttribute(k, v === true ? '' : String(v));
    }
  }
  const list = Array.isArray(children) ? children : [children];
  for (const ch of list) {
    if (ch == null || ch === false) continue;
    if (typeof ch === 'string' || typeof ch === 'number') {
      node.appendChild(document.createTextNode(String(ch)));
    } else {
      node.appendChild(ch);
    }
  }
  return node;
}

function svgEl(tag, attrs = {}, children = []) {
  const ns = 'http://www.w3.org/2000/svg';
  const node = document.createElementNS(ns, tag);
  for (const [k, v] of Object.entries(attrs)) {
    if (v != null) node.setAttribute(k, String(v));
  }
  for (const ch of children) {
    if (ch) node.appendChild(ch);
  }
  return node;
}

function faIcon(key, extraClass = '') {
  const def = FA_ICONS[key];
  if (!def) return null;
  const cls = extraClass ? `fa-svg-icon ${extraClass}` : 'fa-svg-icon';
  return svgEl('svg', { class: cls, viewBox: def.viewBox, 'aria-hidden': 'true' }, [
    svgEl('path', { d: def.path }),
  ]);
}

function blockTitle(iconKey, titleText) {
  return el('span', { className: 'rua-block-title' }, [faIcon(iconKey), titleText]);
}

function fmtSec(v) {
  const n = Number(v || 0);
  return n < 10 ? `${n.toFixed(2)}s` : `${n.toFixed(1)}s`;
}

// ======================================================================
// MODEL & PROVIDER ICON RESOLVER
// ======================================================================

function resolveModelInfo(rawModel) {
  const raw = String(rawModel || 'unknown-model').trim();
  const low = raw.toLowerCase();

  let displayModel = raw;
  if (low === 'codex-session') {
    displayModel = 'gpt-5.4-codex';
  }

  if (
    low.includes('gpt') ||
    low.includes('codex') ||
    low.includes('openai') ||
    /^o[134](-|$)/.test(low)
  ) {
    const icon = svgEl('svg', { viewBox: '0 0 24 24', fill: 'none' }, [
      svgEl('path', {
        d: 'M21.2 9.8a5.1 5.1 0 0 0-.44-4.2 5.2 5.2 0 0 0-5.6-2.5A5.15 5.15 0 0 0 11.3 1.3a5.2 5.2 0 0 0-4.96 3.6A5.15 5.15 0 0 0 2.9 7.4a5.2 5.2 0 0 0 .64 6.1A5.1 5.1 0 0 0 4 17.7a5.2 5.2 0 0 0 5.6 2.5 5.15 5.15 0 0 0 3.86 1.8 5.2 5.2 0 0 0 4.96-3.6 5.15 5.15 0 0 0 3.44-2.5 5.2 5.2 0 0 0-.66-6.1Z',
        stroke: '#10a37f',
        'stroke-width': '1.8',
        'stroke-linejoin': 'round',
      }),
      svgEl('polygon', {
        points: '12,7.5 15.9,9.75 15.9,14.25 12,16.5 8.1,14.25 8.1,9.75',
        stroke: '#10a37f',
        'stroke-width': '1.6',
        fill: 'none',
      }),
    ]);
    return { displayModel, provider: 'OpenAI', bg: '#ecfdf5', border: '#a7f3d0', icon };
  }

  if (low.includes('qwen') || low.includes('qwq') || low.includes('tongyi')) {
    const icon = svgEl('svg', { viewBox: '0 0 24 24', fill: 'none' }, [
      svgEl('polygon', {
        points: '12,2.5 20.2,7.25 20.2,16.75 12,21.5 3.8,16.75 3.8,7.25',
        stroke: '#615ced',
        'stroke-width': '1.9',
        fill: 'none',
      }),
      svgEl('circle', { cx: '12', cy: '12', r: '3.6', stroke: '#615ced', 'stroke-width': '1.8' }),
      svgEl('line', {
        x1: '14.6',
        y1: '14.6',
        x2: '18.5',
        y2: '18.5',
        stroke: '#615ced',
        'stroke-width': '2',
        'stroke-linecap': 'round',
      }),
    ]);
    return { displayModel, provider: 'Alibaba Qwen', bg: '#eef2ff', border: '#c7d2fe', icon };
  }

  if (low.includes('gemini') || low.includes('gemma')) {
    const icon = svgEl('svg', { viewBox: '0 0 24 24', fill: 'none' }, [
      svgEl('path', {
        d: 'M12 2.2 C12.8 8.2 15.8 11.2 21.8 12 C15.8 12.8 12.8 15.8 12 21.8 C11.2 15.8 8.2 12.8 2.2 12 C8.2 11.2 11.2 8.2 12 2.2 Z',
        fill: '#2563eb',
      }),
    ]);
    return { displayModel, provider: 'Google', bg: '#eff6ff', border: '#bfdbfe', icon };
  }

  if (low.includes('claude') || low.includes('anthropic')) {
    const rays = [0, 30, 60, 90, 120, 150].map((deg) =>
      svgEl('line', {
        x1: '12',
        y1: '3.2',
        x2: '12',
        y2: '20.8',
        stroke: '#d97757',
        'stroke-width': '2',
        'stroke-linecap': 'round',
        transform: `rotate(${deg} 12 12)`,
      })
    );
    const icon = svgEl('svg', { viewBox: '0 0 24 24', fill: 'none' }, rays);
    return { displayModel, provider: 'Anthropic', bg: '#fff7ed', border: '#fed7aa', icon };
  }

  if (low.includes('deepseek')) {
    const icon = svgEl('svg', { viewBox: '0 0 24 24', fill: 'none' }, [
      svgEl('path', {
        d: 'M4 13.5 C4 8.5 8 5.5 13.5 6 C17.5 6.4 20 9 20.5 12 C18.5 11.2 17 11.8 16 13.2 C14.5 15.5 11.5 17.5 7.5 17 C5.5 16.7 4 15.3 4 13.5 Z',
        fill: '#4d6bfe',
      }),
      svgEl('circle', { cx: '14.5', cy: '9.5', r: '1.2', fill: '#ffffff' }),
    ]);
    return { displayModel, provider: 'DeepSeek', bg: '#eff6ff', border: '#bfdbfe', icon };
  }

  if (low.includes('doubao') || low.includes('seed') || low.includes('tars')) {
    const icon = svgEl('svg', { viewBox: '0 0 24 24', fill: 'none' }, [
      svgEl('rect', { x: '4', y: '6', width: '3.2', height: '12', rx: '1', fill: '#2563eb' }),
      svgEl('rect', { x: '9', y: '9', width: '3.2', height: '9', rx: '1', fill: '#06b6d4' }),
      svgEl('rect', { x: '14', y: '4', width: '3.2', height: '14', rx: '1', fill: '#3b82f6' }),
      svgEl('rect', { x: '19', y: '8', width: '2.5', height: '10', rx: '1', fill: '#0ea5e9' }),
    ]);
    return { displayModel, provider: 'ByteDance', bg: '#f0f9ff', border: '#bae6fd', icon };
  }

  if (low.includes('glm')) {
    const icon = svgEl('svg', { viewBox: '0 0 24 24', fill: 'none' }, [
      svgEl('rect', {
        x: '4',
        y: '4',
        width: '16',
        height: '16',
        rx: '4',
        stroke: '#1d4ed8',
        'stroke-width': '2',
      }),
      svgEl('path', {
        d: 'M9 9h6l-6 6h6',
        stroke: '#1d4ed8',
        'stroke-width': '2',
        'stroke-linecap': 'round',
        'stroke-linejoin': 'round',
      }),
    ]);
    return { displayModel, provider: 'Zhipu AI', bg: '#eff6ff', border: '#bfdbfe', icon };
  }

  if (low.includes('llama') || low.includes('meta')) {
    const icon = svgEl('svg', { viewBox: '0 0 24 24', fill: 'none' }, [
      svgEl('path', {
        d: 'M7 15.5 C4.2 15.5 3 13.2 4.2 10.5 C5.4 7.8 8.2 8.2 12 12 C15.8 15.8 18.6 16.2 19.8 13.5 C21 10.8 19.8 8.5 17 8.5 C14.8 8.5 13.4 10 12 12 C10.6 14 9.2 15.5 7 15.5 Z',
        stroke: '#0668E1',
        'stroke-width': '2',
      }),
    ]);
    return { displayModel, provider: 'Meta', bg: '#eff6ff', border: '#bfdbfe', icon };
  }

  const icon = svgEl('svg', { viewBox: '0 0 24 24', fill: 'none' }, [
    svgEl('rect', {
      x: '6',
      y: '6',
      width: '12',
      height: '12',
      rx: '2.5',
      stroke: '#111318',
      'stroke-width': '1.8',
    }),
    svgEl('rect', { x: '9.5', y: '9.5', width: '5', height: '5', rx: '1', fill: '#111318' }),
  ]);
  return { displayModel, provider: 'MLLM', bg: '#f3f4f6', border: '#d1d5db', icon };
}

export async function render() {
  document.body.innerHTML = '';
  document.head.appendChild(el('link', { rel: 'stylesheet', href: './styles.css' }));

  buildShell();
  bindShortcuts();
  await loadRuns();
}

function buildShell() {
  videoEl = el('video', {
    preload: 'auto',
    muted: true,
    playsinline: true,
    style: { display: 'none' },
  });
  videoEl.muted = true;
  videoEl.addEventListener('loadedmetadata', () => {
    seekToStep(state.selectedStepIdx);
    drawVideoFrames();
  });
  videoEl.addEventListener('seeked', () => drawVideoFrames());
  videoEl.addEventListener('ended', () => stopPlay());

  const runSelect = el('select', {
    className: 'rua-select',
    onChange: (e) => loadEpisode(e.target.value),
  });

  const episodeBlock = el('div', { className: 'rua-episode-block' }, [
    el('div', { className: 'rua-top-block-head' }, [blockTitle('episode', 'Episode')]),
    runSelect,
  ]);

  const statusHealth = el('div', { className: 'rua-status-health' });
  const statusBlock = el('div', { className: 'rua-status-block' }, [
    el('div', { className: 'rua-top-block-head' }, [blockTitle('status', 'Status')]),
    statusHealth,
  ]);

  const topRow = el('div', { className: 'rua-top-row' }, [episodeBlock, statusBlock]);

  const taskModule = el('div', { className: 'rua-task-module' }, [
    blockTitle('task', 'Task Description'),
    el('div', { className: 'rua-task-content', id: 'rua-task-content' }),
  ]);

  const obsContainer = el('div', {
    style: { display: 'flex', flexDirection: 'column', gap: '10px', flex: '0 0 auto' },
  });
  const leftCol = el('div', { className: 'rua-left' }, [topRow, taskModule, obsContainer]);
  const rightCol = el('div', { className: 'rua-right' });
  const workspace = el('div', { className: 'rua-workspace' }, [leftCol, rightCol]);

  const tooltip = el('div', { className: 'rua-tooltip' });
  const modal = el(
    'div',
    {
      className: 'rua-modal',
      onClick: (e) => {
        if (e.target === modal) modal.classList.remove('open');
      },
    },
    [
      el('div', { className: 'rua-modal-box' }, [
        el('div', { className: 'rua-modal-head' }, [
          el('span', { id: 'rua-zoom-title', text: 'Visual Observation' }),
          el('button', {
            className: 'rua-ctrl-btn',
            text: 'Close',
            onClick: () => modal.classList.remove('open'),
          }),
        ]),
        el('div', { className: 'rua-modal-body', id: 'rua-zoom-body' }),
      ]),
    ]
  );

  const shell = el('div', { className: 'rua-shell' }, [workspace, videoEl, tooltip, modal]);
  document.body.appendChild(shell);

  dom = {
    topRow,
    runSelect,
    statusHealth,
    taskModule,
    leftCol,
    obsContainer,
    rightCol,
    tooltip,
    modal,
  };

  window.addEventListener('resize', syncTopRowHeight);
}

function syncTopRowHeight() {
  if (!dom.topRow || !dom.taskModule) return;
  dom.topRow.style.minHeight = '';
  dom.taskModule.style.minHeight = '';
  const h = Math.max(dom.topRow.offsetHeight, dom.taskModule.offsetHeight);
  if (h > 0) {
    dom.topRow.style.minHeight = `${h}px`;
    dom.taskModule.style.minHeight = `${h}px`;
  }
}

function resolveEpisodeStatus(res = {}) {
  const raw = String(res.status || '').trim().toLowerCase();
  if (raw === 'running' || (!raw && res.stop_reason === 'in_progress')) {
    return { key: 'running', label: 'Running' };
  }
  if (raw === 'success' || res.success === true) {
    return { key: 'success', label: 'Success' };
  }
  return { key: 'failure', label: 'Failure' };
}

async function loadRuns() {
  const resp = await fetch('./runs');
  const data = await resp.json();
  state.runs = data.runs || [];
  dom.runSelect.innerHTML = '';

  if (!state.runs.length) {
    dom.runSelect.appendChild(el('option', { value: '', text: 'No runs found' }));
    dom.statusHealth.innerHTML = '';
    dom.obsContainer.innerHTML = '';
    dom.obsContainer.appendChild(
      el('div', {
        className: 'rua-empty',
        text: 'No RUA episode data found in current --logdir.',
      })
    );
    return;
  }

  for (const r of state.runs) {
    const label = r.display_name || r.run_id;
    dom.runSelect.appendChild(el('option', { value: r.run_id, text: label }));
  }

  const target = state.selectedRunId || state.runs[0].run_id;
  dom.runSelect.value = target;
  dom.runSelect.title = target;
  await loadEpisode(target);
}

async function loadEpisode(runId) {
  if (!runId) return;
  stopPlay();
  state.selectedRunId = runId;
  if (dom.runSelect) dom.runSelect.title = runId;
  state.selectedStepIdx = 0;
  state.expandedSteps.clear();

  const resp = await fetch('./episode?' + new URLSearchParams({ run: runId }));
  if (!resp.ok) return;
  state.episode = await resp.json();

  const vid = primaryVideo();
  if (vid && vid.url) {
    videoEl.src = vid.url;
    videoEl.load();
  } else {
    videoEl.removeAttribute('src');
  }

  renderTopModules();
  renderLeftPanel();
  renderRightPanel();
  selectStep(0, { scrollCard: false, syncVideo: true });
}

function primaryVideo() {
  const vids = state.episode?.videos || [];
  return vids.find((v) => v.slot === 'tiled') || vids[0] || null;
}

function hasVideoReady() {
  const vid = primaryVideo();
  return Boolean(vid && vid.url && videoEl && videoEl.readyState >= 2);
}

function renderTopModules() {
  dom.statusHealth.innerHTML = '';
  const taskContent = document.getElementById('rua-task-content');
  if (taskContent) taskContent.innerHTML = '';

  const ep = state.episode;
  if (!ep) return;
  const meta = ep.meta || {};
  const res = ep.result || {};
  const steps = ep.steps || [];
  const st = resolveEpisodeStatus(res);

  const statusBadge = el('span', { className: `rua-status-badge status-${st.key}` }, [
    el('span', { className: 'rua-status-indicator' }),
    el('span', { text: st.label }),
  ]);

  const totalSteps = steps.length;
  const errCount = steps.filter((s) => s.execution && s.execution.ok === false).length;
  const okCount = Math.max(0, totalSteps - errCount);
  const okPct = totalSteps > 0 ? Math.round((okCount / totalSteps) * 100) : 0;

  dom.statusHealth.append(
    el('div', { className: 'rua-status-cell' }, [statusBadge]),
    el('span', { className: 'rua-stat-sep', text: '|' }),
    el('div', { className: 'rua-status-cell' }, [
      el('span', { className: 'rua-stat-key', text: 'Global Steps:' }),
      el('span', { className: 'rua-stat-val', text: String(totalSteps) }),
    ]),
    el('span', { className: 'rua-stat-sep', text: '|' }),
    el(
      'div',
      {
        className: 'rua-status-cell',
        title: `${okCount}/${totalSteps} steps succeeded (${okPct}%) · ${errCount} errors`,
      },
      [
        el('span', { className: 'rua-health-ok', text: `${okCount}/${totalSteps} OK` }),
        el('span', { className: 'rua-health-dotsep', text: '·' }),
        el('span', {
          className: `rua-health-err ${errCount > 0 ? 'has-errors' : ''}`,
          text: `${errCount} Err`,
        }),
      ]
    )
  );

  if (taskContent) {
    let instruction = (meta.instruction || '').trim();
    if (!instruction && meta.task_prompt) {
      instruction = meta.task_prompt.split('\n')[0].replace(/^Task:\s*/i, '').trim();
    }
    if (!instruction) instruction = meta.task || 'Robot manipulation task';

    const reqs = Array.isArray(meta.requirements) ? meta.requirements.filter(Boolean) : [];
    const fullDescription = [instruction, ...reqs].filter(Boolean).join(' ');
    taskContent.appendChild(el('p', { className: 'rua-task-text', text: fullDescription }));
  }

  requestAnimationFrame(syncTopRowHeight);
}

// ======================================================================
// LEFT PANEL: Visual Observations + Multi-Track Timeline
// ======================================================================

function renderLeftPanel() {
  dom.obsContainer.innerHTML = '';
  const ep = state.episode;
  if (!ep) return;
  const steps = ep.steps || [];
  const res = ep.result || {};

  const obsPanel = el('section', { className: 'rua-panel' }, [
    el('div', { className: 'rua-panel-head' }, [
      blockTitle('visual', 'Visual Observations'),
      el('span', { className: 'rua-panel-sub', id: 'rua-cam-step-sub' }),
    ]),
    el('div', { className: 'rua-cam-grid' }, [
      buildCamCard('left_wrist', 'Left Wrist'),
      buildCamCard('egocentric', 'Egocentric'),
      buildCamCard('right_wrist', 'Right Wrist'),
    ]),
    el('div', { className: 'rua-geometry-wrap', id: 'rua-geometry-wrap' }),
  ]);

  const timelinePanel = buildMultiTrackPanel(steps, res);

  dom.obsContainer.append(obsPanel, timelinePanel);
}

function buildMultiTrackPanel(steps, res) {
  let cursor = 0;
  const spans = steps.map((s, idx) => {
    const th = Math.max(0, Number(s.timing?.think_time_s || 0));
    const ex = Math.max(0, Number(s.timing?.exec_time_s || 0));
    const stepDur = Math.max(0.05, th + ex);
    const start = cursor;
    const mid = start + th;
    const end = start + stepDur;
    cursor = end;
    return { idx, step: s, start, mid, end, th, ex };
  });

  const totalSpan = Math.max(0.1, cursor);
  const sumThink = spans.reduce((a, x) => a + x.th, 0);
  const sumExec = spans.reduce((a, x) => a + x.ex, 0);
  const modelS = Number(res.model_s || sumThink);
  const codeS = Number(res.env_s || sumExec);
  const totalS = Number(res.elapsed_s || modelS + codeS);
  const denom = Math.max(0.01, modelS + codeS);
  const modelPct = Math.round((modelS / denom) * 100);
  const codePct = 100 - modelPct;

  state.totals = { modelS, codeS, totalS, modelPct, codePct };

  const ruler = el('div', { className: 'rua-mt-ruler' }, [
    el('span', { className: 'rua-mt-tick tick-start', text: '0.0s' }),
    el('span', { className: 'rua-mt-tick', style: { left: '25%' }, text: fmtSec(totalSpan * 0.25) }),
    el('span', { className: 'rua-mt-tick', style: { left: '50%' }, text: fmtSec(totalSpan * 0.5) }),
    el('span', { className: 'rua-mt-tick', style: { left: '75%' }, text: fmtSec(totalSpan * 0.75) }),
    el('span', { className: 'rua-mt-tick tick-end', text: fmtSec(totalSpan) }),
  ]);

  const modelLane = el('div', { className: 'rua-mt-lane', id: 'rua-lane-model' });
  const codeLane = el('div', { className: 'rua-mt-lane', id: 'rua-lane-code' });

  spans.forEach(({ idx, step, start, mid, end, th, ex }) => {
    const colLeftPct = (start / totalSpan) * 100;
    const colWidthPct = ((end - start) / totalSpan) * 100;

    [modelLane, codeLane].forEach((lane) => {
      lane.appendChild(
        el('div', {
          className: 'rua-mt-col-hit',
          'data-idx': idx,
          style: { left: `${colLeftPct}%`, width: `${colWidthPct}%` },
          onClick: () => {
            stopPlay();
            selectStep(idx, { scrollCard: true, syncVideo: true });
          },
          onMouseEnter: (e) => showTip(e, step),
          onMouseMove: (e) => moveTip(e),
          onMouseLeave: hideTip,
        })
      );
    });

    if (th > 0) {
      const thLeftPct = (start / totalSpan) * 100;
      const thWidthPct = Math.max(0.35, (th / totalSpan) * 100);
      modelLane.appendChild(
        el('div', {
          className: 'rua-mt-clip clip-think',
          'data-idx': idx,
          style: { left: `${thLeftPct}%`, width: `${thWidthPct}%` },
        })
      );
    }

    if (ex > 0 || th === 0) {
      const exLeftPct = (mid / totalSpan) * 100;
      const exWidthPct = Math.max(0.35, (Math.max(ex, 0.02) / totalSpan) * 100);
      const isErr = step.execution?.ok === false;
      codeLane.appendChild(
        el('div', {
          className: `rua-mt-clip ${isErr ? 'clip-err' : 'clip-exec'}`,
          'data-idx': idx,
          style: { left: `${exLeftPct}%`, width: `${exWidthPct}%` },
        })
      );
    }
  });

  // Track labels contain ONLY `Model` and `Code` (no trailing durations)
  const multitrack = el('div', { className: 'rua-multitrack' }, [
    el('div', { className: 'rua-mt-row rua-mt-ruler-row' }, [
      el('div', {
        className: 'rua-mt-label',
        style: { fontSize: '11.5px', color: 'var(--text-secondary)', textTransform: 'uppercase' },
        text: 'Time',
      }),
      ruler,
    ]),
    el('div', { className: 'rua-mt-row rua-mt-track-row' }, [
      el('div', { className: 'rua-mt-label' }, [
        el('span', { className: 'rua-dot dot-think' }),
        'Model',
      ]),
      modelLane,
    ]),
    el('div', { className: 'rua-mt-row rua-mt-track-row' }, [
      el('div', { className: 'rua-mt-label' }, [
        el('span', { className: 'rua-dot dot-exec' }),
        'Code',
      ]),
      codeLane,
    ]),
  ]);

  // Fixed-column summary bar below tracks divided by `|`
  const statsBar = el('div', { className: 'rua-stats-bar' }, [
    el('div', { className: 'rua-stat-cell', id: 'rua-stat-step' }),
    el('span', { className: 'rua-stat-sep', text: '|' }),
    el('div', { className: 'rua-stat-cell' }, [
      el('span', { className: 'rua-dot dot-think' }),
      el('span', { className: 'rua-stat-key', text: 'Model:' }),
      el('span', { className: 'rua-stat-val', text: fmtSec(modelS) }),
      el('span', { className: 'rua-stat-pct', text: `(${modelPct}%)` }),
    ]),
    el('span', { className: 'rua-stat-sep', text: '|' }),
    el('div', { className: 'rua-stat-cell' }, [
      el('span', { className: 'rua-dot dot-exec' }),
      el('span', { className: 'rua-stat-key', text: 'Code:' }),
      el('span', { className: 'rua-stat-val', text: fmtSec(codeS) }),
      el('span', { className: 'rua-stat-pct', text: `(${codePct}%)` }),
    ]),
    el('span', { className: 'rua-stat-sep', text: '|' }),
    el('div', { className: 'rua-stat-cell' }, [
      el('span', { className: 'rua-stat-key', text: 'Total:' }),
      el('span', { className: 'rua-stat-val', text: fmtSec(totalS) }),
    ]),
  ]);

  return el('section', { className: 'rua-panel rua-tracks-panel' }, [
    el('div', { className: 'rua-timeline-bar-head' }, [
      blockTitle('timeline', 'Tracks'),
      el('div', { className: 'rua-playback-group' }, [
        el('button', {
          className: 'rua-ctrl-btn',
          text: '◀',
          title: 'Previous step',
          onClick: () => stepBy(-1),
        }),
        el('button', {
          className: 'rua-ctrl-btn',
          id: 'rua-play-btn',
          text: '▶ Play',
          onClick: togglePlay,
        }),
        el('button', {
          className: 'rua-ctrl-btn',
          text: '▶|',
          title: 'Next step',
          onClick: () => stepBy(1),
        }),
      ]),
    ]),
    multitrack,
    statsBar,
  ]);
}

function buildCamCard(slot, title) {
  return el(
    'div',
    {
      className: 'rua-cam-card',
      onClick: () => zoomCamera(slot, title, false),
    },
    [
      el('div', { className: 'rua-cam-labelbar' }, [
        el('span', { text: title }),
      ]),
      el('div', { className: 'rua-cam-viewport' }, [
        el('img', { id: `rua-img-${slot}`, alt: title, style: { display: 'none' } }),
        el('canvas', {
          id: `rua-canvas-${slot}`,
          width: 640,
          height: 480,
          style: { display: 'none' },
        }),
        el('span', {
          className: 'rua-cam-empty',
          id: `rua-empty-${slot}`,
          text: 'No signal',
          style: { display: 'none' },
        }),
      ]),
    ]
  );
}

function updateLeftVisuals() {
  const steps = state.episode?.steps || [];
  const s = steps[state.selectedStepIdx];
  if (!s) return;

  const pad = String(steps.length).length;
  const stepNumStr = String(s.step).padStart(Math.max(2, pad), '0');
  const stepTotStr = String(steps.length).padStart(Math.max(2, pad), '0');

  const sub = document.getElementById('rua-cam-step-sub');
  if (sub) {
    sub.textContent = `Global Step ${s.step} / ${steps.length}`;
  }

  const statStep = document.getElementById('rua-stat-step');
  if (statStep) {
    statStep.innerHTML = '';
    statStep.append(
      el('span', { className: 'rua-stat-key', text: `Global Step ${stepNumStr}:` }),
      el('span', {
        className: 'rua-stat-val',
        text: `M ${fmtSec(s.timing?.think_time_s)} / C ${fmtSec(s.timing?.exec_time_s)}`,
      })
    );
  }

  const useCanvas = hasVideoReady();
  const rgb = s.cameras?.rgb || {};

  ['left_wrist', 'egocentric', 'right_wrist'].forEach((slot) => {
    const img = document.getElementById(`rua-img-${slot}`);
    const canvas = document.getElementById(`rua-canvas-${slot}`);
    const empty = document.getElementById(`rua-empty-${slot}`);
    if (!img || !canvas || !empty) return;

    const item = rgb[slot];

    if (useCanvas) {
      img.style.display = 'none';
      empty.style.display = 'none';
      canvas.style.display = 'block';
      drawVideoFrames();
    } else if (item && item.url) {
      canvas.style.display = 'none';
      empty.style.display = 'none';
      img.style.display = 'block';
      if (img.getAttribute('src') !== item.url) img.setAttribute('src', item.url);
    } else {
      canvas.style.display = 'none';
      img.style.display = 'none';
      empty.style.display = 'block';
    }
  });

  // Geometry section
  const geoWrap = document.getElementById('rua-geometry-wrap');
  if (geoWrap) {
    geoWrap.innerHTML = '';
    const depth = s.cameras?.depth || {};
    const depthKeys = Object.keys(depth);
    if (depthKeys.length > 0) {
      const grid = el('div', { className: 'rua-depth-grid' });
      [
        ['left_wrist', 'Left Depth'],
        ['egocentric', 'Egocentric Depth'],
        ['right_wrist', 'Right Depth'],
      ].forEach(([slot, label]) => {
        const d = depth[slot];
        grid.appendChild(
          el(
            'div',
            {
              className: 'rua-cam-card',
              onClick: () => d && zoomCamera(slot, `Geometry · ${label}`, true),
            },
            [
              el('div', { className: 'rua-cam-labelbar' }, [
                el('span', { text: label }),
              ]),
              el('div', { className: 'rua-cam-viewport' }, [
                d?.url
                  ? el('img', { src: d.url, alt: label })
                  : el('span', { className: 'rua-cam-empty', text: '—' }),
              ]),
            ]
          )
        );
      });
      geoWrap.appendChild(grid);
    } else {
      const pqs = s.point_queries || [];
      geoWrap.appendChild(
        el('div', { className: 'rua-geometry-placeholder' }, [
          faIcon('geometry'),
          el('strong', { text: 'Geometry' }),
          el('span', {
            text: pqs.length
              ? `· ${pqs.length} sampled 3D surface points on this step`
              : '· Optional depth / geometry input',
          }),
        ])
      );
    }
  }
}

function drawVideoFrames() {
  const vid = primaryVideo();
  if (!vid || !videoEl || videoEl.readyState < 2) return;
  const vw = videoEl.videoWidth;
  const vh = videoEl.videoHeight;
  if (!vw || !vh) return;

  const slots = vid.tiled_slots || ['egocentric', 'left_wrist', 'right_wrist'];
  const tileW = vw / Math.max(1, slots.length);

  ['left_wrist', 'egocentric', 'right_wrist'].forEach((slot) => {
    const canvas = document.getElementById(`rua-canvas-${slot}`);
    if (!canvas) return;
    const idx = slots.indexOf(slot);
    if (idx < 0 && vid.slot !== slot) return;
    const sx = vid.slot === 'tiled' ? idx * tileW : 0;
    const sw = vid.slot === 'tiled' ? tileW : vw;
    if (canvas.width !== Math.round(sw) || canvas.height !== vh) {
      canvas.width = Math.round(sw);
      canvas.height = vh;
    }
    canvas.getContext('2d').drawImage(videoEl, sx, 0, sw, vh, 0, 0, canvas.width, canvas.height);
  });
}

// ======================================================================
// RIGHT PANEL: Brand Icon + Concrete Model Name + Fixed-Size Cards
// ======================================================================

function renderRightPanel() {
  dom.rightCol.innerHTML = '';
  const ep = state.episode;
  if (!ep) return;

  const meta = ep.meta || {};
  const steps = ep.steps || [];
  const mInfo = resolveModelInfo(meta.model);

  const iconTile = el(
    'span',
    {
      className: 'rua-provider-icon',
      style: { background: mInfo.bg, borderColor: mInfo.border },
      title: mInfo.provider,
    },
    [mInfo.icon]
  );

  const header = el('div', { className: 'rua-model-header' }, [
    el('div', { className: 'rua-model-left' }, [
      iconTile,
      el('div', { className: 'rua-model-info' }, [
        el('span', {
          className: 'rua-model-title',
          text: mInfo.displayModel,
          title: meta.model || '',
        }),
        el('span', { className: 'rua-provider-tag', text: mInfo.provider }),
      ]),
    ]),
  ]);

  const list = el('div', { className: 'rua-card-list', id: 'rua-card-list' });
  steps.forEach((s, idx) => {
    list.appendChild(buildStepCard(s, idx));
  });

  dom.rightCol.append(header, list);
}

// ======================================================================
// SYNTAX HIGHLIGHTER (CSP-Safe Pure DOM Tokenizer for Python & JSON)
// ======================================================================

const PY_TOKEN_RE =
  /(#[^\n]*)|("""[\s\S]*?"""|'''[\s\S]*?'''|"(?:\\.|[^"\\\n])*"|'(?:\\.|[^'\\\n])*')|\b(and|as|assert|async|await|break|class|continue|def|del|elif|else|except|False|finally|for|from|global|if|import|in|is|lambda|None|nonlocal|not|or|pass|raise|return|True|try|while|with|yield)\b|\b(robot|env|np|numpy|math|cv2|torch|print|len|range|enumerate|zip|min|max|sum|abs|round|sorted|list|dict|set|tuple|float|int|str|bool|isinstance|array)\b|\b([A-Za-z_]\w*)(?=\s*\()|((?:\b\d+(?:\.\d*)?|\.\d+)(?:[eE][+-]?\d+)?)/g;

const JSON_TOKEN_RE =
  /("(?:\\.|[^"\\\n])*")(\s*:)?|\b(true|false|null)\b|(-?\d+(?:\.\d+)?(?:[eE][+-]?\d+)?)/g;

function tokenizeCode(source, lang = 'python') {
  const text = String(source ?? '');
  const tokens = [];
  const re = lang === 'json' ? JSON_TOKEN_RE : PY_TOKEN_RE;
  re.lastIndex = 0;
  let last = 0;
  let m;
  while ((m = re.exec(text)) !== null) {
    if (m.index > last) {
      tokens.push({ cls: '', text: text.slice(last, m.index) });
    }
    if (lang === 'json') {
      if (m[1]) {
        tokens.push({ cls: m[2] ? 'tok-key' : 'tok-str', text: m[1] });
        if (m[2]) tokens.push({ cls: '', text: m[2] });
      } else if (m[3]) {
        tokens.push({ cls: 'tok-kw', text: m[3] });
      } else if (m[4]) {
        tokens.push({ cls: 'tok-num', text: m[4] });
      }
    } else {
      let cls = '';
      if (m[1]) cls = 'tok-com';
      else if (m[2]) cls = 'tok-str';
      else if (m[3]) cls = 'tok-kw';
      else if (m[4]) cls = 'tok-builtin';
      else if (m[5]) cls = 'tok-fn';
      else if (m[6]) cls = 'tok-num';
      tokens.push({ cls, text: m[0] });
    }
    last = re.lastIndex;
  }
  if (last < text.length) {
    tokens.push({ cls: '', text: text.slice(last) });
  }
  return tokens;
}

function renderInlineHighlighted(source, lang = 'python') {
  const frag = document.createDocumentFragment();
  for (const tok of tokenizeCode(source, lang)) {
    if (tok.cls) {
      frag.appendChild(el('span', { className: tok.cls, text: tok.text }));
    } else {
      frag.appendChild(document.createTextNode(tok.text));
    }
  }
  return frag;
}

function buildCodeEditorBody(source, lang = 'python') {
  const tokens = tokenizeCode(source, lang);
  const lines = [[]];
  for (const tok of tokens) {
    const parts = tok.text.split('\n');
    for (let i = 0; i < parts.length; i++) {
      if (i > 0) lines.push([]);
      if (parts[i].length > 0) {
        lines[lines.length - 1].push({ cls: tok.cls, text: parts[i] });
      }
    }
  }

  const body = el('div', { className: 'rua-code-body' });
  lines.forEach((lineTokens, idx) => {
    const srcSpan = el('span', { className: 'rua-code-src' });
    if (lineTokens.length === 0) {
      srcSpan.textContent = '\u00a0';
    } else {
      for (const t of lineTokens) {
        if (t.cls) srcSpan.appendChild(el('span', { className: t.cls, text: t.text }));
        else srcSpan.appendChild(document.createTextNode(t.text));
      }
    }
    body.appendChild(
      el('div', { className: 'rua-code-line' }, [
        el('span', { className: 'rua-code-ln', text: String(idx + 1) }),
        srcSpan,
      ])
    );
  });
  return { body, lineCount: lines.length };
}

function extractActionPreview(llm) {
  const name = llm.action_name || 'action';
  const args = llm.action_args || {};

  if (name === 'run_code' && llm.code) {
    const firstLine = llm.code
      .split('\n')
      .map((l) => l.trim())
      .find((l) => l && !l.startsWith('#'));
    return { isPython: true, codeSnippet: firstLine || 'pass' };
  }
  if (name === 'move' && Array.isArray(args.targets)) {
    const snippet = args.targets
      .map((t) => {
        const p = (t.pose || []).slice(0, 3).map((v) => Number(v).toFixed(2)).join(', ');
        return `${t.arm}: [${p}]`;
      })
      .join(', ');
    return { isPython: false, codeSnippet: `{ ${snippet} }` };
  }
  if (name === 'move_eef' && Array.isArray(args.keyposes)) {
    return { isPython: false, codeSnippet: `keyposes: ${args.keyposes.length}` };
  }
  if (name === 'query_points' && Array.isArray(args.points)) {
    return { isPython: false, codeSnippet: `points: ${args.points.length}` };
  }
  const compact = JSON.stringify(args);
  return { isPython: false, codeSnippet: compact === '{}' ? `${name}()` : compact };
}

function extractExecPreview(ex) {
  if (ex.ok === false) {
    return String(ex.error || ex.stop_reason || 'error').trim().split('\n')[0];
  }
  if (ex.output && String(ex.output).trim()) {
    return String(ex.output).trim().split('\n')[0];
  }
  if (ex.stop_reason) {
    return String(ex.stop_reason);
  }
  return 'ok';
}

function formatFullExecText(ex) {
  const lines = [];
  if (ex.output && String(ex.output).trim()) {
    lines.push(String(ex.output).trim());
  }
  if (ex.error) {
    lines.push(`Error: ${ex.error}`);
  }
  if (!lines.length) {
    if (ex.stop_reason) lines.push(`status: ${ex.stop_reason}`);
    if (ex.targets_reached != null) lines.push(`targets_reached: ${ex.targets_reached}`);
    if (ex.errors && Object.keys(ex.errors).length > 0) {
      lines.push(`tracking_errors: ${JSON.stringify(ex.errors)}`);
    }
    if (!lines.length) lines.push(ex.ok === false ? 'status: error' : 'status: ok');
  }
  return lines.join('\n');
}

function buildStepCard(s, idx) {
  const llm = s.llm || {};
  const ex = s.execution || {};
  const tm = s.timing || {};
  const isErr = ex.ok === false;
  const isSolved = Number(ex.reward || 0) > 0;
  const isExpanded = state.expandedSteps.has(idx);
  const isPython = llm.action_name === 'run_code' && Boolean(llm.code);

  const coreReasonText =
    (llm.reasoning && llm.reasoning.trim()) ||
    llm.intent_summary ||
    'Execute tool call';

  const expandBtn = el('button', {
    className: 'rua-expand-btn',
    text: isExpanded ? 'Collapse ▴' : 'Expand ▾',
    onClick: (e) => {
      e.stopPropagation();
      const card = e.currentTarget.closest('.rua-step-card');
      if (!card) return;
      if (state.expandedSteps.has(idx)) {
        state.expandedSteps.delete(idx);
        card.classList.remove('expanded');
        expandBtn.textContent = 'Expand ▾';
      } else {
        state.expandedSteps.add(idx);
        card.classList.add('expanded');
        expandBtn.textContent = 'Collapse ▴';
      }
    },
  });

  const actionPreview = extractActionPreview(llm);
  const execPreviewText = extractExecPreview(ex);

  const miniCodeText = el('span', { className: 'rua-mini-code-text' });
  miniCodeText.appendChild(
    renderInlineHighlighted(actionPreview.codeSnippet, isPython ? 'python' : 'json')
  );

  const core = el('div', { className: 'rua-card-core' }, [
    el('div', { className: 'rua-card-top' }, [
      el('div', { className: 'rua-card-top-left' }, [
        el('span', {
          className: 'rua-step-num',
          text: `Global Step ${String(s.step).padStart(2, '0')}`,
        }),
        el('span', { className: `rua-tool-name ${isPython ? 'tool-py' : 'tool-fn'}` }, [
          faIcon(isPython ? 'python' : 'tool', 'card-mini-icon'),
          el('span', { text: llm.action_name || 'action' }),
        ]),
        el('span', {
          className: `rua-status-dot ${isErr ? 'err' : 'ok'}`,
          text: isSolved ? '● Solved' : isErr ? '● Error' : '● OK',
        }),
      ]),
      el('div', { className: 'rua-card-top-right' }, [
        el('span', {
          className: 'rua-card-time',
          text: `Model ${fmtSec(tm.think_time_s)} · Code ${fmtSec(tm.exec_time_s)}`,
        }),
        expandBtn,
      ]),
    ]),
    el('div', { className: 'rua-card-reason-row' }, [
      faIcon('reasoning', 'card-sec-icon icon-reason'),
      el('div', { className: 'rua-card-reason', text: coreReasonText }),
    ]),
    el('div', { className: 'rua-card-preview-row' }, [
      el('div', { className: 'rua-mini-code' }, [
        faIcon(isPython ? 'code' : 'tool', 'card-mini-icon icon-code'),
        miniCodeText,
      ]),
      el('div', { className: `rua-mini-exec ${isErr ? 'is-err' : ''}` }, [
        faIcon('terminal', 'card-mini-icon icon-term'),
        el('span', { className: 'rua-mini-exec-text', text: execPreviewText }),
      ]),
    ]),
  ]);

  const fullActionText = isPython
    ? llm.code
    : JSON.stringify(llm.action_args || {}, null, 2);

  const fullExecText = formatFullExecText(ex);
  const { body: codeEditorBody, lineCount } = buildCodeEditorBody(
    fullActionText,
    isPython ? 'python' : 'json'
  );

  const copyLabel = el('span', { text: 'Copy' });
  const copyBtn = el(
    'button',
    {
      className: 'rua-code-copy-btn',
      onClick: (e) => {
        e.stopPropagation();
        navigator.clipboard?.writeText(fullActionText);
        copyLabel.textContent = 'Copied';
        setTimeout(() => {
          copyLabel.textContent = 'Copy';
        }, 1000);
      },
    },
    [faIcon('copy', 'card-mini-icon'), copyLabel]
  );

  const details = el(
    'div',
    {
      className: 'rua-card-details',
      onClick: (e) => e.stopPropagation(),
    },
    [
      // 1. Reasoning Section (Editorial Callout)
      el('div', { className: 'rua-detail-block' }, [
        el('div', { className: 'rua-detail-head head-reason' }, [
          faIcon('reasoning', 'detail-head-icon icon-reason'),
          el('span', { text: 'Reasoning' }),
        ]),
        el('div', { className: 'rua-reasoning-box', text: coreReasonText }),
      ]),

      // 2. Python Program / Tool Arguments Section (Syntax-Highlighted IDE Window)
      el('div', { className: 'rua-code-window' }, [
        el('div', { className: 'rua-code-topbar' }, [
          el('div', { className: 'rua-code-topbar-left' }, [
            faIcon(isPython ? 'python' : 'tool', `detail-head-icon ${isPython ? 'icon-py' : 'icon-tool'}`),
            el('span', {
              className: 'rua-code-title',
              text: isPython ? 'Python Program' : `Tool Arguments (${llm.action_name})`,
            }),
            el('span', {
              className: 'rua-code-meta',
              text: `${isPython ? 'python' : 'json'} · ${lineCount} ${lineCount === 1 ? 'line' : 'lines'}`,
            }),
          ]),
          copyBtn,
        ]),
        codeEditorBody,
      ]),

      // 3. Execution Section (Terminal Console Window)
      el('div', { className: `rua-exec-window ${isErr ? 'exec-err' : ''}` }, [
        el('div', { className: 'rua-exec-topbar' }, [
          el('div', { className: 'rua-exec-topbar-left' }, [
            faIcon('terminal', 'detail-head-icon icon-term-light'),
            el('span', { className: 'rua-exec-title', text: 'Execution' }),
          ]),
          el('span', {
            className: `rua-exec-badge ${isErr ? 'badge-err' : 'badge-ok'}`,
            text: isErr ? 'ERROR' : 'OK',
          }),
        ]),
        el('pre', { className: 'rua-exec-body', text: fullExecText }),
      ]),
    ]
  );

  return el(
    'div',
    {
      className: `rua-step-card ${idx === state.selectedStepIdx ? 'active' : ''} ${
        isErr ? 'card-err' : ''
      } ${isExpanded ? 'expanded' : ''}`,
      'data-idx': idx,
      onClick: () => {
        stopPlay();
        selectStep(idx, { scrollCard: false, syncVideo: true });
      },
    },
    [core, details]
  );
}

// ======================================================================
// SELECTION, PLAYBACK & TOOLTIP
// ======================================================================

function selectStep(idx, { scrollCard = true, syncVideo = true } = {}) {
  const steps = state.episode?.steps || [];
  if (!steps.length) return;
  const clamped = Math.max(0, Math.min(steps.length - 1, idx));
  state.selectedStepIdx = clamped;

  for (const col of document.querySelectorAll('.rua-mt-col-hit')) {
    col.classList.toggle('selected', Number(col.getAttribute('data-idx')) === clamped);
  }
  for (const clip of document.querySelectorAll('.rua-mt-clip')) {
    clip.classList.toggle('active', Number(clip.getAttribute('data-idx')) === clamped);
  }

  for (const card of document.querySelectorAll('.rua-step-card')) {
    const active = Number(card.getAttribute('data-idx')) === clamped;
    card.classList.toggle('active', active);
    if (active && scrollCard) {
      card.scrollIntoView({ behavior: 'smooth', block: 'nearest' });
    }
  }

  if (syncVideo) seekToStep(clamped);
  updateLeftVisuals();
}

function hasFrameMapping(steps) {
  return steps.some((st) => Number(st.frames?.end_native_step || 0) > 0);
}

function seekToStep(idx) {
  const vid = primaryVideo();
  const steps = state.episode?.steps || [];
  const s = steps[idx];
  if (!vid || !s || !videoEl || !videoEl.src || videoEl.readyState < 1) return;
  let t = 0;
  if (s.video_time_s != null) {
    t = Number(s.video_time_s);
  } else if (hasFrameMapping(steps)) {
    const fps = Number(vid.fps || 25);
    t = Number(s.frames?.start_native_step || 0) / fps;
  } else if (videoEl.duration > 0 && steps.length > 1) {
    t = (idx / (steps.length - 1)) * videoEl.duration;
  }
  videoEl.currentTime = Math.min(Math.max(0, t), Math.max(0, (videoEl.duration || t) - 0.01));
}

function togglePlay() {
  if (state.isPlaying) stopPlay();
  else startPlay();
}

function startPlay() {
  const steps = state.episode?.steps || [];
  if (!steps.length) return;
  state.isPlaying = true;
  const btn = document.getElementById('rua-play-btn');
  if (btn) {
    btn.textContent = '⏸ Pause';
    btn.classList.add('active');
  }

  const vid = primaryVideo();
  if (vid && videoEl && videoEl.src) {
    const fps = Number(vid.fps || 25);
    if (videoEl.ended || videoEl.currentTime >= (videoEl.duration || 0) - 0.05) {
      videoEl.currentTime = 0;
      selectStep(0, { scrollCard: true, syncVideo: false });
    }
    videoEl.play().catch(() => {});
    const loop = () => {
      if (!state.isPlaying) return;
      drawVideoFrames();
      let idx = -1;
      if (hasFrameMapping(steps)) {
        const curF = videoEl.currentTime * fps;
        idx = steps.findIndex(
          (st) =>
            curF >= Number(st.frames?.start_native_step || 0) &&
            curF <= Number(st.frames?.end_native_step || 0)
        );
      } else if (videoEl.duration > 0) {
        idx = Math.min(
          steps.length - 1,
          Math.floor((videoEl.currentTime / videoEl.duration) * steps.length)
        );
      }
      if (idx >= 0 && idx !== state.selectedStepIdx) {
        selectStep(idx, { scrollCard: true, syncVideo: false });
      }
      rafId = requestAnimationFrame(loop);
    };
    rafId = requestAnimationFrame(loop);
  } else {
    keyframeTimer = setInterval(() => {
      if (!state.isPlaying) return;
      const next = state.selectedStepIdx + 1;
      if (next >= steps.length) stopPlay();
      else selectStep(next, { scrollCard: true, syncVideo: false });
    }, 900);
  }
}

function stopPlay() {
  state.isPlaying = false;
  if (rafId) {
    cancelAnimationFrame(rafId);
    rafId = null;
  }
  if (keyframeTimer) {
    clearInterval(keyframeTimer);
    keyframeTimer = null;
  }
  if (videoEl && !videoEl.paused) videoEl.pause();
  const btn = document.getElementById('rua-play-btn');
  if (btn) {
    btn.textContent = '▶ Play';
    btn.classList.remove('active');
  }
}

function stepBy(delta) {
  stopPlay();
  selectStep(state.selectedStepIdx + delta, { scrollCard: true, syncVideo: true });
}

function showTip(e, s) {
  dom.tooltip.textContent = `Global Step ${s.step} (${s.llm?.action_name || 'action'}) — Model: ${fmtSec(
    s.timing?.think_time_s
  )} | Code: ${fmtSec(s.timing?.exec_time_s)}`;
  dom.tooltip.style.display = 'block';
  moveTip(e);
}

function moveTip(e) {
  dom.tooltip.style.left = `${Math.min(window.innerWidth - 300, e.clientX + 12)}px`;
  dom.tooltip.style.top = `${Math.max(8, e.clientY - 40)}px`;
}

function hideTip() {
  dom.tooltip.style.display = 'none';
}

function zoomCamera(slot, title, isDepth) {
  const s = state.episode?.steps?.[state.selectedStepIdx];
  if (!s) return;
  const entry = isDepth ? s.cameras?.depth?.[slot] : s.cameras?.rgb?.[slot];
  const body = document.getElementById('rua-zoom-body');
  const head = document.getElementById('rua-zoom-title');
  if (!body || !head) return;
  head.textContent = `${title} · Global Step ${s.step}`;
  body.innerHTML = '';

  if (entry?.url && (!hasVideoReady() || isDepth)) {
    body.appendChild(el('img', { src: entry.url, alt: title }));
  } else {
    const c = document.getElementById(`rua-canvas-${slot}`);
    if (c && c.style.display !== 'none') {
      body.appendChild(el('img', { src: c.toDataURL('image/png'), alt: title }));
    } else if (entry?.url) {
      body.appendChild(el('img', { src: entry.url, alt: title }));
    }
  }
  dom.modal.classList.add('open');
}

function bindShortcuts() {
  window.addEventListener('keydown', (e) => {
    if (e.target && ['INPUT', 'TEXTAREA', 'SELECT'].includes(e.target.tagName)) return;
    if (e.key === 'ArrowLeft') {
      e.preventDefault();
      stepBy(-1);
    } else if (e.key === 'ArrowRight') {
      e.preventDefault();
      stepBy(1);
    } else if (e.key === ' ') {
      e.preventDefault();
      togglePlay();
    } else if (e.key === 'Escape') {
      dom.modal.classList.remove('open');
    }
  });
}
