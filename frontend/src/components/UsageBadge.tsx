import { useEffect, useId, useState } from 'react';
import { Check, ChevronDown, Copy } from 'lucide-react';
import type { Language, Message } from '../types';
import { copy as ui } from '../copy';

interface Props {
  message: Message;
  language: Language;
}

const LANGUAGES = { ko: '한국어', en: 'English', ja: '日本語' };
const COPY = {
  ko: {
    cached: '캐시됨', seconds: '초', details: '응답 상세', tokens: '토큰', input: '입력', output: '출력',
    copy: '답변 복사', copied: '복사됨', failed: '복사하지 못했어요.',
  },
  en: {
    cached: 'Cached', seconds: 's', details: 'Details', tokens: 'tokens', input: 'Input', output: 'Output',
    copy: 'Copy answer', copied: 'Copied', failed: 'Could not copy.',
  },
  ja: {
    cached: 'キャッシュ', seconds: '秒', details: '回答の詳細', tokens: 'トークン', input: '入力', output: '出力',
    copy: '回答をコピー', copied: 'コピーしました', failed: 'コピーできませんでした。',
  },
};

export function UsageBadge({ message, language }: Props) {
  const { content, usage, elapsedTime, cached, model, responseLanguage } = message;
  const copy = COPY[language];
  const detailsId = useId();
  const [expanded, setExpanded] = useState(false);
  const [status, setStatus] = useState<'copied' | 'failed' | null>(null);
  const showTokens = usage && !cached && typeof usage.total_tokens === 'number';

  useEffect(() => {
    if (!status) return;
    const timer = window.setTimeout(() => setStatus(null), 2000);
    return () => window.clearTimeout(timer);
  }, [status]);

  const copyAnswer = async () => {
    try {
      await navigator.clipboard.writeText(content);
      setStatus('copied');
    } catch {
      setStatus('failed');
    }
  };

  return (
    <footer className="answer-meta">
      {cached && <span className="cache-hit">{copy.cached}</span>}
      {typeof elapsedTime === 'number' && <span>{elapsedTime.toFixed(cached ? 3 : 2)}{copy.seconds}</span>}
      {(model || responseLanguage || showTokens) && (
        <button type="button" className="usage-button" aria-expanded={expanded} aria-controls={detailsId}
          onClick={() => setExpanded(!expanded)}>
          {copy.details}<ChevronDown size={14} aria-hidden="true" />
        </button>
      )}
      <span className="copy-status" role="status">{status && copy[status]}</span>
      <button type="button" className="copy-answer" title={copy.copy} aria-label={copy.copy}
        onClick={copyAnswer}>
        {status === 'copied' ? <Check size={17} /> : <Copy size={16} />}
      </button>
      <div id={detailsId} className="usage-details" hidden={!expanded}>
        {model && <span>{model}</span>}
        {responseLanguage && <span>{responseLanguage === 'auto' ? ui[language].auto : LANGUAGES[responseLanguage]}</span>}
        {showTokens && (
          <>
            <span>{usage.total_tokens.toLocaleString(language)} {copy.tokens}</span>
            <span>{copy.input} {usage.prompt_tokens.toLocaleString(language)}</span>
            <span>{copy.output} {usage.completion_tokens.toLocaleString(language)}</span>
          </>
        )}
      </div>
    </footer>
  );
}
