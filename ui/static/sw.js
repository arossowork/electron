// App-shell cache only; API calls always go to the network.
const C = 'electron-ui-v5', SHELL = ['./', 'md.js', 'app.js', 'chip.js', 'chipviews.js', 'app.css', 'icon.svg', 'manifest.webmanifest'];
self.addEventListener('install', e => e.waitUntil(caches.open(C).then(c => c.addAll(SHELL))));
self.addEventListener('fetch', e => {
  const u = new URL(e.request.url);
  if (u.pathname.includes('/api/')) return;
  e.respondWith(fetch(e.request).catch(() => caches.match(e.request)));
});
