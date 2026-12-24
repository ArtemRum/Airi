import type {
  SetupAnswers,
  SetupCatalog,
  SetupPreview,
  SetupStatus,
  SetupStatusValue,
} from '../components/setup/types'

const option = (id: string, label: string, description = '', group = '', capability_id = '') => ({
  id,
  label,
  description,
  group,
  capability_id,
})

export const MOCK_CATALOG: SetupCatalog = {
  roles: [
    option('close_companion', 'Близкий компаньон', 'Повседневное общение'),
    option('smart_assistant', 'Умный помощник', 'Задачи и решения'),
    option('creative_partner', 'Партнёр по творчеству', 'Идеи и проекты'),
    option('interest_friend', 'Друг по интересам', 'Общие увлечения'),
    option('a_bit_of_everything', 'Всего понемногу', 'Сочетание ролей'),
    option('other', 'Другое', 'Своя роль'),
  ],
  traits: [
    option('warm', 'Тёплая и заботливая'),
    option('curious', 'Любознательная и увлечённая'),
    option('playful', 'Игривая и с чувством юмора'),
    option('calm', 'Спокойная и рассудительная'),
    option('direct', 'Прямая и честная'),
    option('shy', 'Застенчивая и немного сдержанная'),
    option('energetic', 'Энергичная и общительная'),
    option('thoughtful', 'Задумчивая и склонная к размышлениям'),
  ],
  communication_styles: [
    option('detailed', 'Подробно и обстоятельно'),
    option('brief', 'Кратко и по существу'),
    option('casual', 'Непринуждённо'),
    option('direct', 'Прямо и честно'),
    option('gentle', 'Мягко и деликатно'),
    option('humorous', 'С юмором'),
  ],
  emotion_styles: [
    option('restrained', 'Сдержанно'),
    option('natural', 'Естественно'),
    option('expressive', 'Выразительно'),
    option('vivid', 'Очень эмоционально'),
  ],
  initiative_levels: [
    option('reactive', 'Реактивная'),
    option('balanced', 'Сбалансированная'),
    option('proactive', 'Инициативная'),
  ],
  initiative_categories: [
    option('conversational', 'Темы для разговора'),
    option('contextual', 'Подсказки по контексту'),
    option('memory', 'Связи с памятью'),
    option('task', 'Задачи и планы', 'Пока отключено в runtime'),
  ],
  memory_categories: [
    option('important_events', 'Важные события и разговоры'),
    option('interests', 'Твои интересы и увлечения'),
    option('preferences', 'Твои предпочтения'),
    option('projects', 'Твои проекты и рабочий процесс'),
    option('tasks', 'Незавершённые задачи и планы'),
    option('decisions', 'Принятые решения и договорённости'),
    option('discussion_details', 'Важные подробности предыдущих обсуждений'),
  ],
  memory_capture_modes: [
    option('auto', 'Да, автоматически'),
    option('auto_confirm_important', 'Да, но особенно важные требуют подтверждения'),
    option('on_request', 'Только по моей просьбе'),
    option('undecided', 'Пока не уверен'),
  ],
  boundary_options: [
    option('info_analyze', 'Самостоятельно анализировать информацию', '', 'Информация', 'info_analysis'),
    option('local_confirm', 'Изменять файлы только после подтверждения', '', 'Локальные ресурсы'),
    option(
      'preapproved_tasks',
      'Самостоятельно выполнять заранее разрешённые задачи',
      'Пока не поддерживается',
      'Автономность',
      'preapproved_task_execution',
    ),
  ],
  autonomy_options: [
    option('reactive_only', 'Только отвечать на обращения'),
    option('plan_suggestions', 'Предлагать планы и идеи'),
    option('preapproved_tasks', 'Выполнять заранее разрешённые задачи'),
  ],
  capability_groups: [
    {
      id: 'communication_leisure',
      label: 'Общение и досуг',
      capabilities: ['voice_chat'],
    },
    {
      id: 'organization',
      label: 'Организация',
      capabilities: ['task_reminders'],
    },
    {
      id: 'visual_embodiment',
      label: 'Визуальное воплощение',
      capabilities: ['animated_avatar'],
    },
  ],
  capabilities: [
    {
      id: 'voice_chat',
      name: 'Общаться голосом',
      description: 'STT и TTS',
      status: 'available',
      status_label: 'Доступно сейчас',
      related_components: ['VoiceManager'],
      availability: 'При настроенных моделях',
      requirements: [],
    },
    {
      id: 'task_reminders',
      name: 'Напоминать о задачах',
      description: 'Напоминания',
      status: 'in_development',
      status_label: 'В разработке',
      related_components: ['Scheduler'],
      availability: 'Планировщик не реализован',
      requirements: ['Scheduler'],
    },
    {
      id: 'animated_avatar',
      name: 'Иметь анимированный аватар',
      description: 'Аватар',
      status: 'unsupported',
      status_label: 'Пока не поддерживается',
      related_components: ['AvatarEngine'],
      availability: 'Avatar Engine не реализован',
      requirements: ['AvatarEngine'],
    },
    {
      id: 'info_analysis',
      name: 'Анализировать доступную информацию',
      description: 'Анализ',
      status: 'available',
      status_label: 'Доступно сейчас',
      related_components: ['ChatService'],
      availability: 'В рамках диалога',
      requirements: [],
    },
    {
      id: 'preapproved_task_execution',
      name: 'Самостоятельно выполнять заранее разрешённые задачи',
      description: 'Автономные задачи',
      status: 'unsupported',
      status_label: 'Пока не поддерживается',
      related_components: ['ActivityEngine'],
      availability: 'Activity Engine не реализован',
      requirements: [],
    },
  ],
  preferences: {
    question_frequency: ['fewer', 'balanced', 'more'],
    emoji: ['never', 'rarely', 'often'],
    structure: ['structured', 'freeform', 'mixed'],
    explanations: ['more', 'balanced', 'just_answer'],
    long_messages: ['fine', 'prefer_short', 'depends'],
    voice_visual_importance: ['not_important', 'somewhat', 'important'],
  },
}

export const EMPTY_SETUP_ANSWERS: SetupAnswers = {
  schema_version: 1,
  role: { primary: null, secondary: [], custom_description: '' },
  personality: { selected: [], priority: [], free_text: '' },
  communication: {
    styles: [],
    question_frequency: null,
    emoji: null,
    structure: null,
    explanations: null,
    long_messages: null,
  },
  emotion: { style: null, voice_visual_importance: null },
  initiative: { level: null, categories: null },
  memory: { categories: [], capture_mode: null },
  capabilities: { desired_ids: [], priority_ids: [] },
  boundaries: { choices: [], autonomy: null, require_confirmation: null },
  free_description: '',
}

export interface MockSetupState {
  status: SetupStatusValue
  draft: SetupAnswers | null
  draft_step: number
  applied: SetupAnswers | null
}

export function createMockSetupState(): MockSetupState {
  return { status: 'not_started', draft: null, draft_step: 0, applied: null }
}

export function setupStatusResponse(state: MockSetupState): SetupStatus {
  return {
    status: state.status,
    schema_version: 1,
    has_draft: state.draft !== null,
    draft_step: state.draft_step,
    draft: state.draft,
    applied: state.applied,
    applied_at: state.applied ? new Date().toISOString() : null,
    updated_at: new Date().toISOString(),
    catalog: MOCK_CATALOG,
    suggested_answers: state.applied ?? EMPTY_SETUP_ANSWERS,
  }
}

export function setupPreviewResponse(answers: SetupAnswers): SetupPreview {
  const role = answers.role.primary
    ? MOCK_CATALOG.roles.find((item) => item.id === answers.role.primary)?.label
    : null
  const capabilities = answers.capabilities.desired_ids
    .map((id) => MOCK_CATALOG.capabilities.find((item) => item.id === id))
    .filter((item): item is NonNullable<typeof item> => Boolean(item))
    .map((item) => ({
      id: item.id,
      name: item.name,
      status: item.status,
      status_label: item.status_label,
      priority: answers.capabilities.priority_ids.includes(item.id),
      source: 'capabilities',
      grants_permission: false as const,
    }))
  return {
    schema_version: 1,
    intro: role ? `Похоже, тебе нужен компаньон: ${role.toLowerCase()}.` : 'Давай знакомиться.',
    sections: {
      identity: role ? [`Роль: ${role}.`] : [],
      memory: answers.memory.categories,
      boundaries: answers.boundaries.choices,
    },
    changes: {},
    capabilities,
    limitations: capabilities
      .filter((item) => item.status !== 'available')
      .map((item) => `${item.name}: ${item.status_label}`),
    warnings: [],
  }
}
