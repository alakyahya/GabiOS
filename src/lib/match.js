/** match('/projeler/:id', '/projeler/abc') -> { id: 'abc' } */
export function match(pattern, path) {
  const a = pattern.split('/').filter(Boolean);
  const b = path.split('/').filter(Boolean);
  if (a.length !== b.length && !pattern.endsWith('*')) return null;
  const params = {};
  for (let i = 0; i < a.length; i += 1) {
    if (a[i] === '*') return params;
    if (a[i].startsWith(':')) params[a[i].slice(1)] = b[i];
    else if (a[i] !== b[i]) return null;
  }
  return params;
}
