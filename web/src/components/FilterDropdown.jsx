import { useEffect, useLayoutEffect, useRef, useState } from 'react';
import Icon from './Icon.jsx';

// Кнопка фильтра с окошком выбора: «Регион: Челябинская область ▾». На компьютере окошко открывается под кнопкой,
// на телефоне – снизу экрана. Закрывается нажатием мимо, Escape или кнопкой «Готово».
// children – содержимое окошка или функция (close) => содержимое, чтобы закрыть его после выбора
export default function FilterDropdown({ label, value, active, onClear, wide, align = 'left', children }) {
  const [open, setOpen] = useState(false);
  // окошко у правого края экрана прижимается вправо, чтобы не вылезти за экран
  const [toRight, setToRight] = useState(align === 'right');
  const box = useRef(null);
  const panel = useRef(null);

  useLayoutEffect(() => {
    if (!open || align === 'right' || !panel.current || !box.current) return;
    const button = box.current.getBoundingClientRect();
    setToRight(button.left + panel.current.offsetWidth > window.innerWidth - 8);
  }, [open, align]);

  useEffect(() => {
    if (!open) return undefined;
    const onDown = (event) => { if (box.current && !box.current.contains(event.target)) setOpen(false); };
    const onKey = (event) => { if (event.key === 'Escape') setOpen(false); };
    document.addEventListener('pointerdown', onDown);
    document.addEventListener('keydown', onKey);
    return () => {
      document.removeEventListener('pointerdown', onDown);
      document.removeEventListener('keydown', onKey);
    };
  }, [open]);

  const close = () => setOpen(false);
  return (
    <div className="dropdown" ref={box}>
      <button
        type="button"
        className={active ? 'dropdown-btn active' : 'dropdown-btn'}
        aria-expanded={open}
        onClick={() => setOpen((current) => !current)}
      >
        <span className="dropdown-label">
          {label}{value ? ': ' : ''}{value && <strong>{value}</strong>}
        </span>
        <Icon name={open ? 'chevronUp' : 'chevronDown'} />
      </button>
      {open && (
        <>
          <div className="dropdown-backdrop" onClick={close} aria-hidden="true" />
          <div ref={panel} className={`dropdown-panel ${wide ? 'wide' : ''} ${toRight ? 'right' : ''}`} role="dialog" aria-label={label}>
            <div className="dropdown-head">
              <span>{label}</span>
              <button type="button" className="icon-btn" aria-label="Закрыть" onClick={close}><Icon name="close" /></button>
            </div>
            <div className="dropdown-body">{typeof children === 'function' ? children(close) : children}</div>
            <div className="dropdown-foot">
              {active && onClear ? <button type="button" className="link-btn" onClick={onClear}>Сбросить</button> : <span />}
              <button type="button" className="btn btn-primary" onClick={close}>Готово</button>
            </div>
          </div>
        </>
      )}
    </div>
  );
}

// Выбор одного варианта: строки с отметкой, как переключатели
export function Choice({ options, value, onChange, name }) {
  return (
    <div className="choice" role="radiogroup" aria-label={name}>
      {options.map((option) => (
        <label className={option.id === value ? 'choice-item checked' : 'choice-item'} key={option.id || 'any'}>
          <input type="radio" name={name} checked={option.id === value} onChange={() => onChange(option.id)} />
          <span>
            {option.label}
            {option.hint && <span className="small muted choice-hint">{option.hint}</span>}
          </span>
        </label>
      ))}
    </div>
  );
}
