'use strict';
// Optional chart loader. The reader allows fetch only inside this report's data/.
// Example: const rows = await readData('metrics.json') in an async function.
// Render failure text near the chart if the file is missing or malformed.
async function readData(filename) {
  const response = await fetch('./data/' + filename, { credentials: 'omit' });
  if (!response.ok) throw new Error('Could not read report data');
  return filename.toLowerCase().endsWith('.json') ? response.json() : response.text();
}
