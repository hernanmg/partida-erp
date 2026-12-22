(() => {
  const toggle = document.querySelector('.menu-toggle');
  const overlay = document.querySelector('.nav-overlay');
  const sidebar = document.querySelector('.sidebar');
  const compact = matchMedia('(max-width: 980px)');
  const updateInert = () => { if (sidebar) sidebar.inert = compact.matches && !document.body.classList.contains('nav-open'); };
  const setNav = open => {
    document.body.classList.toggle('nav-open', open);
    toggle?.setAttribute('aria-expanded', String(open));
    toggle?.setAttribute('aria-label', open ? 'Cerrar navegación' : 'Abrir navegación');
    updateInert();
    if (open) document.querySelector('.sidebar a')?.focus();
    else toggle?.focus();
  };
  toggle?.addEventListener('click', () => setNav(!document.body.classList.contains('nav-open')));
  overlay?.addEventListener('click', () => setNav(false));
  compact.addEventListener('change', updateInert);
  updateInert();
  document.addEventListener('keydown', event => {
    if (event.key === 'Escape' && document.body.classList.contains('nav-open')) setNav(false);
    if (event.key === 'Tab' && document.body.classList.contains('nav-open')) {
      const links = [...document.querySelectorAll('.sidebar a')];
      if (event.shiftKey && document.activeElement === links[0]) { event.preventDefault(); links.at(-1)?.focus(); }
      else if (!event.shiftKey && document.activeElement === links.at(-1)) { event.preventDefault(); links[0]?.focus(); }
    }
  });
  // Only presentation: keep required counterpart inputs visible for the selected circuit.
  const flow = document.getElementById('id_flow');
  const updateParty = () => {
    ['supplier', 'customer'].forEach(name => {
      const input = document.getElementById('id_' + name);
      if (input) input.closest('.field').hidden = (name === 'supplier') !== (flow.value === 'purchase');
    });
  };
  if (flow) { flow.addEventListener('change', updateParty); updateParty(); }
})();
