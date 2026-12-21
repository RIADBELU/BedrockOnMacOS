'use strict';

const dialog = document.querySelector('#download-dialog');
const menuToggle = document.querySelector('.menu-toggle');
const mobileMenu = document.querySelector('#mobile-menu');
const feedURL = new URL('https://raw.githubusercontent.com/multision/blockintosh-releases/main/updates/appcast.xml');
const sparkleNS = 'http://www.andymatuschak.org/xml-namespaces/sparkle';
let releaseRequest;

function closeMenu() {
  mobileMenu.hidden = true;
  menuToggle.setAttribute('aria-expanded', 'false');
  menuToggle.setAttribute('aria-label', 'Open navigation');
}
menuToggle.addEventListener('click', () => {
  const open = menuToggle.getAttribute('aria-expanded') !== 'true';
  menuToggle.setAttribute('aria-expanded', String(open));
  menuToggle.setAttribute('aria-label', open ? 'Close navigation' : 'Open navigation');
  mobileMenu.hidden = !open;
});
mobileMenu.querySelectorAll('a').forEach(link => link.addEventListener('click', closeMenu));
window.matchMedia('(max-width: 950px)').addEventListener('change', event => {
  if (!event.matches) closeMenu();
});
document.addEventListener('keydown', event => {
  if (event.key === 'Escape' && !mobileMenu.hidden) {
    closeMenu();
    menuToggle.focus();
  }
});
document.querySelectorAll('[data-download]').forEach(button => {
  button.addEventListener('click', () => {
    closeMenu();
    dialog.showModal();
    updateDownload();
  });
});
document.querySelector('.dialog-close').addEventListener('click', () => dialog.close());
dialog.addEventListener('click', event => {
  if (event.target !== dialog) return;
  const rect = dialog.getBoundingClientRect();
  if (event.clientX < rect.left || event.clientX > rect.right || event.clientY < rect.top || event.clientY > rect.bottom) dialog.close();
});

function element(tag, text, className) {
  const node = document.createElement(tag);
  if (text) node.textContent = text;
  if (className) node.className = className;
  return node;
}

// Feed content is data: never insert release titles or remote HTML directly.
function safeURL(value, base = feedURL) {
  if (!value || !value.trim()) return null;
  try {
    const url = new URL(value, base);
    const localHTTP = url.protocol === 'http:' && url.origin === location.origin &&
      ['localhost', '127.0.0.1', '[::1]'].includes(url.hostname);
    if (url.protocol !== 'https:' && !localHTTP) return null;
    if (url.username || url.password) return null;
    if (/(^|\.)(github\.com|github\.io|githubusercontent\.com)$/i.test(url.hostname)) {
      // Only binary release assets in our public distribution repo are allowed.
      const publicAsset = url.hostname === 'github.com' &&
        /^\/multision\/blockintosh-releases\/releases\/download\/[^/]+\/[^/]+$/.test(url.pathname);
      const publicNotes = url.hostname === 'raw.githubusercontent.com' &&
        /^\/multision\/blockintosh-releases\/main\/updates\/[^/]+\.(html?|json|xml|md)$/.test(url.pathname);
      if (!publicAsset && !publicNotes) return null;
    }
    return url;
  } catch { return null; }
}

// Players install from disk images. From build 85 each release has two beside Sparkle's zip, named after it
// (scripts/release_publish.py, scripts/build-dmg.py); the feed itself only lists the zip.
function diskImages(download, build) {
  const match = /^(\/multision\/blockintosh-releases\/releases\/download\/[^/]+\/)Blockintosh-(\d[^/]*)\.zip$/.exec(download?.pathname || '');
  if (!match || !(parseFloat(build) >= 85)) return null;
  const image = name => new URL(`${match[1]}${name}-${match[2]}.dmg`, download);
  return { mac: image('Blockintosh'), intel: image('Blockintosh-Intel') };
}

async function fetchFile(url) {
  const response = await fetch(url, { cache: 'no-store', signal: AbortSignal.timeout(10000) });
  if (!response.ok) throw new Error(`HTTP ${response.status}`);
  return response;
}
function childText(node, name, namespace) {
  return Array.from(node.children).find(child => child.localName === name &&
    (!namespace || child.namespaceURI === namespace))?.textContent.trim() || '';
}
function sparkleValue(node, name) {
  return childText(node, name, sparkleNS) || node.getAttributeNS(sparkleNS, name) || '';
}

async function readReleases() {
  const response = await fetchFile(feedURL);
  const xml = new DOMParser().parseFromString(await response.text(), 'application/xml');
  if (xml.querySelector('parsererror') || xml.documentElement.localName !== 'rss' || !xml.querySelector('channel')) {
    throw new Error('Invalid update feed');
  }
  const releases = Array.from(xml.querySelectorAll('channel > item')).map(item => {
    const enclosures = Array.from(item.children).filter(child => child.localName === 'enclosure');
    const enclosure = enclosures.find(entry => {
      const os = entry.getAttributeNS(sparkleNS, 'os');
      const installer = entry.getAttributeNS(sparkleNS, 'installationType');
      return (!os || os === 'macos') && (!installer || installer === 'application');
    });
    if (!enclosure) return null;
    const published = childText(item, 'pubDate');
    const timestamp = published ? Date.parse(published) : NaN;
    if (Number.isFinite(timestamp) && timestamp > Date.now()) return null;
    const build = sparkleValue(item, 'version') || sparkleValue(enclosure, 'version');
    if (!build) return null;
    return {
      title: childText(item, 'title') || `Blockintosh ${build}`,
      version: sparkleValue(item, 'shortVersionString') || sparkleValue(enclosure, 'shortVersionString') || build,
      build,
      date: Number.isFinite(timestamp) ? new Date(timestamp) : null,
      minimumOS: sparkleValue(item, 'minimumSystemVersion'),
      download: safeURL(enclosure.getAttribute('url')),
      notesURL: safeURL(childText(item, 'releaseNotesLink', sparkleNS)),
      description: childText(item, 'description'),
    };
  }).filter(Boolean);
  releases.sort((a, b) => b.build.localeCompare(a.build, 'en', { numeric: true }));
  return releases;
}
function getReleases() {
  if (!releaseRequest) {
    releaseRequest = readReleases().catch(error => { releaseRequest = null; throw error; });
  }
  return releaseRequest;
}
async function updateDownload() {
  const status = document.querySelector('[data-download-status]');
  const link = document.querySelector('[data-release-download]');
  const intel = document.querySelector('[data-release-intel]');
  link.hidden = intel.hidden = true;
  link.removeAttribute('href');
  intel.removeAttribute('href');
  status.textContent = 'Checking for a published download…';
  try {
    const releases = await getReleases();
    // Do not silently offer an older archive if the latest item has no usable URL.
    const latest = releases[0];
    if (!latest?.download) {
      status.textContent = 'No public download is available yet. Check the changelog again once the beta is published.';
      return;
    }
    status.textContent = `Blockintosh ${latest.version} · Build ${latest.build}. Review the release notes and requirements before installing.`;
    const images = diskImages(latest.download, latest.build);
    link.href = (images?.mac || latest.download).href;
    link.textContent = images ? `Download ${latest.version} for Apple Silicon` : `Download ${latest.version} for macOS`;
    link.hidden = false;
    if (images) { intel.href = images.intel.href; intel.hidden = false; }
  } catch {
    status.textContent = 'A public download is not available right now. The release feed may not be published yet. Please try again later.';
  }
}

function renderStructuredNotes(notes, target) {
  if (!Array.isArray(notes.blocks)) throw new Error('Invalid release notes');
  if (typeof notes.summary === 'string') target.append(element('p', notes.summary, 'release-summary'));
  let list;
  for (const block of notes.blocks) {
    if (typeof block.text !== 'string') continue;
    if (block.kind === 'bullet') {
      if (!list) { list = element('ul'); target.append(list); }
      list.append(element('li', block.text));
    } else {
      list = null;
      target.append(element(block.kind === 'heading' ? 'h3' : 'p', block.text));
    }
  }
}
function renderHTMLNotes(html, target, base) {
  const parsed = new DOMParser().parseFromString(html, 'text/html');
  const allowed = new Set(['P', 'H1', 'H2', 'H3', 'H4', 'UL', 'OL', 'LI', 'PRE', 'CODE', 'STRONG', 'B', 'EM', 'I', 'BR', 'A', 'BLOCKQUOTE']);
  const drop = new Set(['SCRIPT', 'STYLE', 'IFRAME', 'OBJECT', 'EMBED', 'FORM', 'INPUT', 'BUTTON', 'SVG', 'IMG', 'LINK', 'META']);
  function copy(node, parent) {
    if (node.nodeType === Node.TEXT_NODE) { parent.append(document.createTextNode(node.textContent)); return; }
    if (node.nodeType !== Node.ELEMENT_NODE || drop.has(node.tagName)) return;
    // Hide private-repository links and their branding rather than publishing them.
    if (node.tagName === 'A' && /github/i.test(node.getAttribute('href') || '')) return;
    let destination = parent;
    if (allowed.has(node.tagName)) {
      destination = element(['H1', 'H2'].includes(node.tagName) ? 'h3' : node.tagName.toLowerCase());
      if (node.tagName === 'A') {
        const url = safeURL(node.getAttribute('href'), base);
        if (url) { destination.href = url.href; destination.rel = 'noopener noreferrer'; }
      }
      parent.append(destination);
    }
    for (const child of node.childNodes) copy(child, destination);
  }
  for (const child of parsed.body.childNodes) copy(child, target);
}
async function loadNotes(release, target) {
  try {
    if (release.notesURL) {
      // The existing release publisher emits structured JSON beside its HTML notes.
      // Sidecars on the feed host are public and support cross-origin website reads.
      if (release.notesURL.origin === feedURL.origin && /\.(html?|md)$/i.test(release.notesURL.pathname)) {
        const jsonURL = new URL(release.notesURL);
        jsonURL.pathname = jsonURL.pathname.replace(/\.[^/.]+$/, '.json');
        try {
          const notes = await (await fetchFile(jsonURL)).json();
          const fragment = document.createDocumentFragment();
          renderStructuredNotes(notes, fragment);
          target.replaceChildren(fragment);
          return;
        } catch { /* Older releases may only have HTML notes. */ }
      }
      const response = await fetchFile(release.notesURL);
      const text = await response.text();
      target.replaceChildren();
      if (/\.md$/i.test(release.notesURL.pathname)) target.append(element('pre', text));
      else renderHTMLNotes(text, target, release.notesURL);
    } else if (release.description) {
      target.replaceChildren();
      renderHTMLNotes(release.description, target, feedURL);
    } else {
      target.replaceChildren(element('p', 'No release notes were included with this update.'));
    }
  } catch {
    target.replaceChildren(element('p', 'Release notes could not be loaded. Please try again later.'));
  }
}
async function showChangelog() {
  const list = document.querySelector('#release-list');
  if (!list) return;
  const status = document.querySelector('#release-status');
  try {
    const releases = await getReleases();
    if (!releases.length) {
      status.replaceChildren(element('h2', 'No releases published yet.'), element('p', 'Release notes will appear here when the first launcher update is published.'));
      return;
    }
    status.hidden = true;
    const loading = [];
    releases.forEach(release => {
      const article = element('article', '', 'release-entry');
      const metadata = element('div', '', 'release-meta');
      metadata.append(element('span', `VERSION ${release.version} · BUILD ${release.build}`, 'card-label'));
      if (release.date) {
        const date = element('time', release.date.toLocaleDateString(undefined, { year: 'numeric', month: 'long', day: 'numeric' }));
        date.dateTime = release.date.toISOString();
        metadata.append(date);
      }
      article.append(metadata, element('h2', release.title));
      if (release.minimumOS) article.append(element('p', `Launcher requires macOS ${release.minimumOS} or later. See documentation for gameplay requirements.`, 'release-requirements'));
      const notes = element('div', '', 'release-notes');
      notes.append(element('p', 'Loading release notes…'));
      article.append(notes);
      if (release.download) {
        const download = element('a', 'Download this release', 'button secondary');
        download.href = (diskImages(release.download, release.build)?.mac || release.download).href;
        article.append(download);
      }
      list.append(article);
      loading.push(loadNotes(release, notes));
    });
    await Promise.allSettled(loading);
  } catch {
    status.replaceChildren(element('h2', 'Release notes are on their way.'), element('p', 'The public update feed is not available right now. Once updates are published, their release notes will appear here automatically.'));
  } finally {
    list.setAttribute('aria-busy', 'false');
  }
}
showChangelog();

function enableScrollMotion() {
  if (window.matchMedia('(prefers-reduced-motion: reduce)').matches ||
      !('IntersectionObserver' in window) ||
      typeof Element.prototype.animate !== 'function') return;

  const sections = document.querySelectorAll('main > *');
  const observer = new IntersectionObserver((entries, currentObserver) => {
    for (const entry of entries) {
      if (!entry.isIntersecting) continue;
      entry.target.animate(
        [
          { opacity: 0, transform: 'translateY(14px)' },
          { opacity: 1, transform: 'translateY(0)' },
        ],
        { duration: 480, easing: 'cubic-bezier(0.2, 0.7, 0.2, 1)', fill: 'both' },
      );
      currentObserver.unobserve(entry.target);
    }
  }, { threshold: 0.08, rootMargin: '0px 0px -28px 0px' });

  sections.forEach(section => observer.observe(section));
}
enableScrollMotion();

function configureHeroVideo() {
  const video = document.querySelector('.hero-background-video');
  if (!video) return;

  const motionPreference = window.matchMedia('(prefers-reduced-motion: reduce)');
  function syncPlayback() {
    if (motionPreference.matches) {
      video.pause();
      return;
    }

    const playback = video.play();
    if (playback) {
      playback.catch(error => {
        if (error.name !== 'NotAllowedError' && error.name !== 'AbortError') {
          console.warn('Hero background video could not start.', error);
        }
      });
    }
  }

  syncPlayback();
  motionPreference.addEventListener('change', syncPlayback);
}
configureHeroVideo();

function configureHeroHeader() {
  const header = document.querySelector('.site-header');
  const hero = document.querySelector('.hero-background-video')?.closest('.hero');
  if (!header || !hero) return;

  function syncAppearance() {
    header.classList.toggle('is-over-hero', hero.getBoundingClientRect().bottom > header.offsetHeight);
  }

  syncAppearance();
  window.addEventListener('scroll', syncAppearance, { passive: true });
  window.addEventListener('resize', syncAppearance);
}
configureHeroHeader();
