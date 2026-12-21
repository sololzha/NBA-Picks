(() => {
  const closeAll = (except) => {
    document.querySelectorAll('.cselect.is-open').forEach((el) => {
      if (except && el === except) return;
      el.classList.remove('is-open');
      el.querySelector('.cselect-trigger')?.setAttribute('aria-expanded', 'false');
      el.querySelectorAll('.cselect-option.is-focused').forEach((o) => o.classList.remove('is-focused'));
    });
  };

  const enhanceSelect = (select) => {
    if (!select || select.dataset.enhanced === 'true') return;
    select.dataset.enhanced = 'true';

    const wrap = document.createElement('div');
    wrap.className = 'cselect';
    select.parentNode.insertBefore(wrap, select);
    wrap.appendChild(select);
    select.classList.add('cselect-native');
    select.tabIndex = -1;

    const trigger = document.createElement('button');
    trigger.type = 'button';
    trigger.className = 'cselect-trigger';
    trigger.setAttribute('aria-haspopup', 'listbox');
    trigger.setAttribute('aria-expanded', 'false');
    trigger.innerHTML = `
      <span class="cselect-label"></span>
      <svg class="cselect-arrow" viewBox="0 0 20 20" fill="none" stroke="currentColor" stroke-width="2.2" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true">
        <polyline points="5 8 10 13 15 8"></polyline>
      </svg>
    `;

    const menu = document.createElement('div');
    menu.className = 'cselect-menu';
    menu.setAttribute('role', 'listbox');

    wrap.append(trigger, menu);
    const labelEl = trigger.querySelector('.cselect-label');

    const getItems = () => Array.from(menu.querySelectorAll('.cselect-option'));
    const setFocused = (index) => {
      const items = getItems();
      items.forEach((el, i) => el.classList.toggle('is-focused', i === index));
      if (items[index]) items[index].scrollIntoView({ block: 'nearest' });
    };
    const openMenu = (focusIndex) => {
      closeAll(wrap);
      wrap.classList.add('is-open');
      trigger.setAttribute('aria-expanded', 'true');
      const items = getItems();
      const selectedIndex = items.findIndex((el) => el.getAttribute('aria-selected') === 'true');
      setFocused(Number.isInteger(focusIndex) ? focusIndex : (selectedIndex >= 0 ? selectedIndex : 0));
    };
    const closeMenu = (focusTrigger = false) => {
      wrap.classList.remove('is-open');
      trigger.setAttribute('aria-expanded', 'false');
      getItems().forEach((el) => el.classList.remove('is-focused'));
      if (focusTrigger) trigger.focus();
    };
    const selectIndex = (index) => {
      const items = getItems();
      const item = items[index];
      if (!item) return;
      const value = item.dataset.value ?? '';
      if (select.value !== value) {
        select.value = value;
        select.dispatchEvent(new Event('change', { bubbles: true }));
      }
      syncOptions();
      closeMenu(true);
    };

    const syncOptions = () => {
      menu.innerHTML = '';
      const opts = Array.from(select.options);
      const selectedOpt = opts.find((o) => o.value === select.value) || opts.find((o) => o.selected) || opts[0];
      labelEl.textContent = selectedOpt ? selectedOpt.textContent : '';

      opts.forEach((opt, index) => {
        const item = document.createElement('button');
        item.type = 'button';
        item.className = 'cselect-option';
        item.setAttribute('role', 'option');
        item.dataset.value = opt.value;
        item.dataset.index = String(index);
        item.setAttribute('aria-selected', String(opt === selectedOpt));
        item.textContent = opt.textContent;
        item.addEventListener('mouseenter', () => setFocused(index));
        item.addEventListener('click', (e) => {
          e.stopPropagation();
          selectIndex(index);
        });
        menu.appendChild(item);
      });
    };

    // Sync when code sets select.value programmatically
    const desc = Object.getOwnPropertyDescriptor(HTMLSelectElement.prototype, 'value');
    if (desc && desc.get && desc.set) {
      Object.defineProperty(select, 'value', {
        configurable: true,
        get() { return desc.get.call(this); },
        set(v) { const r = desc.set.call(this, v); syncOptions(); return r; }
      });
    }

    syncOptions();

    trigger.addEventListener('click', (e) => {
      e.preventDefault();
      e.stopPropagation();
      if (wrap.classList.contains('is-open')) closeMenu(false);
      else openMenu();
    });

    trigger.addEventListener('keydown', (e) => {
      const items = getItems();
      if (!items.length) return;
      const isOpen = wrap.classList.contains('is-open');
      const current = items.findIndex((el) => el.classList.contains('is-focused'));
      const selectedIndex = items.findIndex((el) => el.getAttribute('aria-selected') === 'true');

      if (e.key === 'ArrowDown') {
        e.preventDefault();
        if (!isOpen) { openMenu(selectedIndex >= 0 ? selectedIndex : 0); return; }
        setFocused(Math.min(items.length - 1, (current >= 0 ? current : -1) + 1));
      } else if (e.key === 'ArrowUp') {
        e.preventDefault();
        if (!isOpen) { openMenu(selectedIndex >= 0 ? selectedIndex : items.length - 1); return; }
        setFocused(Math.max(0, (current >= 0 ? current : items.length) - 1));
      } else if (e.key === 'Enter' || e.key === ' ') {
        e.preventDefault();
        if (!isOpen) { openMenu(); return; }
        selectIndex(current >= 0 ? current : (selectedIndex >= 0 ? selectedIndex : 0));
      } else if (e.key === 'Escape') {
        if (isOpen) { e.preventDefault(); closeMenu(true); }
      } else if (e.key === 'Tab') {
        if (isOpen) closeMenu(false);
      }
    });

    select.addEventListener('change', syncOptions);
    new MutationObserver(syncOptions).observe(select, {
      childList: true,
      subtree: true,
      attributes: true,
      characterData: true
    });
  };

  const init = () => {
    document.querySelectorAll('.controls select').forEach(enhanceSelect);
  };
  if (document.readyState === 'loading') document.addEventListener('DOMContentLoaded', init);
  else init();

  document.addEventListener('click', () => closeAll());
  document.addEventListener('keydown', (e) => {
    if (e.key === 'Escape') {
      const open = document.querySelector('.cselect.is-open');
      if (open) {
        e.preventDefault();
        closeAll();
        open.querySelector('.cselect-trigger')?.focus();
      }
    }
  });
})();
