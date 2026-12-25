() => {
  const selectors = [
    'button', 'a[href]', 'input:not([type=hidden])', 'select', 'textarea',
    '[role]', '[tabindex]:not([tabindex="-1"])', '[contenteditable=true]',
    'app-product.product'
  ]
  const clean = text => (text || '').replace(/\s+/g, ' ').trim()
  const implicitRole = element => {
    const tag = element.localName
    if (tag === 'input') {
      const roles = { button: 'button', submit: 'button', reset: 'button',
        checkbox: 'checkbox', radio: 'radio', range: 'slider', number: 'spinbutton',
        search: 'searchbox', password: null }
      return Object.hasOwn(roles, element.type) ? roles[element.type] : 'textbox'
    }
    const roles = { button: 'button', a: 'link', select: 'combobox', textarea: 'textbox' }
    return roles[tag] || null
  }

  return [...document.querySelectorAll(selectors.join(','))].flatMap((element, index) => {
    const visible = !!(element.offsetWidth || element.offsetHeight || element.getClientRects().length)
      && getComputedStyle(element).visibility === 'visible'
      && !element.closest('[aria-hidden=true]')
    if (!visible) return []

    const role = element.getAttribute('role') || implicitRole(element)
    const text = clean(element.innerText).slice(0, 160)
    const label = clean(Array.from(element.labels || [], label => label.textContent).join(' '))
    const labelledBy = clean(element.getAttribute('aria-labelledby')).split(' ')
      .map(id => document.getElementById(id)?.textContent).join(' ')
    const attributes = Object.fromEntries(['id', 'type', 'aria-label', 'title']
      .filter(name => element.hasAttribute(name))
      .map(name => [name, element.getAttribute(name)]))
    const parents = []
    const path = []
    for (let node = element; node; node = node.parentElement) {
      const siblings = [...(node.parentElement?.children || [])]
      if (node !== element) parents.unshift(node.localName)
      path.unshift(siblings.length ? node.localName + ':nth-child(' + (siblings.indexOf(node) + 1) + ')' : node.localName)
    }
    return [{
      element_id: 'el_' + String(index + 1).padStart(3, '0'),
      tag: element.localName,
      role,
      accessible_name: clean(labelledBy) || clean(attributes['aria-label']) || label
        || (['button', 'link', 'menuitem'].includes(role) ? text : '')
        || clean(attributes.title),
      text,
      label,
      placeholder: element.getAttribute('placeholder') || '',
      testid: element.getAttribute('data-testid') || '',
      visible,
      enabled: !element.matches(':disabled') && !element.closest('[aria-disabled=true]'),
      attributes,
      ancestors: parents,
      nearest_parent_id: element.parentElement?.closest('[id]')?.id || '',
      dom_path: path.join(' > ')
    }]
  })
}
