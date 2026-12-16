import { create } from 'zustand';
import { streamSSE } from '../api/stream';
import { CHAT_MODEL } from '../types';
import type { ApiMessage, ChatSettings, Message, Source, TokenUsage } from '../types';

interface ChatStore {
  messages: Message[];
  isStreaming: boolean;
  notesCount: number | null;
  sendMessage: (query: string, settings: ChatSettings) => Promise<void>;
  clearMessages: () => void;
  loadDemoMessages: (messages: Message[]) => void;
  loadNotesCount: () => Promise<void>;
}

export const useChatStore = create<ChatStore>((set, get) => ({
  messages: [],
  isStreaming: false,
  notesCount: null,

  async loadNotesCount() {
    try {
      const res = await fetch('/api/notes/count');
      const data = await res.json();
      if (res.ok && data.success) set({ notesCount: data.count });
    } catch {
      // Unavailable and empty are different states.
    }
  },

  async sendMessage(query, settings) {
    const { messages, isStreaming } = get();
    if (isStreaming) return;

    // API 전송용 — UI 전용 필드 제거
    const apiHistory: ApiMessage[] = messages
      .filter((m, i) => !m.error && !messages[i + 1]?.error)
      .map(({ role, content }) => ({ role, content }))
      .slice(-15);

    const assistantId = crypto.randomUUID();

    set({
      isStreaming: true,
      messages: [
        ...messages,
        { id: crypto.randomUUID(), role: 'user', content: query },
        {
          id: assistantId,
          role: 'assistant',
          content: '',
          model: CHAT_MODEL,
          responseLanguage: settings.responseLanguage,
          streaming: true,
        },
      ],
    });

    let accumulated = '';
    let completed = false;

    try {
      for await (const event of streamSSE('/api/search/stream', {
        query,
        history: apiHistory,
        top_k: settings.topK,
        ignore_token_limit: settings.ignoreTokenLimit,
        response_language: settings.responseLanguage,
      })) {
        if (event.type === 'error') throw new Error(String(event.message ?? 'Incomplete answer'));
        if (event.type === 'done') completed = true;
        set((s) => ({
          messages: s.messages.map((m) => {
            if (m.id !== assistantId) return m;
            if (event.type === 'token') {
              accumulated += event.content as string;
              return { ...m, content: accumulated };
            }
            if (event.type === 'sources') {
              return { ...m, sources: event.sources as Source[] };
            }
            if (event.type === 'done') {
              return {
                ...m,
                streaming: false,
                usage: event.usage as TokenUsage,
                elapsedTime: event.elapsed_time as number,
                cached: event.cached as boolean,
                model: CHAT_MODEL,
                responseLanguage: settings.responseLanguage,
              };
            }
            return m;
          }),
        }));
      }
      if (!completed) throw new Error('Incomplete answer');
    } catch {
      set((s) => ({
        messages: s.messages.map((m) =>
          m.id === assistantId
            ? { ...m, content: '', error: true, streaming: false, sources: undefined }
            : m,
        ),
      }));
    } finally {
      set({ isStreaming: false });
    }
  },

  clearMessages: () => set({ messages: [] }),
  loadDemoMessages: (messages) => set({ messages, isStreaming: false }),
}));
