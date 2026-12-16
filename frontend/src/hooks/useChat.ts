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
    let sources: Source[] | undefined;
    let completion: Partial<Message> | undefined;

    try {
      for await (const event of streamSSE('/api/search/stream', {
        query,
        history: apiHistory,
        top_k: settings.topK,
        ignore_token_limit: settings.ignoreTokenLimit,
        response_language: settings.responseLanguage,
      })) {
        if (completion) throw new Error('Unexpected data after done');
        if (event.type === 'token' && !sources && typeof event.content === 'string') {
          accumulated += event.content;
          set((s) => ({
            messages: s.messages.map((m) => m.id === assistantId ? { ...m, content: accumulated } : m),
          }));
        } else if (event.type === 'sources' && !sources && Array.isArray(event.sources)) {
          if (event.sources.some(source =>
            typeof source?.filename !== 'string'
            || (source.section != null && typeof source.section !== 'string')
            || (source.text != null && typeof source.text !== 'string')
            || (source.tags != null && (!Array.isArray(source.tags)
              || source.tags.some((tag: unknown) => typeof tag !== 'string')))
          )) {
            throw new Error('Invalid source');
          }
          sources = event.sources;
        } else if (event.type === 'done' && sources && accumulated.trim()) {
          // Only cache hits omit the final answer. Never overwrite already displayed deltas.
          if (event.answer !== accumulated && !(event.cached === true && event.answer === undefined)) {
            throw new Error('Answer mismatch');
          }
          const usage = event.usage as TokenUsage | null;
          completion = {
            streaming: false,
            sources,
            usage: usage && [usage.total_tokens, usage.prompt_tokens, usage.completion_tokens].every(Number.isFinite)
              ? usage : undefined,
            elapsedTime: event.elapsed_time as number,
            cached: event.cached === true,
          };
        } else {
          throw new Error('Invalid answer stream');
        }
      }
      // Do not enable copying until the stream ends cleanly after exactly one done.
      if (!completion) throw new Error('Incomplete answer');
      set((s) => ({
        messages: s.messages.map((m) => m.id === assistantId ? { ...m, ...completion } : m),
      }));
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
