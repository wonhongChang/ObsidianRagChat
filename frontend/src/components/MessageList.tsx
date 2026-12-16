import { useLayoutEffect, useRef } from 'react';
import type { Language, Message } from '../types';
import { ChatMessage } from './ChatMessage';

interface Props {
  messages: Message[];
  language: Language;
}

export default function MessageList({ messages, language }: Props) {
  const list = useRef<HTMLDivElement>(null);
  const follow = useRef(true);

  // Follow new tokens unless the reader has scrolled up to inspect an earlier answer.
  useLayoutEffect(() => { follow.current = true; }, [messages.length]);
  useLayoutEffect(() => {
    const el = list.current;
    // A prefilled conversation should open at the question, not halfway into its answer.
    if (el && follow.current && !messages.at(-1)?.id.startsWith('demo-')) {
      el.scrollTop = el.scrollHeight;
    }
  }, [messages]);

  return (
    <div
      className="conversation" ref={list}
      onScroll={({ currentTarget: el }) => {
        follow.current = el.scrollHeight - el.clientHeight - el.scrollTop < 48;
      }}
    >
      <div className="column messages">
        {messages.map(message => <ChatMessage key={message.id} message={message} language={language} />)}
      </div>
    </div>
  );
}
