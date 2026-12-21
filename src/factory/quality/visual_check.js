() => {
  // SRONLY-1 (0.109.0): lo oculto solo a la vista para lectores de pantalla (patrón «sr-only»: recorte a
  // nada con clip-path/clip, o una caja de 1 px que recorta) no se ve: ni pisa ni se repite.
  const srOnly = (e) => {
    for (let a = e; a && a !== document.body; a = a.parentElement) {
      const s = getComputedStyle(a), r = a.getBoundingClientRect();
      if (/inset\(\s*50%/.test(s.clipPath || "")) return true;
      if (/rect\(\s*0(px)?[,\s]+0(px)?[,\s]+0(px)?[,\s]+0(px)?\s*\)/.test(s.clip || "")) return true;
      if (r.width <= 1 && r.height <= 1 && s.overflow !== "visible") return true;
    }
    return false;
  };
  const vis = (e) => {
    const r = e.getBoundingClientRect(), s = getComputedStyle(e);
    return r.width > 0 && r.height > 0 && s.visibility !== "hidden" && s.display !== "none" && s.opacity !== "0"
      && !srOnly(e);
  };
  const overflow = Math.round(document.documentElement.scrollWidth - window.innerWidth);
  const BLOCK = /^(P|LI|H[1-6]|FIGCAPTION|CAPTION|FOOTER|HEADER|SMALL|DD|DT|BLOCKQUOTE|DIV)$/;
  const blocks = [...document.querySelectorAll("p,li,h1,h2,h3,h4,h5,h6,figcaption,caption,footer,small,dd,dt,blockquote")]
    .filter(vis).filter((e) => ![...e.children].some((c) => BLOCK.test(c.tagName)));
  const seen = new Set(), repeated = [];
  for (const e of blocks) {
    const t = e.innerText.trim().replace(/\s+/g, " ");
    if (t.length < 20) continue;
    if (seen.has(t)) { if (!repeated.includes(t)) repeated.push(t); } else seen.add(t);
  }
  const boxes = [];
  for (const el of document.querySelectorAll("svg text")) {
    if (vis(el) && el.textContent.trim()) boxes.push({ t: el.textContent.trim().slice(0, 40), r: el.getBoundingClientRect(), el, svg: true });
  }
  const walker = document.createTreeWalker(document.body, NodeFilter.SHOW_TEXT);
  while (walker.nextNode()) {
    const n = walker.currentNode, el = n.parentElement;
    if (!n.textContent.trim() || !el || el.closest("svg") || !vis(el)) continue;
    const rg = document.createRange(); rg.selectNodeContents(n);
    for (const r of rg.getClientRects()) if (r.width > 1 && r.height > 1) boxes.push({ t: n.textContent.trim().slice(0, 40), r, el, svg: false });
  }
  const overlaps = [];
  for (let i = 0; i < boxes.length; i++) for (let j = i + 1; j < boxes.length; j++) {
    const a = boxes[i], b = boxes[j];
    if (a.el === b.el) continue;
    const w = Math.min(a.r.right, b.r.right) - Math.max(a.r.left, b.r.left);
    const h = Math.min(a.r.bottom, b.r.bottom) - Math.max(a.r.top, b.r.top);
    const minH = Math.min(a.r.height, b.r.height);
    const clash = w > 1 && h > 1 && w * h > 0.2 * Math.min(a.r.width * a.r.height, b.r.width * b.r.height);
    const glued = a.svg && b.svg && h > 0.5 * minH && w > -2;  // etiquetas de un gráfico pegadas
    if (clash || glued) overlaps.push(`«${a.t}» / «${b.t}»`);
  }
  return { overflow, repeated, overlaps: overlaps.slice(0, 8) };
}
