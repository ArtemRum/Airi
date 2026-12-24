// Детерминированный preview без вызова LLM. Логика синхронизирована с backend:
// persona/traits.py (effective value) и persona/expression.py (Turn Expression).

import type { AffectState, TraitName, TraitState } from './types'

export interface PreviewExpression {
  emotion: string
  delivery: string
  intensity: number
  confidence: number
}

export const EMOTION_LABELS: Record<string, string> = {
  neutral: 'нейтрально',
  happy: 'радостно',
  sad: 'грустно',
  curious: 'любопытно',
  empathetic: 'участливо',
  excited: 'воодушевлённо',
  concerned: 'озабоченно',
  confident: 'уверенно',
}

export const DELIVERY_LABELS: Record<string, string> = {
  normal: 'ровно',
  thoughtful: 'вдумчиво',
  hesitant: 'неуверенно',
  warm: 'тепло',
  excited: 'оживлённо',
  calm: 'спокойно',
}

const DELIVERY_BY_EMOTION: Record<string, string> = {
  neutral: 'normal',
  happy: 'excited',
  sad: 'calm',
  curious: 'thoughtful',
  empathetic: 'warm',
  excited: 'excited',
  concerned: 'hesitant',
  confident: 'calm',
}

const SERIOUS_PHRASES = [
  'умер',
  'умерла',
  'потерял',
  'потеряла',
  'потеря',
  'смерть',
  'болею',
  'заболел',
  'заболела',
  'болезнь',
  'трагедия',
  'авария',
  'развод',
  'уволили',
  'депрессия',
  'паника',
  'страшно',
  'тревожно',
  'грустно',
  'тяжело',
  'плохо',
  'обидно',
  'разочарован',
  'разочарована',
  'не получилось',
  'не вышло',
  'устал',
  'устала',
  'больно',
]
const PERSONAL_DISTRESS_PHRASES = [
  'у меня',
  'мне плохо',
  'мне грустно',
  'мне тяжело',
  'мне страшно',
  'мне тревожно',
  'я устал',
  'я устала',
  'у меня не получилось',
  'у меня не вышло',
  'я потерял',
  'я потеряла',
  'я болею',
]
const TECHNICAL_PHRASES = [
  'код',
  'функция',
  'api',
  'sql',
  'ошибка',
  'класс',
  'алгоритм',
  'сервер',
  'python',
  'typescript',
  'интерфейс',
  'запрос',
  'база данных',
  'конфигурация',
  'сборка',
  'ошибка в',
]
const INTERESTING_PHRASES = [
  'идея',
  'интересно',
  'интересная',
  'интересный',
  'что думаешь',
  'как считаешь',
  'что если',
  'предложение',
  'задумка',
  'концепция',
  'как работает',
  'расскажи',
  'объясни',
]

function normalize(text: string): string {
  return (text.toLowerCase().match(/[а-яёa-z-]+/g) ?? []).join(' ')
}

function hasPhrase(normalized: string, phrase: string, honorNegation = true): boolean {
  const haystack = ` ${normalized} `
  const needle = ` ${phrase} `
  let start = 0
  while (true) {
    const index = haystack.indexOf(needle, start)
    if (index < 0) return false
    if (!honorNegation) return true
    const prefix = haystack.slice(0, index).split(/\s+/).slice(-2)
    if (!prefix.some((word) => ['не', 'ни', 'без', 'нет'].includes(word))) return true
    start = index + 1
  }
}

export function classifyPreviewContent(userMessage = ''): string {
  const normalized = normalize(userMessage)
  if (!normalized) return 'neutral'
  for (const phrase of SERIOUS_PHRASES) {
    if (hasPhrase(normalized, phrase, phrase.startsWith('не '))) return 'serious'
  }
  if (TECHNICAL_PHRASES.some((phrase) => hasPhrase(normalized, phrase))) return 'technical'
  if (
    INTERESTING_PHRASES.some((phrase) => hasPhrase(normalized, phrase)) ||
    userMessage.includes('?')
  ) {
    return 'interesting'
  }
  return 'neutral'
}

function isPersonalDistress(userMessage: string): boolean {
  const normalized = normalize(userMessage)
  return PERSONAL_DISTRESS_PHRASES.some((phrase) =>
    hasPhrase(normalized, phrase, phrase.startsWith('не ')),
  )
}

function clamp(value: number, low = 0, high = 1): number {
  return Math.max(low, Math.min(high, value))
}

export function effectiveTraitValue(trait: Pick<TraitState, 'baseline' | 'learned_adjustment'>): number {
  return Math.round(clamp(trait.baseline + trait.learned_adjustment) * 10000) / 10000
}

export function effectiveTraitMap(traits: TraitState[]): Record<TraitName, number> {
  const result = {} as Record<TraitName, number>
  for (const trait of traits) result[trait.trait] = effectiveTraitValue(trait)
  return result
}

export function buildPreviewExpression(
  affect: AffectState,
  effectiveTraits: Record<string, number>,
  userMessage = '',
): PreviewExpression {
  const valence = Number.isFinite(affect.valence) ? affect.valence : 0
  const arousal = Number.isFinite(affect.arousal) ? affect.arousal : 0.35
  const tension = Number.isFinite(affect.tension) ? affect.tension : 0.15
  const engagement = Number.isFinite(affect.engagement) ? affect.engagement : 0.6
  const expressiveness = effectiveTraits.expressiveness ?? 0.65
  const warmth = effectiveTraits.warmth ?? 0.7
  const curiosity = effectiveTraits.curiosity ?? 0.75
  const reflectiveness = effectiveTraits.reflectiveness ?? 0.6
  const content = classifyPreviewContent(userMessage)

  let emotion: string
  if (content === 'serious') {
    if ((isPersonalDistress(userMessage) && warmth >= 0.6) || warmth >= 0.55) emotion = 'empathetic'
    else emotion = 'concerned'
  } else if (content === 'technical' && tension >= 0.55) {
    emotion = 'neutral'
  } else if (content === 'interesting' && curiosity >= 0.5 && tension < 0.55) {
    emotion = 'curious'
  } else if (tension >= 0.55) {
    emotion = 'concerned'
  } else if (valence >= 0.45 && arousal >= 0.55) {
    emotion = expressiveness >= 0.7 ? 'excited' : 'happy'
  } else if (valence >= 0.3) {
    emotion = 'happy'
  } else if (valence <= -0.3) {
    emotion = 'sad'
  } else if (engagement >= 0.65 && curiosity >= 0.65) {
    emotion = 'curious'
  } else {
    emotion = 'neutral'
  }

  let delivery = DELIVERY_BY_EMOTION[emotion] ?? 'normal'
  if (content === 'serious') {
    if (delivery === 'excited' || delivery === 'normal') delivery = warmth >= 0.6 ? 'warm' : 'calm'
  } else if (content === 'technical' && tension >= 0.55 && emotion === 'neutral') {
    delivery = 'calm'
  } else {
    if (delivery === 'normal' && warmth >= 0.8) delivery = 'warm'
    if (delivery === 'normal' && reflectiveness >= 0.8) delivery = 'thoughtful'
  }
  if (content === 'serious' && delivery === 'excited') delivery = 'warm'

  const intensity =
    Math.round(
      clamp(
        (0.3 + 0.35 * Math.abs(valence) + 0.2 * arousal + 0.1 * engagement) *
          (0.65 + 0.35 * expressiveness),
      ) * 10000,
    ) / 10000
  return { emotion, delivery, intensity, confidence: 0.6 }
}
