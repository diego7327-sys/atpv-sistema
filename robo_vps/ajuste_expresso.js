() => {
  // "Ajuste Expresso" (v3) embutido no robô.
  // O portal perde os dados que passa de uma tela para outra (o resultado da consulta
  // abre vazio ou mostra os dados de quem está logado). Este ajuste guarda esses dados
  // na navegação e devolve para a tela quando ela pede.
  let R = null;
  for (const e of document.querySelectorAll('*')) {
    const c = e.__ngContext__;
    if (Array.isArray(c)) {
      for (const v of c) {
        if (v && typeof v === 'object') {
          const r = v.router || v._router;
          if (r && typeof r.getCurrentNavigation === 'function') { R = r; break; }
        }
      }
    }
    if (R) break;
  }
  if (!R) return 'sem-roteador';
  const P = Object.getPrototypeOf(R);
  if (P.__fixExp3) return 'ja-ligado';
  const S = {};
  const sch = P.scheduleNavigation;
  P.scheduleNavigation = function (u, a, b, x, y) {
    try {
      if (x && x.state && Object.keys(x.state).length) {
        let p = this.serializeUrl(u).split('?')[0];
        if (p.charAt(0) !== '/') p = '/' + p;
        S[p] = x.state;
      }
    } catch (e) {}
    return sch.call(this, u, a, b, x, y);
  };
  const o = P.getCurrentNavigation;
  P.getCurrentNavigation = function () {
    const c = o.call(this);
    if (c) return c;
    const st = S[location.pathname];
    if (st) return { id: 0, extras: { state: st }, trigger: 'imperative', previousNavigation: null };
    if (/\/exibir-/.test(location.pathname)) {
      const l = this.lastSuccessfulNavigation;
      if (l && l.extras && l.extras.state) return l;
    }
    return c;
  };
  P.__fixExp3 = 1;
  return 'ligado';
}
