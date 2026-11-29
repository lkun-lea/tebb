const tabs = [...document.querySelectorAll('[role="tab"]')];
if (tabs.length) {
  const initial = tabs.find(tab => tab.getAttribute('aria-selected') === 'true');
  function select(tab) {
    for (const t of tabs) {
      const active = t === tab;
      t.tabIndex = active ? 0 : -1;
      t.setAttribute('aria-selected', String(active));
      t.classList.toggle('current', active);
      document.getElementById(t.getAttribute('aria-controls')).hidden = !active;
    }
  }
  function restore() {
    select(tabs.find(t => '#' + t.getAttribute('aria-controls') === location.hash) || initial);
  }
  function activate(tab) {
    select(tab);
    history.replaceState(history.state, '', '#' + tab.getAttribute('aria-controls'));
    tab.focus();
  }
  for (const [i, tab] of tabs.entries()) {
    tab.addEventListener('click', () => activate(tab));
    tab.addEventListener('keydown', event => {
      const next = {ArrowRight:(i+1)%tabs.length, ArrowLeft:(i+tabs.length-1)%tabs.length,
                    Home:0, End:tabs.length-1}[event.key];
      if (next === undefined) return;
      event.preventDefault();
      activate(tabs[next]);
    });
  }
  addEventListener('hashchange', restore);
  restore();
}
document.querySelectorAll('.editorial footer button').forEach(button => button.addEventListener('click', () => {button.closest('article').querySelector('output').textContent = '预览动作 · ' + button.textContent;}));
