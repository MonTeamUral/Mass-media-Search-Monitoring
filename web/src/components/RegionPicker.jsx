import { lazy, Suspense, useMemo, useState } from 'react';
import Icon from './Icon.jsx';

// карта с контурами грузится отдельно, только когда ее открыли
const RegionMap = lazy(() => import('./RegionMap.jsx'));

// Выбор регионов: поиск по названию, список по федеральным округам и карта. Галочка у округа выбирает все его
// регионы.
// regions – справочник из /api/regions, value – выбранные коды, myRegion – код моего региона для быстрого выбора
export default function RegionPicker({ regions, value, onChange, myRegion }) {
  const [search, setSearch] = useState('');
  const [open, setOpen] = useState([]);
  const [mapOpen, setMapOpen] = useState(false);
  const words = search.trim().toLowerCase();

  const districts = useMemo(() => {
    const groups = new Map();
    regions
      .filter((region) => !words || region.name.toLowerCase().includes(words) || region.code === words)
      .forEach((region) => {
        if (!groups.has(region.federal_district)) groups.set(region.federal_district, []);
        groups.get(region.federal_district).push(region);
      });
    return [...groups.entries()].sort(([a], [b]) => a.localeCompare(b, 'ru'));
  }, [regions, words]);

  const names = useMemo(() => Object.fromEntries(regions.map((region) => [region.code, region.name])), [regions]);

  function toggle(code) {
    onChange(value.includes(code) ? value.filter((item) => item !== code) : [...value, code]);
  }

  function toggleDistrict(codes, all) {
    const rest = value.filter((code) => !codes.includes(code));
    onChange(all ? rest : [...rest, ...codes]);
  }

  function toggleOpen(name) {
    setOpen((current) => (current.includes(name) ? current.filter((item) => item !== name) : [...current, name]));
  }

  return (
    <div className="region-picker">
      <div className="region-search">
        <div className="search">
          <Icon name="search" />
          <input
            type="search"
            aria-label="Поиск региона"
            placeholder="Регион, например: Тюменская"
            value={search}
            onChange={(e) => setSearch(e.target.value)}
          />
        </div>
        <button type="button" className="btn" onClick={() => setMapOpen(true)}>Карта</button>
      </div>
      {mapOpen && (
        <Suspense fallback={null}>
          <RegionMap regions={regions} value={value} onChange={onChange} myRegion={myRegion} onClose={() => setMapOpen(false)} />
        </Suspense>
      )}

      <div className="tags">
        {myRegion && !value.includes(myRegion) && (
          <button type="button" className="chip chip-add" onClick={() => onChange([...value, myRegion])}>
            + Мой регион: {names[myRegion] || myRegion}
          </button>
        )}
        {value.map((code) => (
          <button type="button" className="chip" aria-label={`Убрать: ${names[code] || code}`} onClick={() => toggle(code)} key={code}>
            {names[code] || code} <Icon name="close" />
          </button>
        ))}
      </div>

      {districts.length === 0 && <p className="muted">Ничего не найдено.</p>}
      {districts.map(([district, items]) => {
        const codes = items.map((region) => region.code);
        const chosen = codes.filter((code) => value.includes(code)).length;
        const all = chosen === codes.length;
        const expanded = Boolean(words) || open.includes(district);
        return (
          <div key={district}>
            <div className="tree-group">
              <label className="check">
                <input
                  type="checkbox"
                  checked={all}
                  ref={(input) => { if (input) input.indeterminate = chosen > 0 && !all; }}
                  onChange={() => toggleDistrict(codes, all)}
                />
                {district} федеральный округ
              </label>
              <button
                type="button"
                className="icon-btn"
                aria-expanded={expanded}
                aria-label={expanded ? `Свернуть: ${district}` : `Развернуть: ${district}`}
                onClick={() => toggleOpen(district)}
              >
                <Icon name={expanded ? 'chevronUp' : 'chevronDown'} />
              </button>
            </div>
            {expanded && (
              <div className="tree-children">
                {items.map((region) => (
                  <label className={value.includes(region.code) ? 'check checked' : 'check'} key={region.code}>
                    <input type="checkbox" checked={value.includes(region.code)} onChange={() => toggle(region.code)} />
                    {region.name}
                  </label>
                ))}
              </div>
            )}
          </div>
        );
      })}
    </div>
  );
}
