import { useLayoutEffect, useRef, useState } from 'react';
import { Hash, Monitor, Moon, Sun, X } from 'lucide-react';
import { copy } from '../copy';
import { useChatStore } from '../hooks/useChat';
import type { ChatSettings, Language, Theme } from '../types';

export type Panel = 'settings' | 'limit' | 'tag';
export interface Options {
  settings: ChatSettings;
  onSettings: (settings: ChatSettings) => void;
  language: Language;
  maxNotes: number;
  notesCount: number | null;
  theme: Theme;
  onTheme: (theme: Theme) => void;
}

interface Props extends Options {
  panel: Panel;
  addTag: (tag: string) => void;
  dismiss: () => void;
}

const themes = { system: Monitor, light: Sun, dark: Moon };
const validTag = /^[\p{L}\p{N}_]+$/u;

function conversationTags() {
  const tags = new Set<string>();
  for (const message of [...useChatStore.getState().messages].reverse()) {
    for (const match of message.content.matchAll(/#([\p{L}\p{N}_]+)/gu)) tags.add(match[1]);
    for (const source of message.sources ?? []) {
      for (const tag of source.tags ?? []) if (validTag.test(tag)) tags.add(tag);
    }
    if (tags.size >= 12) break;
  }
  return [...tags].slice(0, 12);
}

export function ComposerDialog({
  panel, settings, onSettings, maxNotes, notesCount, language, theme, onTheme, addTag, dismiss,
}: Props) {
  const t = copy[language];
  const modal = useRef<HTMLDialogElement>(null);
  const [tagInput, setTagInput] = useState('');
  const [tags] = useState(() => panel === 'tag' ? conversationTags() : []);
  const [limit, setLimit] = useState(String(settings.topK));
  const tag = tagInput.trim().replace(/^#/, '');
  const title = { tag: t.addTag, limit: t.limitTitle, settings: t.settings }[panel];

  useLayoutEffect(() => {
    const dialog = modal.current!;
    dialog.showModal();
    dialog.querySelector<HTMLInputElement>('input[type="text"], input[type="number"]')?.focus();
  }, []);

  function insert(value: string) {
    modal.current?.close();
    addTag(value);
  }

  return (
    <dialog
      className="options" ref={modal} onClose={dismiss} aria-labelledby="panel-title"
      onClick={e => { if (e.target === e.currentTarget) modal.current?.close(); }}
    >
      <div className="panel-body">
        <div className="panel-title">
          <h2 id="panel-title">{title}</h2>
          <button onClick={() => modal.current?.close()} aria-label={t.close} title={t.close}><X size={19} /></button>
        </div>
        {panel === 'tag' && (
          <form onSubmit={e => { e.preventDefault(); if (validTag.test(tag)) insert(tag); }}>
            <div className="panel-field">
              <Hash size={18} />
              <input type="text" value={tagInput} autoComplete="off" placeholder={t.tagName}
                aria-label={t.tagName} onChange={e => setTagInput(e.target.value)} />
              <button className="apply" disabled={!validTag.test(tag)}>{t.addTag}</button>
            </div>
            {tags.length > 0 && <>
              <h3>{t.recent}</h3>
              <div className="recent-tags">
                {tags.map(value => <button type="button" key={value} onClick={() => insert(value)}>#{value}</button>)}
              </div>
            </>}
          </form>
        )}
        {panel === 'limit' && (
          <form method="dialog" onSubmit={() => onSettings({ ...settings, topK: Number(limit) })}>
            <div className="panel-field">
              <input type="number" min={1} max={maxNotes} step={1} required value={limit}
                aria-label={t.limitTitle} onChange={e => setLimit(e.target.value)} />
              <button className="apply">{t.apply}</button>
            </div>
            <p>{maxNotes >= 5 ? t.recommended + ' · ' : ''}1 - {maxNotes}</p>
            {Number(limit) > 20 && <p>{t.slow}</p>}
          </form>
        )}
        {panel === 'settings' && (
          <>
            <fieldset>
              <legend>{t.theme}</legend>
              <div className="theme-picker">
                {(Object.keys(themes) as Theme[]).map(value => {
                  const Icon = themes[value];
                  return (
                    <label key={value}>
                      <input type="radio" name="theme" value={value} checked={theme === value}
                        onChange={() => onTheme(value)} />
                      <Icon size={16} />{t[value]}
                    </label>
                  );
                })}
              </div>
            </fieldset>
            <label className="panel-option">
              {t.maxTokens}
              <input type="checkbox" checked={settings.ignoreTokenLimit}
                onChange={e => onSettings({ ...settings, ignoreTokenLimit: e.target.checked })} />
            </label>
            <p className="panel-option"><span>GPT-6 Luna</span>{notesCount !== null && t.count(notesCount)}</p>
          </>
        )}
      </div>
    </dialog>
  );
}
