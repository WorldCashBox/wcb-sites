import { useState, useEffect } from "react";
import type { RequestBot } from "./BotWorkspace";
import css from "./chat.module.css";

type Rule = {
  id: string;
  label: string;
  answer: string;
  keywords: string[];
  previous: string[];
  secondary: boolean;
  budget?: string;
  catalog?: string;
  category?: string;
};
type Policy = {
  products: Record<string, string[]>;
  mode: string;
  version: number;
  knowledge: string;
  instructions: string;
  fallback: string;
  entries: Rule[];
};
type Result = {
  kind: string;
  reply: { answer: string; id: string };
  user?: string;
};

function Words({
  label,
  values,
  change,
}: {
  label: string;
  values: string[];
  change: (v: string[]) => void;
}) {
  return (
    <label>
      {label}
      <input
        value={values.join(",")}
        onChange={(e) => change(e.target.value.split(","))}
      />
    </label>
  );
}

export default function PolicyEditor({
  site,
  url,
  api,
}: {
  site: string;
  url: string;
  api: RequestBot;
}) {
  const [policy, set] = useState<Policy>();
  const [notice, tell] = useState("");
  const [dirty, mark] = useState(false);
  const [busy, wait] = useState(false);
  const [selected, pick] = useState(0);
  const [message, ask] = useState("");
  const [previous, context] = useState("");
  const [result, display] = useState<Result>();
  useEffect(() => {
    api<Policy>(url + "/policy")
      .then(set)
      .catch(() => tell("Не удалось загрузить правила"));
  }, [api, url]);
  if (!policy) return <p>{notice || "Загрузка…"}</p>;
  const p = policy;
  const rule = p.entries[selected];
  function update(fields: Partial<Policy>) {
    set({ ...p, ...fields });
    mark(true);
    display(undefined);
    tell("");
  }
  function modify(fields: Partial<Rule>) {
    update({
      entries: p.entries.map((r, i) =>
        i === selected ? { ...r, ...fields } : r,
      ),
    });
  }
  async function submit(preview: boolean) {
    const clean = (v: string[]) => v.map((t) => t.trim()).filter(Boolean);
    const payload = {
      ...p,
      products: Object.fromEntries(
        Object.entries(p.products).map(([k, v]) => [k, clean(v)]),
      ),
      entries: p.entries.map((r) => ({
        ...r,
        keywords: clean(r.keywords),
        previous: clean(r.previous),
      })),
    };
    if (
      !p.fallback.trim() ||
      (p.mode !== "faq" && !p.instructions.trim()) ||
      p.entries.some((r) => !r.label.trim() || !r.answer.trim())
    ) {
      tell("Заполните вопросы, ответы и инструкции для выбранного режима.");
      return;
    }
    wait(true);
    tell("");
    display(undefined);
    try {
      if (preview) {
        const question = {
          message,
          history: previous.trim()
            ? [{ role: "assistant", content: previous }]
            : [],
        };
        display(
          await api<Result>(url + "/preview", {
            method: "POST",
            body: JSON.stringify({ policy: payload, question }),
          }),
        );
      } else {
        set(
          await api<Policy>(url + "/policy", {
            method: "PUT",
            body: JSON.stringify(payload),
          }),
        );
        mark(false);
        tell("Правила сохранены");
      }
    } catch (e) {
      tell(
        (e as { status?: number }).status === 409
          ? "Версия изменилась. Обновите страницу перед повторным сохранением."
          : "Не удалось обработать правила. Проверьте поля и доступ.",
      );
    } finally {
      wait(false);
    }
  }
  return (
    <fieldset disabled={busy} className={css.editor}>
      <div className={css.toolbar}>
        <h2>База знаний и ответы</h2>
        <span role="status">
          {notice ||
            (dirty ? "Есть несохранённые изменения" : "Версия " + p.version)}
        </span>
        <button
          className="btn btn-primary"
          onClick={() => submit(false)}
          disabled={!dirty}
        >
          Сохранить правила
        </button>
      </div>
      <div className={css.settings}>
        <section className={css.form}>
          {Object.keys(p.products).length > 0 && (
            <details>
              <summary>Подбор оборудования</summary>
              <p>
                Укажите идентификаторы товаров из каталога сайта через запятую.
                Учитываются цены на момент подбора.
              </p>
              {Object.entries(p.products).map(([key, ids]) => {
                const [business, size] = key.split("-");
                const names: Record<string, string> = {
                  restaurant: "Общепит",
                  retail: "Розница",
                  services: "Услуги",
                  small: "малый бизнес",
                  medium: "средний бизнес",
                  large: "крупный бизнес",
                  accounting: "товароучёт",
                };
                return (
                  <Words
                    key={key}
                    label={
                      key === "self-service"
                        ? "Крупная розница с маркировкой"
                        : names[business] + " · " + names[size]
                    }
                    values={ids}
                    change={(values) =>
                      update({ products: { ...p.products, [key]: values } })
                    }
                  />
                );
              })}
            </details>
          )}
          <div>
            <label>
              Как отвечать
              <select
                value={p.mode}
                onChange={(e) => update({ mode: e.target.value })}
              >
                <option value="faq">Только правила, без ИИ</option>
                {site !== "worldcashbox" && (
                  <>
                    <option value="hybrid">Сначала правила, затем ИИ</option>
                    <option value="ai">Сначала ИИ, правила при сбое</option>
                  </>
                )}
              </select>
            </label>
            {p.mode !== "faq" && (
              <>
                <label>
                  Инструкции для модели
                  <textarea
                    maxLength={8000}
                    rows={7}
                    value={p.instructions}
                    onChange={(e) => update({ instructions: e.target.value })}
                  />
                </label>
                <label>
                  Знания о компании и услугах
                  <textarea
                    maxLength={80000}
                    rows={10}
                    value={p.knowledge}
                    onChange={(e) => update({ knowledge: e.target.value })}
                  />
                </label>
              </>
            )}
            <label>
              Ответ, если ничего не подошло
              <textarea
                rows={3}
                maxLength={5000}
                value={p.fallback}
                onChange={(e) => update({ fallback: e.target.value })}
              />
            </label>
          </div>
          <div>
            <div className={css.toolbar}>
              <h2>Правила · {p.entries.length}</h2>
              <button
                className="btn"
                disabled={p.entries.length >= 200}
                onClick={() => {
                  pick(p.entries.length);
                  update({
                    entries: [
                      ...p.entries,
                      {
                        id: crypto.randomUUID(),
                        label: "",
                        answer: "",
                        keywords: [],
                        previous: [],
                        secondary: false,
                      },
                    ],
                  });
                }}
              >
                Добавить
              </button>
            </div>
            {rule && (
              <>
                <label>
                  Выбрать правило
                  <select
                    value={selected}
                    onChange={(e) => pick(Number(e.target.value))}
                  >
                    {p.entries.map((r, i) => (
                      <option key={r.id} value={i}>
                        {i + 1}. {r.label || "Новое правило"}
                      </option>
                    ))}
                  </select>
                </label>
                <label>
                  Вопрос или название
                  <input
                    maxLength={500}
                    value={rule.label}
                    onChange={(e) => modify({ label: e.target.value })}
                  />
                </label>
                <Words
                  label="Ключевые слова через запятую"
                  values={rule.keywords}
                  change={(keywords) => modify({ keywords })}
                />
                <Words
                  label="Предыдущий ответ бота содержит одно из слов"
                  values={rule.previous}
                  change={(previous) => modify({ previous })}
                />
                <label>
                  <input
                    type="checkbox"
                    checked={rule.secondary}
                    onChange={(e) => modify({ secondary: e.target.checked })}
                  />{" "}
                  Только если основные правила не подошли
                </label>
                {rule.budget && (
                  <p>
                    Бюджет{" "}
                    {
                      {
                        low: "до 50 000 ₽",
                        medium: "от 50 000 до 199 999 ₽",
                        high: "от 200 000 ₽",
                      }[rule.budget]
                    }
                    . Для суммы используйте {"{budget}"}.
                  </p>
                )}
                {rule.catalog && (
                  <p>Перед ответом сайт подставит цены из каталога.</p>
                )}
                <label>
                  Ответ
                  <textarea
                    rows={6}
                    maxLength={5000}
                    value={rule.answer}
                    onChange={(e) => modify({ answer: e.target.value })}
                  />
                </label>
                <button
                  className="btn"
                  onClick={() => {
                    update({
                      entries: p.entries.filter((_, i) => i !== selected),
                    });
                    pick(Math.max(0, selected - 1));
                  }}
                >
                  Убрать правило
                </button>
              </>
            )}
          </div>
        </section>
        <aside className={css.preview}>
          <h2>Проверить до сохранения</h2>
          <label>
            Предыдущая реплика бота
            <textarea
              rows={3}
              maxLength={500}
              value={previous}
              onChange={(e) => {
                context(e.target.value);
                display(undefined);
              }}
            />
          </label>
          <label>
            Вопрос клиента
            <textarea
              rows={3}
              maxLength={500}
              value={message}
              onChange={(e) => {
                ask(e.target.value);
                display(undefined);
              }}
            />
          </label>
          <button
            className="btn"
            disabled={!message.trim()}
            onClick={() => submit(true)}
          >
            Проверить
          </button>
          <p>Без вызова модели, цен из каталога и записи в историю.</p>
          {result && (
            <>
              <b>
                {result.kind === "model"
                  ? "Резервный ответ"
                  : "Ответ по правилам"}
              </b>
              <p className={css.answer}>{result.reply.answer}</p>
              {result.user && (
                <details>
                  <summary>Контекст для модели</summary>
                  <p>{result.user}</p>
                </details>
              )}
            </>
          )}
        </aside>
      </div>
    </fieldset>
  );
}
