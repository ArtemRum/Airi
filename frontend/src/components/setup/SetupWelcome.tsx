interface SetupWelcomeProps {
  rerun: boolean
  onStart: () => void
  onLater: () => void
}

export function SetupWelcome({ rerun, onStart, onLater }: SetupWelcomeProps) {
  return (
    <div>
      <div className="flex items-center gap-3">
        <span className="flex h-10 w-10 items-center justify-center rounded-2xl bg-indigo-500/20 text-lg text-indigo-200">
          ✦
        </span>
        <div>
          <h2 className="text-lg font-semibold text-slate-100">
            {rerun ? 'Давай настроим Airi заново' : 'Привет! Давай немного познакомимся'}
          </h2>
          <p className="text-xs text-slate-500">Airi Setup Wizard</p>
        </div>
      </div>

      <div className="mt-5 space-y-3 text-sm leading-relaxed text-slate-300">
        {rerun ? (
          <p>
            Текущие настройки уже загружены. Можно изменить только то, что хочется, — всё остальное
            останется на месте, включая накопленный опыт и голос.
          </p>
        ) : (
          <>
            <p>
              Мне хотелось бы узнать, какой компаньон тебе нужен, как тебе нравится общаться и чем я
              могла бы помогать.
            </p>
            <p>
              Здесь нет правильных или неправильных ответов. Ты всегда сможешь изменить свои решения
              позже.
            </p>
          </>
        )}
        <p className="text-xs text-slate-500">
          Это короткое знакомство не обязательно: обычный чат работает и без него.
        </p>
      </div>

      <div className="mt-7 flex flex-wrap justify-end gap-2">
        <button
          type="button"
          onClick={onLater}
          className="rounded-lg px-3 py-2 text-xs text-slate-400 hover:text-slate-200"
        >
          Настроить позже
        </button>
        <button
          type="button"
          onClick={onStart}
          className="rounded-lg bg-indigo-500 px-4 py-2 text-xs font-medium text-white hover:bg-indigo-400"
        >
          Начать знакомство
        </button>
      </div>
    </div>
  )
}
