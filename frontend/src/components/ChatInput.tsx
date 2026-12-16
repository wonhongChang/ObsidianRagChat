import { useEffect, useLayoutEffect, useRef, useState } from 'react';
import {
  ArrowUp, ArrowUpLeft, ChevronDown, Files, Hash, LoaderCircle,
  MessageSquareText, SlidersHorizontal,
} from 'lucide-react';
import { copy } from '../copy';
import { ComposerDialog, type Options, type Panel } from './ComposerDialog';

interface Props extends Options {
  home: boolean;
  disabled: boolean;
  onSend: (text: string) => void;
}

export function ChatInput({ home, onSend, disabled, ...options }: Props) {
  const { language, settings } = options;
  const t = copy[language];
  const textarea = useRef<HTMLTextAreaElement>(null);
  const [draft, setDraft] = useState('');
  const [panel, setPanel] = useState<Panel | null>(null);
  const placeholder = home ? t.ask : t.followup;
  const tooLong = draft.trim().length > 4000;

  useLayoutEffect(() => {
    const el = textarea.current;
    if (!el || CSS.supports('field-sizing', 'content')) return;
    el.style.height = 'auto';
    el.style.height = `${el.scrollHeight}px`;
  }, [draft]);

  useEffect(() => {
    if (!disabled && window.matchMedia('(pointer: fine)').matches && document.activeElement === document.body) {
      textarea.current?.focus({ preventScroll: true });
    }
  }, [disabled]);

  function fill(text: string) {
    setDraft(text);
    requestAnimationFrame(() => {
      const el = textarea.current;
      if (!el) return;
      el.focus();
      el.setSelectionRange(text.length, text.length);
    });
  }

  function addTag(tag: string) {
    const exists = draft.match(/#[\p{L}\p{N}_]+/gu)?.includes('#' + tag);
    fill(exists ? draft : `#${tag} ${draft}`);
  }

  function chooseExample(prompt: string) {
    if (draft.trim() && !t.questions.includes(draft) && !window.confirm(t.replaceDraft)) return;
    fill(prompt);
  }

  function submit() {
    const text = draft.trim();
    if (!text || tooLong || disabled) return;
    onSend(text);
    setDraft('');
  }

  return (
    <div className="column compose-area">
      {home && <h1>{t.heading}</h1>}
      <div className="composer">
        <textarea
          ref={textarea} rows={1} disabled={disabled}
          aria-label={placeholder} placeholder={placeholder}
          value={draft} onChange={e => setDraft(e.target.value)}
          onKeyDown={e => {
            if (e.key !== 'Enter' || e.shiftKey || e.nativeEvent.isComposing || e.nativeEvent.keyCode === 229) return;
            e.preventDefault();
            submit();
          }}
        />
        {tooLong && <p role="alert">{t.tooLong}</p>}
        <div className="composer-tools">
          <button className="insert-tag" disabled={disabled} onClick={() => setPanel('tag')} title={t.addTag}>
            <Hash size={17} />{t.tag}
          </button>
          <button className="note-limit" onClick={() => setPanel('limit')} title={t.limitTitle}>
            <Files size={16} />{t.limit(settings.topK)}<ChevronDown size={14} />
          </button>
          <button
            className="composer-settings" onClick={() => setPanel('settings')}
            aria-label={t.settings} title={t.settings}
          >
            <SlidersHorizontal size={17} />
          </button>
          <button
            className="send" onClick={submit} disabled={disabled || !draft.trim() || tooLong}
            aria-label={disabled ? t.sending : t.send} title={disabled ? t.sending : t.send}
          >
            {disabled ? <LoaderCircle size={20} className="motion-safe:animate-spin" /> : <ArrowUp size={21} />}
          </button>
        </div>
      </div>
      {home && (
        <section className="examples">
          <h2>{t.examples}</h2>
          {t.questions.map(prompt => (
            <button key={prompt} onClick={() => chooseExample(prompt)}>
              <MessageSquareText size={17} />
              <span>{prompt.split(/(#[^\s]+)/).map((part, i) =>
                part.startsWith('#') ? <strong key={i}>{part}</strong> : part,
              )}</span>
              <ArrowUpLeft size={17} />
            </button>
          ))}
        </section>
      )}
      {panel && (
        <ComposerDialog {...options} panel={panel} addTag={addTag} dismiss={() => setPanel(null)} />
      )}
    </div>
  );
}
