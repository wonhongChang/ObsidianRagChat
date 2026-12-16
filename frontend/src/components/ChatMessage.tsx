import { useId } from 'react';
import ReactMarkdown from 'react-markdown';
import rehypeHighlight from 'rehype-highlight';
import type { Parent, RootContent } from 'hast';
import 'highlight.js/styles/github-dark.css';
import type { Language, Message } from '../types';
import { copy as ui } from '../copy';
import { SourceList } from './SourceList';
import { UsageBadge } from './UsageBadge';
import './answers.css';

interface Props {
  message: Message;
  language: Language;
}

const COPY = {
  ko: { source: '출처', error: '답변을 받지 못했어요. 잠시 후 다시 시도해 주세요.' },
  en: { source: 'Source', error: 'Could not load the answer. Please try again.' },
  ja: { source: '出典', error: '回答を取得できませんでした。しばらくしてからもう一度お試しください。' },
};

// Match citations in Markdown text only. Rewriting the raw string would also
// turn examples inside code blocks and labels inside links into buttons.
function citations() {
  return function visit(parent: Parent) {
    parent.children = parent.children.flatMap((node): RootContent[] => {
      if (node.type === 'element' && !['pre', 'code', 'a'].includes(node.tagName)) visit(node);
      if (node.type !== 'text') return [node];
      const parts = node.value.split(/(\[(?:노트|ノート|Note)?\s*\d+\])/i);
      return parts.map((value, index) => {
        const text = { type: 'text', value } as const;
        if (index % 2 === 0) return text;
        return {
          type: 'element', tagName: 'button', children: [text],
          properties: { value: value.replace(/\D/g, '') },
        };
      });
    });
  };
}

function revealSource(id: string) {
  const row = document.getElementById(id);
  if (!(row instanceof HTMLDetailsElement)) return;
  row.open = true;
  row.querySelector('summary')?.focus({ preventScroll: true });
  row.scrollIntoView({ block: 'nearest' });
}

export function ChatMessage({ message, language }: Props) {
  const sourceId = useId();
  const copy = COPY[language];
  const sources = message.sources ?? [];

  if (message.role === 'user') {
    return (
      <p className="chat-question">
        {message.content.split(/(#[\p{L}\p{N}_]+)/u).map((part, i) =>
          i % 2 ? <span key={i}>{part}</span> : part,
        )}
      </p>
    );
  }
  if (message.error) return <p role="alert" className="answer-error">{copy.error}</p>;

  return (
    <article className="chat-answer" aria-busy={message.streaming}>
      <div className="answer-markdown prose dark:prose-invert">
        <ReactMarkdown
          rehypePlugins={sources.length ? [rehypeHighlight, citations] : [rehypeHighlight]}
          components={{
            button: ({ value, children }) => {
              const n = Number(value);
              const source = sources[n - 1];
              if (!source) return children;
              const id = `${sourceId}-${n}`;
              const label = `${copy.source} ${n}: ${source.filename}`;
              return (
                <button type="button" className="citation" title={label} aria-label={label}
                  aria-controls={id} onClick={() => revealSource(id)}>
                  [{n}]
                </button>
              );
            },
          }}
        >
          {message.content}
        </ReactMarkdown>
        {message.streaming && (
          <span className="answer-cursor" role="status"><span className="sr-only">{ui[language].sending}</span></span>
        )}
      </div>
      {sources.length > 0 && <SourceList sources={sources} sourceId={sourceId} language={language} />}
      {!message.streaming && <UsageBadge message={message} language={language} />}
    </article>
  );
}
