import { lazy, Suspense, useEffect, useLayoutEffect, useState } from 'react';
import { BookOpenText, ChevronDown, Languages, LoaderCircle, SquarePen } from 'lucide-react';
import { useChatStore } from './hooks/useChat';
import { ChatInput } from './components/ChatInput';
import { copy } from './copy';
import { getDemoConversation } from './demoConversations';
import type { ChatSettings, Language, ResponseLanguage, Theme } from './types';

const MessageList = lazy(() => import('./components/MessageList'));
const languages = { ko: '한국어', en: 'English', ja: '日本語' };
const isLanguage = (s: string | null): s is Language => !!s && Object.hasOwn(languages, s);
const locale = navigator.language.split('-')[0];
const browserLanguage = isLanguage(locale) ? locale : 'en';
const params = new URLSearchParams(window.location.search);
const lang = params.get('lang');
const initialSettings: ChatSettings = {
  topK: 5,
  ignoreTokenLimit: false,
  responseLanguage: isLanguage(lang) ? lang : 'auto',
};
const demo = getDemoConversation(params.get('demo'), isLanguage(lang) ? lang : browserLanguage);

function initialTheme(): Theme {
  try {
    const saved = localStorage.getItem('theme');
    if (saved === 'dark' || saved === 'light') return saved;
  } catch { /* Storage may be disabled. */ }
  return 'system';
}

export default function App() {
  const { messages, isStreaming, notesCount, sendMessage, clearMessages, loadDemoMessages, loadNotesCount } = useChatStore();
  const [settings, setSettings] = useState(initialSettings);
  const [theme, setTheme] = useState(initialTheme);
  const language = settings.responseLanguage === 'auto' ? browserLanguage : settings.responseLanguage;
  const t = copy[language];
  const home = messages.length === 0;
  const maxNotes = Math.min(notesCount || 50, 50);
  const effectiveSettings = { ...settings, topK: Math.min(settings.topK, maxNotes) };

  useEffect(() => {
    loadNotesCount();
    if (demo) loadDemoMessages(demo);
  }, [loadDemoMessages, loadNotesCount]);

  useLayoutEffect(() => {
    document.documentElement.lang = language;
  }, [language]);

  useLayoutEffect(() => {
    const system = window.matchMedia('(prefers-color-scheme: dark)');
    const apply = () => document.documentElement.classList.toggle(
      'dark', theme === 'system' ? system.matches : theme === 'dark',
    );
    apply();
    system.addEventListener('change', apply);
    return () => system.removeEventListener('change', apply);
  }, [theme]);

  function changeTheme(next: Theme) {
    setTheme(next);
    try { localStorage.setItem('theme', next); } catch { /* Session only. */ }
  }

  function changeLanguage(next: ResponseLanguage) {
    setSettings({ ...settings, responseLanguage: next });
    // Only replace a pristine example, never a conversation containing user messages.
    if (!home && messages.every(message => message.id.startsWith('demo-'))) {
      const example = getDemoConversation(params.get('demo'), next === 'auto' ? browserLanguage : next);
      if (example) loadDemoMessages(example);
    }
  }

  function newChat() {
    if (isStreaming || !window.confirm(t.confirm)) return;
    clearMessages();
    const url = new URL(window.location.href);
    url.searchParams.delete('demo');
    window.history.replaceState(null, '', url);
  }

  return (
    <div className="app">
      <header className="app-header">
        <div className="brand"><BookOpenText size={25} />Obsidian RAG Chat</div>
        <div className="header-tools">
          {notesCount !== null && <span className="note-count">{t.count(notesCount)}</span>}
          <label className="language" title={t.language}>
            <Languages size={17} />
            <span>{settings.responseLanguage === 'auto' ? t.auto : languages[language]}</span>
            <ChevronDown size={15} />
            <select
              className="language-select" aria-label={t.language}
              value={settings.responseLanguage}
              onChange={e => changeLanguage(e.target.value as ResponseLanguage)}
            >
              <option value="auto">{t.auto}</option>
              {Object.entries(languages).map(([code, label]) => <option key={code} value={code}>{label}</option>)}
            </select>
          </label>
          {!home && (
            <button className="new-chat" title={t.newChat} aria-label={t.newChat} onClick={newChat} disabled={isStreaming}>
              <SquarePen size={19} />
            </button>
          )}
        </div>
      </header>
      <main className={home ? 'home' : 'chat'}>
        {!home && (
          <Suspense fallback={
            <div className="conversation grid place-items-center" aria-busy="true">
              <LoaderCircle className="motion-safe:animate-spin" />
            </div>
          }>
            <MessageList messages={messages} language={language} />
          </Suspense>
        )}
        <ChatInput
          key={home ? 'home' : 'chat'}
          home={home} language={language} disabled={isStreaming}
          settings={effectiveSettings} onSettings={setSettings}
          maxNotes={maxNotes} notesCount={notesCount}
          theme={theme} onTheme={changeTheme}
          onSend={text => sendMessage(text, effectiveSettings)}
        />
      </main>
    </div>
  );
}
