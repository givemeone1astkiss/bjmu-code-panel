function ownerName(name) {
  return name == null || name === 'Invisible'
    ? '<span class="invisible-user">Invisible</span>'
    : esc(name);
}
function namesText(names, limit = 1) {
  if (names == null) return ownerName(null);
  if (!names.length) return '—';
  const text =
    names.slice(0, limit).map(ownerName).join(' ') +
    (names.length > limit ? ' +' + (names.length - limit) : '');
  return `<span class="who" title="${esc(names.join(' '))}">${text}</span>`;
}
