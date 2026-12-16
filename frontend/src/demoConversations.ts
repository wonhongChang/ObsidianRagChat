import type { Language, Message, ResponseLanguage, Source, TokenUsage } from './types';

// Only sample passages are localized. Live search always returns the note's original words.
type Sample = Omit<Source, 'section' | 'text'> & Record<Language, [section: string, text: string]>;

const samples = {
  architecture: {
    filename: '01_Architecture.md', score: 0.94, tags: ['DemoRAG', 'Architecture'],
    ko: ['다국어 답변 생성', 'Redis에 답변이 없으면 관련 노트를 검색하고, 찾은 내용을 바탕으로 요청한 언어로 답변을 생성한다.'],
    en: ['Multilingual answers', 'On a Redis cache miss, the app retrieves matching notes and generates a new answer in the requested language.'],
    ja: ['多言語での回答生成', 'Redis に回答がない場合は関連するノートを検索し、その内容をもとに指定された言語で回答を生成する。'],
  },
  cache: {
    filename: '02_Sync_Cache_Search.md', score: 0.91, tags: ['DemoRAG', 'Cache'],
    ko: ['캐시 키 구성', '정규화한 질문, 참조 노트 수, 모델, 응답 언어를 캐시 키에 포함한다. 같은 질문이라도 응답 언어가 다르면 별도로 저장한다.'],
    en: ['Cache key design', 'The key includes the normalized query, source count, model and answer language. Answers in different languages are stored separately.'],
    ja: ['キャッシュキーの構成', '正規化した質問文、参照するノートの数、モデル、回答言語をキーに含める。同じ質問でも回答言語が異なれば別々に保存する。'],
  },
  scope: {
    filename: '00_Demo_Index.md', score: 0.97, tags: ['DemoRAG', 'Index'],
    ko: ['태그로 검색 범위 좁히기', '질문에 #DemoRAG 태그를 붙이면 Elasticsearch가 이 태그가 있는 노트만 검색 대상으로 고른다.'],
    en: ['Filtering by tag', 'When a question includes #DemoRAG, Elasticsearch selects only notes that carry that tag.'],
    ja: ['タグによる絞り込み', '質問に #DemoRAG を付けると、Elasticsearch はこのタグが付いたノートだけを検索対象にする。'],
  },
  search: {
    filename: '02_Sync_Cache_Search.md', score: 0.93, tags: ['DemoRAG', 'Search'],
    ko: ['태그 검색과 의미 검색', '하이브리드 검색에서는 태그로 추린 노트 안에서 Qdrant가 질문과 의미가 가까운 구절을 찾는다. 표현이 달라도 검색할 수 있다.'],
    en: ['Semantic search within a tag', 'In hybrid mode, Qdrant ranks passages in the filtered notes by similarity in meaning, even when the wording differs.'],
    ja: ['タグと意味検索', 'ハイブリッド検索では、タグで絞り込んだノートの中から、Qdrant が表現の違いを問わず質問に意味の近い箇所を探す。'],
  },
  followup: {
    filename: '03_Followup_and_Quality.md', score: 0.95, tags: ['DemoRAG', 'Followup'],
    ko: ['후속 질문 처리', '앞 대화를 알아야 이해할 수 있는 질문은 최근 대화를 참고해 그 자체로 뜻이 통하는 검색문으로 바꾼다.'],
    en: ['Follow-up questions', 'The app uses recent conversation context to rewrite ambiguous follow-up questions as standalone search queries.'],
    ja: ['追加の質問への対応', '前のやり取りがないと意味が通じない質問は、直近の会話をもとに、単独でも意味が通じる検索文に書き直す。'],
  },
  history: {
    filename: '02_Sync_Cache_Search.md', score: 0.9, tags: ['DemoRAG', 'Cache'],
    ko: ['대화별 캐시 구분', '이전 대화에 의존하는 질문에만 대화 이력의 해시값을 캐시 키에 추가한다.'],
    en: ['Conversation-specific cache entries', 'A hash of the chat history is added to the cache key only when the question depends on that history.'],
    ja: ['会話ごとのキャッシュ', '直前の会話に依存する質問に限り、会話履歴のハッシュ値をキャッシュキーに追加する。'],
  },
} satisfies Record<string, Sample>;

function source(name: keyof typeof samples, language: Language): Source {
  const sample = samples[name];
  const [section, text] = sample[language];
  const { filename, tags, score } = sample;
  return { filename, tags, score, section, text };
}

const USAGE: TokenUsage = {
  prompt_tokens: 1248,
  completion_tokens: 284,
  total_tokens: 1532,
};

const ANSWERS: Record<Exclude<ResponseLanguage, 'auto'>, { query: string; answer: string }> = {
  ko: {
    query: '#DemoRAG 같은 질문을 영어로 다시 물어보면 한국어 답변이 나와?',
    answer: `응답 언어를 **영어로 바꾸면** 한국어로 저장한 답변을 그대로 쓰지 않아요. Redis에서 이전 답변을 찾을 때 질문뿐 아니라 응답 언어도 함께 확인하거든요. [노트 2]

저장된 영어 답변이 없으면 노트를 다시 검색해 영어로 답변을 만들어요. [노트 1]`,
  },
  en: {
    query: '#DemoRAG If I switch the answer language to English, will I get the cached Korean answer?',
    answer: `No. The **answer language** is part of the Redis cache key. The same question with English selected looks up a different entry from the one saved in Korean. [Note 2]

If there’s no English entry, the app searches your notes and generates a new answer in English. [Note 1]`,
  },
  ja: {
    query: '#DemoRAG 回答言語を英語に変えても、前に保存された韓国語の回答が出てくる？',
    answer: `英語に切り替えると、韓国語で保存した回答は使われません。Redis で回答を探すときに、質問文と一緒に**回答言語**も照合するためです。[ノート 2]

英語の回答が保存されていなければ、ノートをもう一度検索して英語で回答を作ります。[ノート 1]`,
  },
};

const TAG_ANSWERS: Record<Exclude<ResponseLanguage, 'auto'>, { query: string; answer: string }> = {
  ko: {
    query: '#DemoRAG 태그를 붙이면 검색 범위가 어떻게 달라져?',
    answer: `먼저 **Elasticsearch**가 #DemoRAG 태그가 붙은 노트만 골라요. 질문과 같은 단어가 있어도 이 태그가 없는 노트는 검색 대상에서 빠져요. [노트 1]

하이브리드 검색에서는 **Qdrant**가 이 노트 안에서 질문과 의미가 가까운 구절을 찾아요. 예를 들어 ‘검색 순서’라고 물어도 ‘처리 흐름’이라고 적힌 문단을 찾을 수 있어요. [노트 2]`,
  },
  en: {
    query: '#DemoRAG How does a tag change which notes are searched?',
    answer: `First, **Elasticsearch** selects only the notes tagged #DemoRAG. An untagged note is left out even if it contains the exact words you typed. [Note 1]

In hybrid mode, **Qdrant** then looks for passages with a similar meaning within those notes. A question about “search steps” could match a paragraph titled “retrieval flow.” [Note 2]`,
  },
  ja: {
    query: '#DemoRAG タグを付けると検索範囲はどう変わる？',
    answer: `まず **Elasticsearch** が #DemoRAG のタグが付いたノートだけを選びます。質問と同じ言葉が書いてあっても、このタグがなければ検索対象にはなりません。[ノート 1]

ハイブリッド検索では、次に **Qdrant** がその範囲で質問に意味の近い箇所を探します。たとえば「検索の手順」と聞くと、「処理の流れ」と書いた段落も候補になります。[ノート 2]`,
  },
};

const FOLLOWUP_ANSWERS: Record<Exclude<ResponseLanguage, 'auto'>, {
  firstQuery: string;
  firstAnswer: string;
  followupQuery: string;
  followupAnswer: string;
}> = {
  ko: {
    firstQuery: '#DemoRAG 같은 질문인지 어떻게 판단해?',
    firstAnswer: '저장된 답변을 다시 쓰려면 질문의 표기를 정리한 뒤, 참조할 노트 수와 모델, 응답 언어까지 비교해요. [노트 1]',
    followupQuery: '그럼 “그건 왜 그래?”처럼 앞 질문이 필요한 경우는?',
    followupAnswer: '“그건”이 가리키는 대상을 알 수 있도록 앞선 대화를 참고해 검색할 질문을 다시 만들어요. [노트 1] 같은 문장이라도 앞 대화가 다르면 이전 답변을 잘못 가져오지 않도록 대화 내용도 구분해요. [노트 2]',
  },
  en: {
    firstQuery: '#DemoRAG What has to match to reuse an answer?',
    firstAnswer: 'The app checks the normalized question, the number of sources requested, the model and the answer language. [Note 1]',
    followupQuery: 'What about a follow-up like “Why is that?”',
    followupAnswer: 'The app uses the conversation to work out what “that” refers to and rewrites the question for search. [Note 1] It also distinguishes between conversations when looking up the answer, so identical wording in two different discussions need not return the same result. [Note 2]',
  },
  ja: {
    firstQuery: '#DemoRAG 保存した回答をもう一度使う条件は？',
    firstAnswer: '質問文の表記を整えたうえで、参照するノートの数、モデル、回答言語も一致するか確認します。[ノート 1]',
    followupQuery: '「それはなぜ？」のように、前の質問が必要なときは？',
    followupAnswer: '「それ」が何を指すのか、直前のやり取りをもとに検索用の質問を書き直します。[ノート 1] 保存した回答を探すときも会話の内容を区別するので、別の話題で聞いた「それはなぜ？」への回答は使われません。[ノート 2]',
  },
};

function makeAnswerConversation(language: Exclude<ResponseLanguage, 'auto'>, cached = false): Message[] {
  const item = ANSWERS[language];
  return [
    {
      id: `demo-${language}-user`,
      role: 'user',
      content: item.query,
    },
    {
      id: `demo-${language}-assistant`,
      role: 'assistant',
      content: item.answer,
      sources: [source('architecture', language), source('cache', language)],
      usage: cached ? { prompt_tokens: 0, completion_tokens: 0, total_tokens: 0 } : USAGE,
      elapsedTime: cached ? 0.014 : 2.38,
      cached,
      responseLanguage: language,
      streaming: false,
    },
  ];
}

function makeTagConversation(language: Exclude<ResponseLanguage, 'auto'>): Message[] {
  const item = TAG_ANSWERS[language];
  return [
    {
      id: `demo-${language}-tag-user`,
      role: 'user',
      content: item.query,
    },
    {
      id: `demo-${language}-tag-assistant`,
      role: 'assistant',
      content: item.answer,
      sources: [source('scope', language), source('search', language)],
      usage: { prompt_tokens: 982, completion_tokens: 246, total_tokens: 1228 },
      elapsedTime: 1.86,
      cached: false,
      responseLanguage: language,
      streaming: false,
    },
  ];
}

function makeFollowupConversation(language: Exclude<ResponseLanguage, 'auto'>): Message[] {
  const item = FOLLOWUP_ANSWERS[language];
  return [
    {
      id: `demo-${language}-followup-first-user`,
      role: 'user',
      content: item.firstQuery,
    },
    {
      id: `demo-${language}-followup-first-assistant`,
      role: 'assistant',
      content: item.firstAnswer,
      sources: [source('cache', language)],
      usage: { prompt_tokens: 894, completion_tokens: 128, total_tokens: 1022 },
      elapsedTime: 1.74,
      cached: false,
      responseLanguage: language,
      streaming: false,
    },
    {
      id: `demo-${language}-followup-second-user`,
      role: 'user',
      content: item.followupQuery,
    },
    {
      id: `demo-${language}-followup-second-assistant`,
      role: 'assistant',
      content: item.followupAnswer,
      sources: [source('followup', language), source('history', language)],
      usage: { prompt_tokens: 1326, completion_tokens: 218, total_tokens: 1544 },
      elapsedTime: 2.12,
      cached: false,
      responseLanguage: language,
      streaming: false,
    },
  ];
}

export function getDemoConversation(mode: string | null, language: ResponseLanguage): Message[] | null {
  if (!mode) return null;
  const fixedLanguage = language === 'auto' ? 'en' : language;

  if (mode === 'answer') return makeAnswerConversation(fixedLanguage);
  if (mode === 'tag') return makeTagConversation(fixedLanguage);
  if (mode === 'followup') return makeFollowupConversation(fixedLanguage);
  if (mode === 'cache') return makeAnswerConversation(fixedLanguage, true);

  return null;
}
