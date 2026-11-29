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
    location.replace('#' + tab.getAttribute('aria-controls'));
  }
  for (const [i, tab] of tabs.entries()) {
    tab.addEventListener('click', () => activate(tab));
    tab.addEventListener('keydown', event => {
      const next = {ArrowRight:(i+1)%tabs.length, ArrowLeft:(i+tabs.length-1)%tabs.length,
                    Home:0, End:tabs.length-1}[event.key];
      if (next === undefined) return;
      event.preventDefault();
      tabs[next].focus();
      activate(tabs[next]);
    });
  }
  addEventListener('hashchange', restore);
  restore();
}
