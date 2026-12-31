const { spawn } = require('node:child_process');
const { readFile } = require('node:fs/promises');
const { join } = require('node:path');
const { setTimeout: delay } = require('node:timers/promises');

function webUrl(value) {
  try {
    const url = new URL(value);
    if (['http:', 'https:'].includes(url.protocol) && !url.username && !url.password) return url;
  } catch {}
  return null;
}

function downloadHeaders(headers) {
  const allowed = { 'user-agent': 'User-Agent', referer: 'Referer', origin: 'Origin' };
  const result = {};
  for (const [key, value] of Object.entries(headers || {})) {
    const name = allowed[key.toLowerCase()];
    if (typeof name !== 'string' || typeof value !== 'string' || /[\r\n\0]/.test(value)) continue;
    if ((name === 'Referer' || name === 'Origin') && !webUrl(value)) continue;
    result[name] = value;
  }
  return result;
}

function mediaRank(response, type) {
  const url = webUrl(response.url);
  if (!url || ![200, 206].includes(response.status)) return 0;
  const mime = (response.mimeType || '').toLowerCase().split(';', 1)[0].trim();
  if (['text/html', 'application/xhtml+xml', 'application/json'].includes(mime)) return 0;
  if (mime.includes('mpegurl') || /\.m3u8?$/i.test(url.pathname)) return 3;
  if (mime === 'application/dash+xml' || /\.mpd$/i.test(url.pathname)) return 3;
  if (type !== 'Media' || /\.(?:m4s|cmfv|cmfa|ts|aac)$/i.test(url.pathname)) return 0;
  if (mime.startsWith('video/') || /\.(?:mp4|webm|mkv|mov)$/i.test(url.pathname)) return 2;
  if (mime.startsWith('audio/') || /\.(?:mp3|m4a|opus|ogg|wav|flac)$/i.test(url.pathname)) return 1;
  return 0;
}

class Protocol {
  constructor(endpoint, onEvent) {
    this.socket = new WebSocket(endpoint);
    this.pending = new Map();
    this.nextId = 0;
    this.open = new Promise((resolve, reject) => {
      this.socket.addEventListener('open', resolve, { once: true });
      this.socket.addEventListener('error', reject, { once: true });
      this.socket.addEventListener('close', reject, { once: true });
    });
    this.socket.addEventListener('message', ({ data }) => {
      const message = JSON.parse(data);
      if (message.id === undefined) {
        onEvent(message);
        return;
      }
      const command = this.pending.get(message.id);
      if (!command) return;
      this.pending.delete(message.id);
      if (message.error) command.reject(new Error(message.error.message));
      else command.resolve(message.result);
    });
    this.socket.addEventListener('close', () => {
      for (const command of this.pending.values()) command.reject(new Error('Browser disconnected'));
      this.pending.clear();
    });
  }

  call(method, params = {}, sessionId) {
    if (this.socket.readyState !== WebSocket.OPEN) return Promise.reject(new Error('Browser disconnected'));
    const id = ++this.nextId;
    return new Promise((resolve, reject) => {
      this.pending.set(id, { resolve, reject });
      this.socket.send(JSON.stringify({ id, method, params, sessionId }));
    });
  }
}

async function devToolsEndpoint(profile, signal) {
  const marker = join(profile, 'DevToolsActivePort');
  while (!signal.aborted) {
    try {
      const [port, path] = (await readFile(marker, 'utf8')).trim().split(/\r?\n/);
      if (/^\d{1,5}$/.test(port) && /^\/devtools\/browser\/[a-f\d-]+$/i.test(path)) {
        return `ws://127.0.0.1:${port}${path}`;
      }
    } catch (error) {
      if (error.code !== 'ENOENT') throw error;
    }
    await delay(100, undefined, { signal });
  }
  throw signal.reason;
}

async function observe(browserPath, profile, pageUrl, interactive) {
  const controller = new AbortController();
  const { signal } = controller;
  const browser = spawn(browserPath, [
    interactive ? '--new-window' : '--headless', '--no-first-run', '--no-default-browser-check',
    '--disable-background-networking',
    '--remote-debugging-port=0', `--user-data-dir=${profile}`, 'about:blank',
  ], { stdio: 'ignore', windowsHide: !interactive });
  const exited = new Promise(resolve => {
    browser.once('error', resolve);
    browser.once('exit', resolve);
  });
  const candidates = new Map();
  const requests = new Map();
  const manifests = new Map();
  const autoAttach = {
    autoAttach: true, waitForDebuggerOnStart: true, flatten: true,
    filter: [{ type: 'iframe' }, { exclude: true }],
  };
  let protocol;
  let settleTimer;
  let finish;
  const finished = new Promise(resolve => { finish = resolve; });
  const timer = setTimeout(finish, interactive ? 90_000 : 23_000);
  const abort = () => finish();
  process.once('SIGINT', abort);
  process.once('SIGTERM', abort);

  function onEvent({ method, params, sessionId }) {
    if (!params) return;
    if (method === 'Target.attachedToTarget') {
      const child = params.sessionId;
      Promise.allSettled([
        protocol.call('Network.enable', { maxResourceBufferSize: 256 * 1024 }, child),
        protocol.call('Target.setAutoAttach', autoAttach, child),
      ]).then(() => protocol.call('Runtime.runIfWaitingForDebugger', {}, child)).catch(() => {});
      return;
    }

    const key = `${sessionId}:${params.requestId}`;
    if (method === 'Network.requestWillBeSent') {
      if (requests.size >= 2048) requests.delete(requests.keys().next().value);
      requests.set(key, params.request.method === 'GET' ? downloadHeaders(params.request.headers) : null);
    } else if (method === 'Network.responseReceived') {
      const rank = mediaRank(params.response, params.type);
      const headers = requests.get(key);
      const url = params.response.url;
      if (!rank || !headers || candidates.has(url) || candidates.size >= 32) return;
      const entry = { url, headers, rank };
      candidates.set(url, entry);
      if (rank === 3) manifests.set(key, entry);
      settleTimer ??= setTimeout(finish, 1_300);
    } else if (method === 'Network.loadingFinished' || method === 'Network.loadingFailed') {
      requests.delete(key);
      const entry = manifests.get(key);
      manifests.delete(key);
      if (entry && method === 'Network.loadingFinished') {
        protocol.call('Network.getResponseBody', { requestId: params.requestId }, sessionId).then(({ body, base64Encoded }) => {
          const text = base64Encoded ? Buffer.from(body, 'base64').toString('utf8') : body;
          if (/#EXT-X-STREAM-INF:|<MPD[\s>]/.test(text)) entry.rank = 4;
        }).catch(() => {});
      }
    }
  }

  async function navigate() {
    const endpoint = await devToolsEndpoint(profile, signal);
    protocol = new Protocol(endpoint, onEvent);
    await protocol.open;
    const { targetInfos } = await protocol.call('Target.getTargets');
    const tab = targetInfos.find(target => target.type === 'page' && target.url === 'about:blank');
    if (!tab) throw new Error('Browser did not provide a page');
    const { sessionId } = await protocol.call('Target.attachToTarget', { targetId: tab.targetId, flatten: true });
    await Promise.all([
      protocol.call('Network.enable', { maxResourceBufferSize: 256 * 1024 }, sessionId),
      protocol.call('Target.setAutoAttach', autoAttach, sessionId),
    ]);
    const reply = await protocol.call('Page.navigate', { url: pageUrl }, sessionId);
    if (reply.errorText) throw new Error('Browser could not open the page');
    await finished;
  }

  try {
    await Promise.race([navigate(), finished, exited.then(() => {
      throw new Error('Browser stopped before the probe finished');
    })]);
    return Array.from(candidates.values())
      .sort((first, second) => second.rank - first.rank)
      .slice(0, 4)
      .map(({ url, headers }) => ({ url, headers }));
  } finally {
    clearTimeout(timer);
    clearTimeout(settleTimer);
    process.removeListener('SIGINT', abort);
    process.removeListener('SIGTERM', abort);
    controller.abort();
    if (protocol) {
      protocol.call('Browser.close').catch(() => {});
      await Promise.race([exited, delay(800)]);
      protocol.socket.close();
    }
    if (browser.exitCode === null && browser.signalCode === null) {
      browser.kill();
      await Promise.race([exited, delay(300)]);
    }
  }
}

async function main() {
  const [browser, profile, page, mode] = process.argv.slice(2);
  const url = webUrl(page);
  if (!browser || !profile || !url || (mode && mode !== '--interactive')) {
    throw new Error('Invalid browser probe arguments');
  }
  process.stdout.write(JSON.stringify(await observe(browser, profile, url.href, mode === '--interactive')) + '\n');
}

main().catch(() => {
  process.stderr.write('Browser media probe failed.\n');
  process.exitCode = 1;
});
