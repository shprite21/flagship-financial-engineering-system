"use client";
import { useEffect, useState } from 'react';
import { ArrowUpRight } from 'lucide-react';
import './workspace-launcher.css';

const storageKey = 'flagship.workspace-pins.v1';
const defaults = ['Learning lab', 'Research evidence', 'Strategies', 'Portfolio engineering'];
export function WorkspaceLauncher({ pages, navigate }: { pages: string[]; navigate: (page: string) => void }) {
  const [pins, setPins] = useState(defaults);
  const [warning, setWarning] = useState('');
  useEffect(() => {
    try {
      const saved: unknown = JSON.parse(localStorage.getItem(storageKey) || 'null');
      if (Array.isArray(saved)) setPins([...new Set(saved.filter((page): page is string => typeof page === 'string' && pages.includes(page)))]);
    } catch { setWarning('Saved shortcuts could not be loaded.'); }
  }, [pages]);
  function toggle(page: string) {
    const next = pins.includes(page) ? pins.filter(pin => pin !== page) : [...pins, page];
    setPins(next);
    try { localStorage.setItem(storageKey, JSON.stringify(next)); setWarning(''); }
    catch { setWarning('These shortcuts are available for this session only.'); }
  }
  return <section className="workspace-launcher">
    <header><h1>Command center</h1><details><summary>Customize workspaces</summary>
      <fieldset><legend>Pinned workspaces</legend>{pages.map(page => <label key={page}><input type="checkbox" checked={pins.includes(page)} onChange={() => toggle(page)} />{page}</label>)}</fieldset>
    </details></header>
    <nav aria-label="Pinned workspaces">{pins.map(page => <button type="button" key={page} onClick={() => navigate(page)}>{page}<ArrowUpRight size={15}/></button>)}</nav>
    {!pins.length && <p>Choose workspaces above to pin shortcuts here.</p>}{warning && <p role="status">{warning}</p>}
  </section>;
}
