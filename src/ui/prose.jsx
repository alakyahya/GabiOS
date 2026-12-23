import React from 'react';

const ITEM = /^(\s*)(?:([-*•+])|(\d{1,9})[.)])\s+(\S.*)$/;
const HEAD = /^\s{0,3}#{1,6}\s+(.*?)\s*#*$/;
const LINE = /^\s{0,3}([-*_])(?:\s*\1){2,}\s*$/;
const FENCE = /^(\s*)(`{3,}|~{3,})/;
const QUOTE = /^\s{0,3}>\s?/;
const COLUMNS = /^\s*\|?\s*:?-+:?\s*(\|\s*:?-+:?\s*)*\|?\s*$/;
const width = (line) => line.length - line.trimStart().length;
const table = (lines, i) => lines[i].includes('|') && lines[i + 1]?.includes('|') && COLUMNS.test(lines[i + 1]);
const begins = (lines, i) => ITEM.test(lines[i]) || HEAD.test(lines[i]) || LINE.test(lines[i]) || FENCE.test(lines[i]) || QUOTE.test(lines[i]) || table(lines, i);

/** What people and agents write, as Markdown: only React elements come out of it, so nothing in a record can act on the page. */
export function Prose({ text, className = 'prose' }) {
  return <div className={className}>{blocks(String(text || '').replace(/\r\n?/g, '\n').replace(/\t/g, '    ').split('\n'))}</div>;
}

function blocks(lines) {
  const out = [];
  const add = (Tag, children, props) => out.push(<Tag key={out.length} {...props}>{children}</Tag>);
  let i = 0;
  const take = (test) => { const taken = []; while (i < lines.length && test(i)) taken.push(lines[i++]); return taken; };
  while (i < lines.length) {
    const line = lines[i];
    if (!line.trim()) { i += 1; continue; }
    const fence = line.match(FENCE);
    if (fence) {
      i += 1;
      const body = take((n) => !(lines[n].trim().startsWith(fence[2]) && !lines[n].trim().replaceAll(fence[2][0], '')));
      i += 1;
      add('pre', <code>{body.map((l) => l.slice(Math.min(width(l), fence[1].length))).join('\n')}</code>);
    } else if (LINE.test(line)) {
      i += 1;
      add('hr');
    } else if (HEAD.test(line)) {
      i += 1;
      add('h3', inline(line.match(HEAD)[1]));
    } else if (QUOTE.test(line)) {
      add('blockquote', blocks(take((n) => QUOTE.test(lines[n])).map((l) => l.replace(QUOTE, ''))));
    } else if (table(lines, i)) {
      const rows = take((n) => lines[n].includes('|')).map(cells);
      add('div', (
        <table>
          <thead><tr>{rows[0].map((cell, n) => <th key={n}>{inline(cell)}</th>)}</tr></thead>
          <tbody>{rows.slice(2).map((row, r) => <tr key={r}>{rows[0].map((_, n) => <td key={n}>{inline(row[n] || '')}</td>)}</tr>)}</tbody>
        </table>
      ), { className: 'table-wrap' });
    } else if (ITEM.test(line)) {
      list();
    } else {
      const start = i;
      add('p', inline(take((n) => lines[n].trim() && (n === start || !begins(lines, n))).join('\n')));
    }
  }
  return out;

  /** Items with the same kind of mark, also with blank lines in between. What stands further in than the mark belongs to its item. */
  function list() {
    const [, { length: base }, mark, number] = lines[i].match(ITEM);
    const filled = (n) => { while (n < lines.length && !lines[n].trim()) n += 1; return n; };
    const item = (n) => { const found = lines[n]?.match(ITEM); return found && Boolean(found[2]) === Boolean(mark) && found[1].length <= base + 1 ? found : null; };
    const items = [];
    for (let found = item(i); found; found = item(i)) {
      const own = [found[4]];
      i += 1;
      for (let n = filled(i); n < lines.length && width(lines[n]) > base + 1; n = filled(i)) {
        while (i <= n) own.push(lines[i].slice(Math.min(width(lines[i]), found[0].length - found[4].length))), i += 1;
      }
      const [first, ...rest] = blocks(own);
      items.push(<li key={items.length}>{first.type === 'p' ? <React.Fragment key="text">{first.props.children}</React.Fragment> : first}{rest}</li>);
      if (item(filled(i))) i = filled(i);
    }
    add(mark ? 'ul' : 'ol', items, number > 1 ? { start: Number(number) } : undefined);
  }
}

const cells = (row) => row.trim().replace(/^\||(?<!\\)\|$/g, '').split(/(?<!\\)\|/).map((cell) => cell.trim().replaceAll('\\|', '|').replace(/<br\s*\/?>/gi, '\n'));

const MARKS = /(`+)([\s\S]*?[^`])\1(?!`)|\*\*(?=\S)([\s\S]*?\S)\*\*|\[([^\]\n]{1,300})\]\(([^()\n]*(?:\([^()\n]*\)[^()\n]*)*)\)|(?<![\w*])\*(?=[\p{L}\p{N}"“'(])([^*\n]*[^\s*])\*(?![\w*])|(https?:\/\/[^\s<>"'`)\]|]*[^\s<>"'`)\]|.,;:!?…])/gu;

function inline(text) {
  const out = [];
  const plain = (part) => part.split('\n').forEach((piece, n) => out.push(...(n ? [<br key={`br${out.length}`} />, piece] : [piece])));
  let from = 0;
  for (const found of text.matchAll(MARKS)) {
    const [all, , code, bold, name, target, soft, address] = found;
    plain(text.slice(from, found.index));
    from = found.index + all.length;
    const key = out.length;
    if (code !== undefined) out.push(<code key={key}>{code}</code>);
    else if (bold !== undefined) out.push(<strong key={key}>{inline(bold)}</strong>);
    else if (soft !== undefined) out.push(<em key={key}>{inline(soft)}</em>);
    else if (address || /^https?:\/\//.test(target)) out.push(<a key={key} href={address || target} title={address || target} target="_blank" rel="noreferrer noopener">{address || name}</a>);
    else out.push(<span key={key} title={target}>{inline(name)}</span>); // a file or something inside another app: it has a name, but leads nowhere from here
  }
  plain(text.slice(from));
  return out.filter((part) => part !== '');
}
