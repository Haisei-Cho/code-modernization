// Runs the scripts of each page of `cm report --features` against a tiny DOM stand-in and prints what each page drew.
import fs from 'node:fs';
import path from 'node:path';
import vm from 'node:vm';
const [, , root, ...pages] = process.argv;
class Node {
  constructor(tag) { Object.assign(this, { nodeType: 1, tag, children: [], attrs: {}, text: '', style: {}, dataset: {} }); }
  append(...kids) { for (const k of kids) this.children.push(typeof k === 'string' ? Object.assign(new Node('#text'), { text: k }) : k); }
  replaceChildren(...kids) { this.children = []; this.append(...kids); }
  setAttribute(k, v) { this.attrs[k] = v; }
  get textContent() { return this.text + this.children.map((c) => c.textContent).join(''); }
}
const out = {};
for (const page of pages) {
  const html = fs.readFileSync(path.join(root, page), 'utf8');
  const ids = {};
  const document = { getElementById: (id) => (ids[id] ??= new Node(id)), createElement: (t) => new Node(t), createElementNS: (_, t) => new Node(t),
    createTextNode: (t) => Object.assign(new Node('#text'), { text: t }), documentElement: { dataset: { report: '' } } };
  const context = vm.createContext({ document, location: { href: '' }, console });
  for (const [, src, inline] of html.matchAll(/<script(?: src="([^"]+)")?>(.*?)<\/script>/gs)) {
    if (src?.endsWith('elk.js')) continue; // without the layout library a diagram is a list
    vm.runInContext(src ? fs.readFileSync(path.join(root, path.dirname(page), src), 'utf8') : inline, context);
  }
  out[page] = ids.view.textContent;
}
process.stdout.write(JSON.stringify(out));
