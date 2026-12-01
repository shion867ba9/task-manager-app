// Markdown を HTML にしたあと、許可した要素と属性だけを残す。
// メモやまとめには、外から貼った文章や LLM の出力が入るので、スクリプトやイベント属性を通さない
(function() {
  const ALLOWED_TAGS = new Set([
    'A', 'B', 'BLOCKQUOTE', 'BR', 'CODE', 'DEL', 'DIV', 'EM', 'H1', 'H2', 'H3', 'H4', 'H5', 'H6', 'HR', 'I',
    'IMG', 'INPUT', 'LI', 'MARK', 'OL', 'P', 'PRE', 'S', 'SPAN', 'STRONG', 'SUB', 'SUP',
    'TABLE', 'TBODY', 'TD', 'TH', 'THEAD', 'TR', 'U', 'UL',
  ]);
  // 中身ごと捨てる要素（文字として残す意味がないもの）
  const DROP_WITH_CONTENT = new Set(['SCRIPT', 'STYLE', 'IFRAME', 'OBJECT', 'EMBED', 'TEMPLATE', 'NOSCRIPT', 'TEXTAREA', 'SELECT', 'SVG', 'MATH']);
  const SAFE_URL = /^(https?:|mailto:|\/(?!\/)|#|\.{0,2}\/)/i;

  function cleanAttributes(el) {
    const keep = {};
    if (el.tagName === 'A') {
      const href = (el.getAttribute('href') || '').trim();
      if (SAFE_URL.test(href)) keep.href = href;
    } else if (el.tagName === 'IMG') {
      const src = (el.getAttribute('src') || '').trim();
      if (SAFE_URL.test(src)) keep.src = src;
      if (el.hasAttribute('alt')) keep.alt = el.getAttribute('alt');
    } else if (el.tagName === 'INPUT') {
      keep.type = 'checkbox';
      keep.disabled = '';
      if (el.hasAttribute('checked')) keep.checked = '';
    } else if (el.tagName === 'TD' || el.tagName === 'TH') {
      const align = (el.getAttribute('align') || '').toLowerCase();
      if (['left', 'right', 'center'].includes(align)) keep.align = align;
    }
    for (const attr of Array.from(el.attributes)) el.removeAttribute(attr.name);
    for (const [name, value] of Object.entries(keep)) el.setAttribute(name, value);
    if (el.tagName === 'A' && /^https?:/i.test(keep.href || '')) {
      el.setAttribute('target', '_blank');
      el.setAttribute('rel', 'noopener noreferrer');
    }
  }

  function cleanNode(parent) {
    for (const node of Array.from(parent.childNodes)) {
      if (node.nodeType === Node.TEXT_NODE) continue;
      if (node.nodeType !== Node.ELEMENT_NODE) {
        node.remove();
        continue;
      }
      const tag = node.tagName.toUpperCase();
      if (DROP_WITH_CONTENT.has(tag)) {
        node.remove();
      } else if (tag === 'INPUT' && (node.getAttribute('type') || '').toLowerCase() !== 'checkbox') {
        node.remove();
      } else if (!ALLOWED_TAGS.has(tag)) {
        // 知らない要素は外し、中の文字だけ残す
        cleanNode(node);
        node.replaceWith(...Array.from(node.childNodes));
      } else {
        cleanAttributes(node);
        cleanNode(node);
      }
    }
  }

  window.sanitizeHtml = function(html) {
    const template = document.createElement('template');
    template.innerHTML = html;
    cleanNode(template.content);
    return template.innerHTML;
  };
  window.renderMarkdownSafe = function(markdown) {
    return window.sanitizeHtml(marked.parse(markdown || ''));
  };
})();
