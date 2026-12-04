// WCAG 2.1 relative luminance and contrast. Filled status buttons used to hard-code white
// text: on the dark theme's pastel warn/good/bad that is 1.6-2.5:1, unreadable. Pick the
// foreground that actually contrasts with whatever the active theme supplies.
//
// Classic script, so keep the global surface deliberate: core.js calls readableOn() while
// applying the theme, and the helpers stay private to this file.
(function () {
  'use strict';

  function _srgbChannel(value) {
    const c = value / 255;
    return c <= 0.04045 ? c / 12.92 : Math.pow((c + 0.055) / 1.055, 2.4);
  }

  function relativeLuminance(hex) {
    const value = String(hex || '').trim().replace('#', '');
    if (!/^[0-9a-f]{6}$/i.test(value.slice(0, 6))) return 0;
    const r = parseInt(value.slice(0, 2), 16);
    const g = parseInt(value.slice(2, 4), 16);
    const b = parseInt(value.slice(4, 6), 16);
    return 0.2126 * _srgbChannel(r) + 0.7152 * _srgbChannel(g) + 0.0722 * _srgbChannel(b);
  }

  function contrastRatio(a, b) {
    const first = relativeLuminance(a);
    const second = relativeLuminance(b);
    const lighter = Math.max(first, second);
    const darker = Math.min(first, second);
    return (lighter + 0.05) / (darker + 0.05);
  }

  // Near-black rather than pure black: it matches the theme's accentText and is still
  // >7:1 on every status colour in both built-in palettes.
  function readableOn(background) {
    return contrastRatio(background, '#ffffff') >= contrastRatio(background, '#0f1115')
      ? '#ffffff' : '#0f1115';
  }

  window.readableOn = readableOn;
})();
