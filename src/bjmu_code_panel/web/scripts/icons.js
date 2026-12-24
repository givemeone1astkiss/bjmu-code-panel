const $ = (id) => document.getElementById(id);
const esc = (s) =>
  String(s ?? '').replace(
    /[&<>"']/g,
    (a) => ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' })[a],
  );
const d = {
  library: 'm12 3 10 5-10 5L2 8zM2 12l10 5 10-5M2 16l10 5 10-5',
  database: 'M4 6a8 3 0 1 0 16 0 8 3 0 1 0-16 0zm0 0v12c0 4 16 4 16 0V6M4 12c0 4 16 4 16 0',
  cube: 'm12 2 9 5v10l-9 5-9-5V7zM3 7l9 5 9-5M12 12v10',
  file: 'M14 3H6a2 2 0 0 0-2 2v14a2 2 0 0 0 2 2h12a2 2 0 0 0 2-2V9l-6-6zM14 3v6h6M8 13h8M8 17h5',
  gear: 'M10.5 2h3l.6 2.4 1.85.77 2.12-1.27 2.03 2.03-1.27 2.12.77 1.85L22 10.5v3l-2.4.6-.77 1.85 1.27 2.12-2.03 2.03-2.12-1.27-1.85.77-.6 2.4h-3l-.6-2.4-1.85-.77-2.12 1.27-2.03-2.03 1.27-2.12-.77-1.85L2 13.5v-3l2.4-.6.77-1.85L3.9 5.93 5.93 3.9l2.12 1.27 1.85-.77Z M15.5 12a3.5 3.5 0 1 1-7 0 3.5 3.5 0 1 1 7 0Z',
  grid: 'M3 3h7v7H3zM14 3h7v7h-7zM3 14h7v7H3zM14 14h7v7h-7z',
  plug: 'm10 13 4-4M7.5 11.5l-3 3a3.54 3.54 0 0 0 5 5l3-3m-1-9 3-3a3.54 3.54 0 0 1 5 5l-3 3M8 16l8-8',
  history: 'M3 5v5h5M3.4 9.3a9 9 0 1 1 .7 7M12 6.8V12l3.7 2.3',
  refresh: 'M20.9 4v6h-5.8M3.1 20v-6h5.8M20.4 9.6A8.9 8.9 0 0 0 4 8M3.6 14.4A8.9 8.9 0 0 0 20 16',
  sun: 'M17 12a5 5 0 1 1-10 0 5 5 0 1 1 10 0ZM12 2v2M12 20v2M2 12h2m16 0h2M5 5l1.5 1.5m11 11L19 19M5 19l1.5-1.5m11-11L19 5',
  moon: 'M20.7 14.5A9 9 0 0 1 9.5 3.3a9 9 0 1 0 11.2 11.2Z',
  plus: 'M12 4v16M4 12h16',
  down: 'm6 9 6 6 6-6',
  up: 'm6 15 6-6 6 6',
  right: 'm9 6 6 6-6 6',
  back: 'm10 5-7 7 7 7M3 12h17',
  search: 'M17.5 10.5a7 7 0 1 1-14 0 7 7 0 0 1 14 0Zm-2 5L21 21',
  laptop:
    'M4 16V5.5A1.5 1.5 0 0 1 5.5 4h13A1.5 1.5 0 0 1 20 5.5V16M2 16h20l-1 2.5a1.7 1.7 0 0 1-1.6 1H4.6A1.7 1.7 0 0 1 3 18.5Z',
  ssh: 'M4.5 4h15A2.5 2.5 0 0 1 22 6.5v11a2.5 2.5 0 0 1-2.5 2.5h-15A2.5 2.5 0 0 1 2 17.5v-11A2.5 2.5 0 0 1 4.5 4ZM6.5 9l3 3-3 3M13 15h4.5',
  timer: 'M20.8 12A8.8 8.8 0 1 1 3.2 12a8.8 8.8 0 0 1 17.6 0ZM12 7v5l3.5 2',
  server:
    'M4 3h16q1 0 1 1v5q0 1-1 1H4q-1 0-1-1V4q0-1 1-1ZM4 14h16q1 0 1 1v5q0 1-1 1H4q-1 0-1-1v-5q0-1 1-1ZM6.4 6.5h.3m-.3 11h.3',
  chip: 'M5 5h14v14H5zM9 9h6v6H9zM9 2v3m6-3v3M9 19v3m6-3v3M2 9h3m-3 6h3m14-6h3m-3 6h3',
  monitor: 'M4.5 3.8h15q2 0 2 2v9q0 2-2 2h-15q-2 0-2-2v-9q0-2 2-2ZM8 20.5h8M12 17v3',
  x: 'M6 6l12 12M18 6 6 18',
  check: 'm4.5 12 5 5 10-10',
  copy: 'M10.5 8H19q2 0 2 2v9q0 2-2 2h-8.5q-2 0-2-2v-9q0-2 2-2ZM15 5q0-2-2-2H5q-2 0-2 2v8q0 2 2 2',
  pin: 'm14 3 7 7-4 1-4 4-.8 4.8L4.2 12l4.8-1 4-4ZM3 21l5-5',
  alert: 'M3 12a9 9 0 1 1 18 0 9 9 0 0 1-18 0Zm9-4v5m0 3.2v.1',
  info: 'M3 12a9 9 0 1 1 18 0 9 9 0 0 1-18 0Zm9 4v-5m0-3.2v.1',
  pulse: 'M2 12h5l3-8 4 16 3-8h5',
  pause: 'M8.5 5v14m7-14v14',
  folder: 'M3 18V6q0-2 2-2h5l2 3h7q2 0 2 2v9q0 2-2 2H5q-2 0-2-2Z',
  download: 'M12 3v12m-5-5 5 5 5-5M4 15v4q0 1 1 1h14q1 0 1-1v-4',
  off: 'M3 3l18 18M2 9a16 16 0 0 1 4-2m4.5-1.4A17 17 0 0 1 22 9M5 13a11 11 0 0 1 5-2m5 .2A10 10 0 0 1 19 13M8.5 17a5.8 5.8 0 0 1 7 0M12 20h.1',
  archive: 'M3 4h18v5H3zM5 9v11h14V9m-9 4h4',
  restore: 'M3 10h12a6 6 0 0 1 0 12h-3M9 4l-6 6 6 6',
  trash: 'M3 6h18M9 6V3h6v3M5 6l1 14a1 1 0 0 0 1 1h10a1 1 0 0 0 1-1l1-14M10 10v7m4-7v7',
  terminal: 'm4 6 6 6-6 6m9 0h7',
  bolt: 'M13 2 4 14h7l-1 8 10-13h-8Z',
  arrow: 'M4 12h16m-6-6 6 6-6 6',
};
function ic(k, s = 18, cl = '') {
  return `<svg width="${s}" height="${s}" class="ico ${cl}" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.85" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><path d="${d[k] || d.info}"/></svg>`;
}
document.querySelectorAll('[data-icon]').forEach((e) => (e.outerHTML = ic(e.dataset.icon)));
