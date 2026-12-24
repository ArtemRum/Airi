/** Подписи для перечислений предпочтений общения (идентификаторы приходят от backend). */
export const PREFERENCE_LABELS: Record<string, string> = {
  question_frequency: 'Встречные вопросы',
  emoji: 'Эмодзи',
  structure: 'Формат ответа',
  explanations: 'Объяснения',
  long_messages: 'Длинные сообщения',
  voice_visual_importance: 'Важность в голосе и образе',
  fewer: 'Меньше вопросов',
  balanced: 'По ситуации',
  more: 'Чаще задавать вопросы',
  never: 'Без эмодзи',
  rarely: 'Изредка',
  often: 'Охотно',
  structured: 'Списками и блоками',
  freeform: 'Свободная форма',
  mixed: 'Как удобнее',
  just_answer: 'Только ответ',
  fine: 'Нормально',
  prefer_short: 'Предпочитаю короче',
  depends: 'Зависит от темы',
  not_important: 'Не важно',
  somewhat: 'Немного важно',
  important: 'Важно',
}

export function preferenceLabel(value: string): string {
  return PREFERENCE_LABELS[value] ?? value
}
