import type { Language, Message, ResponseLanguage, Source, TokenUsage } from './types';

// Recorded hybrid searches over six fictional notes per language. Keep the
// original result order: the model's citation numbers refer to these positions.
type Turn = {
  query: string;
  answer: string;
  sources: Source[];
  usage: TokenUsage;
  elapsedTime: number;
};

type Example = {
  answer: Turn;
  followup: Turn;
  tag: Turn;
  cachedTime: number;
};

const notes = {
  koSchedule: {
    filename: '회의실 예약 앱 출시 일정.md', section: '확정 일정', tags: ['회의록'],
    text: '## 확정 일정\n\n6월 10일로 잡았던 회의실 예약 앱 출시를 일주일 미뤘다. 새 출시 일정은 6월 17일 오전 10시로 확정했다.\n\n운영팀에서 지난주에 보낸 안내 메일을 정정하고 사내 공지에도 새 일정을 반영하기로 했다.',
  },
  koDelay: {
    filename: '출시 연기 사유.md', section: '중복 예약 문제', tags: ['회의록'],
    text: '## 중복 예약 문제\n\n통신이 느릴 때 예약 버튼을 연달아 누르면 같은 시간에 같은 회의실이 두 번 예약된다.\n수정 후 다시 테스트할 시간이 필요해서 출시를 일주일 미루기로 했다.',
  },
  koChecklist: {
    filename: '출시 전 점검.md', section: '예약과 취소', tags: ['회의록'],
    text: '## 예약과 취소\n\n- 예약 버튼을 연달아 눌러도 예약이 한 건만 생기는지 확인한다.\n- 예약을 취소하면 해당 시간이 캘린더에 다시 빈 시간으로 표시되는지 확인한다.',
  },
  jaSchedule: {
    filename: '会議室予約アプリの公開日.md', section: '決定事項', tags: ['議事録'],
    text: '## 決定事項\n\n6月10日に予定していた会議室予約アプリのリリースを1週間延期し、6月17日午前10時に決定した。\n\n運用チームが先週の案内メールを訂正し、社内のお知らせも更新する。',
  },
  jaDelay: {
    filename: '公開日を変更した理由.md', section: '予約の重複', tags: ['議事録'],
    text: '## 予約の重複\n\n通信が遅いときに予約ボタンを続けて押すと、同じ会議室に同じ時間帯の予約が2件入ってしまう。\n修正後の再テストに時間が必要なので、リリースを1週間延期することにした。',
  },
  jaChecklist: {
    filename: 'リリース前の確認事項.md', section: '予約とキャンセル', tags: ['議事録'],
    text: '## 予約とキャンセル\n\n- 予約ボタンを続けて押しても、予約が1件しか登録されないことを確認する。\n- 予約を取り消した後に、その時間帯がカレンダーで空きに戻ることを確認する。',
  },
  jaDraft: {
    filename: '企画メモ.md', section: '6月1日時点の案', tags: ['企画'],
    text: '## 6月1日時点の案\n\nリリースの候補日は6月10日。正式な日程は来週決める。トップ画面には今すぐ使える会議室と空き時間を表示する。',
  },
  enSchedule: {
    filename: 'Room booking launch.md', section: 'New launch date', tags: ['Meetings'],
    text: '## New launch date\n\nWe moved the launch of the room booking app back one week, from June 10 to June 17 at 10 a.m.\n\nThe operations team will send a correction to last week’s email and update the staff announcement.',
  },
  enDelay: {
    filename: 'Launch delay.md', section: 'Duplicate bookings', tags: ['Meetings'],
    text: '## Duplicate bookings\n\nOn a slow connection, tapping the Book button twice creates two bookings for the same room and time slot.\nWe delayed the launch by one week to give the team time to retest the fix.',
  },
  enChecklist: {
    filename: 'Release checklist.md', section: 'Bookings and cancellations', tags: ['Meetings'],
    text: '## Bookings and cancellations\n\n- Tap the Book button twice in quick succession and check that only one booking is created.\n- Cancel a booking and check that the time slot shows up as available again on the calendar.',
  },
  enDraft: {
    filename: 'Planning notes.md', section: 'June 1 proposal', tags: ['Planning'],
    text: '## June 1 proposal\n\nJune 10 is a possible launch date. We’ll settle on a date next week. The home screen should list available rooms and time slots.',
  },
} satisfies Record<string, Omit<Source, 'score'>>;

const examples: Record<Language, Example> = {
  ko: {
    cachedTime: 0.0012447999906726182,
    answer: {
      query: '회의실 예약 앱, 결국 언제 출시하기로 했지?',
      answer: '회의실 예약 앱은 6월 17일 오전 10시에 출시하기로 확정했어. [노트 1]',
      sources: [
        { ...notes.koSchedule, score: 0.563762230579826 },
        { ...notes.koChecklist, score: 0.5024393740514348 },
        { ...notes.koDelay, score: 0.4760111451131615 },
      ],
      usage: { prompt_tokens: 629, completion_tokens: 33, total_tokens: 662 },
      elapsedTime: 1.4383685000357218,
    },
    followup: {
      query: '근데 왜 미뤘더라?',
      answer: '통신이 느릴 때 예약 버튼을 연달아 누르면 같은 회의실이 같은 시간에 두 번 예약되는 문제가 있었어. 수정한 뒤 다시 테스트할 시간이 필요해서 출시를 일주일 미뤘어. [노트 2]',
      sources: [
        { ...notes.koSchedule, score: 0.6156055647540167 },
        { ...notes.koDelay, score: 0.5032706813483248 },
        { ...notes.koChecklist, score: 0.4964327934516917 },
      ],
      usage: { prompt_tokens: 695, completion_tokens: 59, total_tokens: 754 },
      elapsedTime: 2.983029399998486,
    },
    tag: {
      query: '#회의록 출시 전에 예약 기능은 뭘 테스트하기로 했지?',
      answer: '출시 전에 예약 버튼을 연달아 눌러도 예약이 한 건만 생성되는지, 예약을 취소하면 해당 시간이 캘린더에 빈 시간으로 다시 표시되는지 테스트하기로 했습니다. [노트 1]',
      sources: [
        { ...notes.koChecklist, score: 0.6091058402991019 },
        { ...notes.koDelay, score: 0.4961432059093335 },
        { ...notes.koSchedule, score: 0.430816411742881 },
      ],
      usage: { prompt_tokens: 632, completion_tokens: 57, total_tokens: 689 },
      elapsedTime: 1.2427352999802679,
    },
  },
  ja: {
    cachedTime: 0.0011582000297494233,
    answer: {
      query: '会議室予約アプリのリリース、結局いつになった？',
      answer: '6月17日午前10時に決まりました。[ノート1]',
      sources: [
        { ...notes.jaSchedule, score: 0.6586889535446943 },
        { ...notes.jaChecklist, score: 0.4858681764222715 },
        { ...notes.jaDraft, score: 0.5512110107315181 },
      ],
      usage: { prompt_tokens: 641, completion_tokens: 21, total_tokens: 662 },
      elapsedTime: 1.0481071000103839,
    },
    followup: {
      query: 'なんで延期になったんだっけ？',
      answer: '通信が遅いときに予約ボタンを続けて押すと、同じ会議室の同じ時間帯に予約が2件入る問題があり、修正後の再テストに時間が必要だったため、1週間延期になりました。[ノート2]',
      sources: [
        { ...notes.jaSchedule, score: 0.7159635483101743 },
        { ...notes.jaDelay, score: 0.6153867354975829 },
        { ...notes.jaChecklist, score: 0.5240829315375932 },
      ],
      usage: { prompt_tokens: 702, completion_tokens: 68, total_tokens: 770 },
      elapsedTime: 4.640647199994419,
    },
    tag: {
      query: '#議事録 リリース前に予約機能のどこをテストするんだっけ？',
      answer: 'リリース前には、予約ボタンを続けて押しても予約が1件だけ登録されることと、予約を取り消した後にその時間帯がカレンダーで空きに戻ることを確認します。[ノート 1]',
      sources: [
        { ...notes.jaChecklist, score: 0.6086719598686436 },
        { ...notes.jaDelay, score: 0.5299496676927711 },
        { ...notes.jaSchedule, score: 0.46962148513586754 },
      ],
      usage: { prompt_tokens: 671, completion_tokens: 61, total_tokens: 732 },
      elapsedTime: 1.1859764999826439,
    },
  },
  en: {
    cachedTime: 0.001255400013178587,
    answer: {
      query: 'When is the room booking app going live?',
      answer: 'The room booking app is going live on June 17 at 10 a.m. [노트 1]',
      sources: [
        { ...notes.enSchedule, score: 0.6191615254326213 },
        { ...notes.enDraft, score: 0.5513863040836451 },
        { ...notes.enDelay, score: 0.5029485493596305 },
      ],
      usage: { prompt_tokens: 552, completion_tokens: 27, total_tokens: 579 },
      elapsedTime: 0.9951548000099137,
    },
    followup: {
      query: 'Why was it pushed back?',
      answer: 'On a slow connection, tapping the Book button twice created duplicate bookings for the same room and time slot. The launch was delayed by one week so the team could retest the fix. [노트 2]',
      sources: [
        { ...notes.enSchedule, score: 0.6673304278442667 },
        { ...notes.enDelay, score: 0.5869913094277175 },
        { ...notes.enDraft, score: 0.5216318990164883 },
      ],
      usage: { prompt_tokens: 610, completion_tokens: 47, total_tokens: 657 },
      elapsedTime: 1.718843700014986,
    },
    tag: {
      query: '#Meetings What do we need to test before the booking app goes live?',
      answer: 'Before the booking app goes live, test that tapping the **Book** button twice in quick succession creates only one booking, including on a slow connection. [노트 1] [노트 3] Also test that cancelling a booking makes its time slot available again on the calendar. [노트 1]',
      sources: [
        { ...notes.enChecklist, score: 0.5178634514127602 },
        { ...notes.enSchedule, score: 0.45492476030058104 },
        { ...notes.enDelay, score: 0.4542727835811857 },
      ],
      usage: { prompt_tokens: 569, completion_tokens: 68, total_tokens: 637 },
      elapsedTime: 1.1814685999997891,
    },
  },
};

export function getDemoConversation(mode: string | null, language: ResponseLanguage): Message[] | null {
  const lang = language === 'auto' ? 'en' : language;
  const example = examples[lang];

  function messages(key: 'answer' | 'followup' | 'tag'): Message[] {
    const turn = example[key];
    const cached = mode === 'cache';
    const id = `demo-${lang}-${key}`;
    return [
      { id: `${id}-user`, role: 'user', content: turn.query },
      {
        id: `${id}-assistant`,
        role: 'assistant',
        content: turn.answer,
        sources: turn.sources,
        usage: cached ? { prompt_tokens: 0, completion_tokens: 0, total_tokens: 0 } : turn.usage,
        elapsedTime: cached ? example.cachedTime : turn.elapsedTime,
        cached,
        model: 'gpt-6-luna',
        responseLanguage: lang,
        streaming: false,
      },
    ];
  }

  switch (mode) {
    case 'answer':
    case 'cache': return messages('answer');
    case 'tag': return messages('tag');
    case 'followup': return [...messages('answer'), ...messages('followup')];
    default: return null;
  }
}
