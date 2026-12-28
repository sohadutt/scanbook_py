(() => {
  const base = new URL('.', document.currentScript.src);
  const badge = document.getElementById('appVersion');
  const dialog = document.createElement('dialog');
  dialog.id = 'versions';
  dialog.setAttribute('aria-labelledby', 'versionTitle');
  dialog.innerHTML = `
    <style>
      #appVersion{margin:0;padding:4px 10px;border:1px solid #74988c;border-radius:18px;
        font:600 13px system-ui;color:#e6f5ed;background:#28574d;white-space:nowrap}
      #appVersion:hover{background:#397565}
      #appVersion.available{background:#f8d999;color:#173d35}
      #versions{color:#203831;width:min(420px,92vw);max-width:92vw;padding:24px;
        border:0;border-radius:16px;box-sizing:border-box;font:15px/1.6 system-ui}
      #versions::backdrop{background:#102d2877}
      #versions h2{font:26px Georgia,serif;margin:0 0 10px}
      #versions p{margin:10px 0;color:#435d54;overflow-wrap:anywhere}
      #versions div{display:flex;flex-wrap:wrap;gap:10px;margin-top:20px}
      #versions a{padding:0;border:0;color:#15604d;text-decoration:underline}
      #versions button{font-size:14px;padding:9px 12px}
      #versions .install{background:#17634e;color:white}
      @media(max-width:500px){header{flex-wrap:wrap}#appVersion{font-size:12px;padding:4px 7px}}
    </style>
    <h2 id="versionTitle">Scanbook updates</h2>
    <strong></strong>
    <p role="status"></p>
    <a target="_blank" rel="noopener noreferrer">Version details on GitHub ↗</a>
    <div>
      <button class="install" hidden>Update</button>
      <button class="check">Check for updates</button>
      <button class="close">Close</button>
    </div>`;
  document.body.append(dialog);
  const find = selector => dialog.querySelector(selector);
  const check = find('.check'), install = find('.install'), message = find('p');
  let info, timer, busy = false;
  function show(data) {
    info = data;
    const label = `v${data.current}`;
    badge.textContent = label + (data.available ? ' · Update' : data.restart ? ' · Restart' : '');
    badge.classList.toggle('available', Boolean(data.available || data.restart));
    find('strong').textContent = `Current version: ${label}`;
    find('a').href = data.link;
    install.hidden = !data.available;
    check.hidden = !!data.restart;
    check.disabled = !!data.checking;
    if (data.restart) {
      message.textContent = `Update installed. Stop Scanbook with Ctrl+C and run ${data.restart} again.`;
    } else if (data.checking) {
      message.textContent = 'Checking GitHub for updates…';
      timer = setTimeout(() => load('version'), 1000);
    } else if (data.error) {
      message.textContent = data.error;
    } else if (data.available) {
      install.textContent = `Update to v${data.latest}`;
      message.textContent = `Version ${data.latest} is available. Save work in all tabs before updating. A restart is required.`;
    } else {
      message.textContent = `You're up to date. Latest version on GitHub: v${data.latest}.`;
    }
  }
  async function load(action) {
    clearTimeout(timer);
    busy = true;
    check.disabled = install.disabled = true;
    message.textContent = action === 'update' ? 'Installing update…' : 'Checking for updates…';
    try {
      const headers = {'X-Review':'1'};
      if (action === 'update') headers['X-Revision'] = info.revision;
      const response = await fetch(new URL(action,base), {method:action==='version'?'GET':'POST', headers});
      const data = await response.json();
      if (!response.ok) throw Error(data.error || 'Update request failed.');
      show(data);
    } catch (error) {
      message.textContent = error.message;
      check.disabled = false;
    } finally {
      busy = false;
      install.disabled = false;
    }
  }
  badge.onclick = () => dialog.showModal();
  find('.close').onclick = () => dialog.close();
  check.onclick = () => load('check-update');
  install.onclick = () => {
    if (busy || !info?.available) return;
    if (typeof unsaved === 'function' && unsaved()) {
      message.textContent = 'Save pending corrections before installing the update.';
      return;
    }
    if (confirm(`Install Scanbook v${info.latest} from GitHub? You will need to restart Scanbook.`)) {
      load('update');
    }
  };
  load('version');
})();
