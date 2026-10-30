import { useState } from 'react';
import { useApp } from '../AppContext.jsx';
import { TOPIC_GROUPS } from '../data.js';
import Icon from './Icon.jsx';

// Дерево тем с галочками. Выбор сразу меняет список событий.
export default function TopicTree() {
  const { selectedTopics, setSelectedTopics } = useApp();
  const [search, setSearch] = useState('');
  // раскрыта только первая группа, остальные открываются стрелкой
  const [collapsed, setCollapsed] = useState(() => TOPIC_GROUPS.slice(1).map((group) => group.title));

  const words = search.trim().toLowerCase();
  const groups = TOPIC_GROUPS
    .map((group) => ({ ...group, items: group.items.filter((item) => item.toLowerCase().includes(words)) }))
    .filter((group) => group.items.length);

  function toggle(topic) {
    setSelectedTopics((current) =>
      current.includes(topic) ? current.filter((item) => item !== topic) : [...current, topic]);
  }

  function toggleGroup(group, allSelected) {
    setSelectedTopics((current) => {
      const rest = current.filter((item) => !group.items.includes(item));
      return allSelected ? rest : [...rest, ...group.items];
    });
  }

  function toggleCollapsed(title) {
    setCollapsed((current) =>
      current.includes(title) ? current.filter((item) => item !== title) : [...current, title]);
  }

  return (
    <div>
      <div className="search">
        <Icon name="search" />
        <input
          type="search"
          aria-label="Поиск по темам"
          placeholder="Поиск по темам..."
          value={search}
          onChange={(e) => setSearch(e.target.value)}
        />
      </div>

      {groups.length === 0 && <p className="muted">Ничего не найдено.</p>}
      {groups.map((group) => {
        const chosen = group.items.filter((item) => selectedTopics.includes(item)).length;
        const allSelected = chosen === group.items.length;
        const open = Boolean(words) || !collapsed.includes(group.title);
        return (
          <div key={group.title}>
            <div className="tree-group">
              <label className="check">
                <input
                  type="checkbox"
                  checked={allSelected}
                  ref={(input) => { if (input) input.indeterminate = chosen > 0 && !allSelected; }}
                  onChange={() => toggleGroup(group, allSelected)}
                />
                {group.title}
              </label>
              <button
                className="icon-btn"
                aria-expanded={open}
                aria-label={open ? `Свернуть: ${group.title}` : `Развернуть: ${group.title}`}
                onClick={() => toggleCollapsed(group.title)}
              >
                <Icon name={open ? 'chevronUp' : 'chevronDown'} />
              </button>
            </div>
            {open && (
              <div className="tree-children">
                {group.items.map((topic) => {
                  const checked = selectedTopics.includes(topic);
                  return (
                    <label className={checked ? 'check checked' : 'check'} key={topic}>
                      <input type="checkbox" checked={checked} onChange={() => toggle(topic)} />
                      {topic}
                    </label>
                  );
                })}
              </div>
            )}
          </div>
        );
      })}
    </div>
  );
}
