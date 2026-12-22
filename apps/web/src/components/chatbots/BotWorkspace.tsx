"use client";

import { useState, useEffect } from "react";
import { IconChat, IconSettings } from "./Icons";
import PolicyEditor from "./PolicyEditor";
import s from "./chat.module.css";

export type RequestBot = <T>(path: string, init?: RequestInit) => Promise<T>;
type Profile = {
  name: string;
  welcome: string;
  history_enabled: boolean;
  version: number;
};
type Props = {
  siteKey: string;
  site: { name: string };
  siteUrl?: string;
  showHistory?: boolean;
  conversation?: string;
  request: RequestBot;
  profilePath: string;
  historyPath: string;
  policyBase: string;
  office?: string;
};

function useResource<T>(request: RequestBot, path: string) {
  const [revision, setRevision] = useState(0);
  const [result, setResult] = useState<
    Result<T> & { path: string; revision: number }
  >();
  useEffect(() => {
    let active = true;
    request<T>(path, { cache: "no-store" })
      .then((data) => {
        if (active) setResult({ path, revision, data });
      })
      .catch((error) => {
        if (!active) return;
        const message =
          error?.status === 403
            ? "Нужны права администратора."
            : error?.status === 404
              ? "Раздел недоступен для этого сайта."
              : "Не удалось загрузить данные.";
        setResult({ path, revision, error: message });
      });
    return () => {
      active = false;
    };
  }, [request, path, revision]);
  const current =
    result?.path === path && revision === result.revision ? result : undefined;
  return {
    data: current?.data,
    error: current?.error,
    reload: () => setRevision((v) => v + 1),
  };
}

type Result<T> = { data?: T; error?: string };

function shortDate(value: string) {
  return new Date(value).toLocaleString("ru-RU", {
    day: "numeric",
    month: "short",
    hour: "2-digit",
    minute: "2-digit",
  });
}

function botInitial(siteKey: string, name: string) {
  return siteKey === "evobox"
    ? "Э"
    : Array.from(name.trim())[0]?.toUpperCase() || "?";
}

type Thread = {
  id: string;
  name: string | null;
  latest: string;
  requests?: { id: string; status: string }[];
  turns: { message: string; answer: string; time: string }[];
};
type Threads = { items: Thread[]; more: boolean };

const statuses: Record<string, string> = {
  new: "Новая",
  working: "В работе",
  done: "Обработана",
  spam: "Спам",
};

export default function BotWorkspace({
  site,
  siteKey,
  siteUrl,
  showHistory,
  conversation,
  request,
  profilePath,
  historyPath,
  policyBase,
  office = "",
}: Props) {
  const [tab, go] = useState(
    showHistory || conversation ? "history" : "settings",
  );
  const [opened, open] = useState(false);
  const [focused, focus] = useState(conversation);
  const { data, error, reload } = useResource<Profile>(request, profilePath);
  const [saved, setSaved] = useState<Profile>();
  const [draft, setDraft] = useState<Profile>();
  const [saving, setSaving] = useState(false);
  const [notice, setNotice] = useState("");
  const [failure, setFailure] = useState("");
  const profile = saved || data;
  const form = draft || profile;
  const dirty =
    form &&
    profile &&
    (form.name !== profile.name ||
      form.welcome !== profile.welcome ||
      form.history_enabled !== profile.history_enabled);
  function change(patch: Partial<Profile>) {
    if (!form) return;
    setDraft({ ...form, ...patch });
    setNotice("");
    setFailure("");
  }

  async function save() {
    if (!form || saving || !dirty) return;
    setSaving(true);
    setFailure("");
    try {
      const updated = await request<Profile>(profilePath, {
        method: "PUT",
        body: JSON.stringify(form),
      });
      setSaved(updated);
      setDraft(undefined);
      setNotice("Настройки сохранены");
    } catch (err) {
      setFailure(
        (err as { status?: number }).status === 409
          ? "Настройки изменились в другой вкладке. Скопируйте свой текст и обновите страницу."
          : "Не удалось сохранить настройки. Попробуйте ещё раз.",
      );
    } finally {
      setSaving(false);
    }
  }

  return (
    <div className={s.workspace}>
      <div className={s.toolbar}>
        <div className={s.tabs}>
          <button
            aria-pressed={tab === "settings"}
            onClick={() => go("settings")}
          >
            <IconSettings /> Настройки{dirty && " •"}
          </button>
          <button
            aria-pressed={tab === "history"}
            onClick={() => go("history")}
          >
            <IconChat /> Диалоги
          </button>
          <button
            aria-pressed={tab === "policy"}
            onClick={() => {
              open(true);
              go("policy");
            }}
          >
            <svg
              width="17"
              height="17"
              viewBox="0 0 24 24"
              fill="none"
              stroke="currentColor"
              strokeWidth="1.75"
              strokeLinejoin="round"
              aria-hidden="true"
            >
              <path d="M12 6Q7 3 2 5v14q5-2 10 1 5-3 10-1V5q-5-2-10 1v14" />
            </svg>
            База знаний и ответы
          </button>
        </div>
        {siteUrl && /^https?:\/\//.test(siteUrl) && (
          <a className={s.link} href={siteUrl} target="_blank" rel="noreferrer">
            Открыть сайт ↗
          </a>
        )}
      </div>
      {opened && (
        <div hidden={tab !== "policy"}>
          <PolicyEditor site={siteKey} url={policyBase} api={request} />
        </div>
      )}
      {tab === "policy" ? null : tab === "history" ? (
        <>
          {focused && (
            <button className="btn" onClick={() => focus(undefined)}>
              Все диалоги сайта
            </button>
          )}
          <History
            key={focused || "all"}
            request={request}
            path={historyPath}
            office={office}
            profile={profile}
            focused={focused}
          />
        </>
      ) : error ? (
        <div role="alert">
          {error}{" "}
          <button className="btn" onClick={reload}>
            Повторить
          </button>
        </div>
      ) : !form ? (
        <p role="status">Загрузка настроек…</p>
      ) : (
        <div className={s.settings}>
          <form
            className={s.form}
            onSubmit={(event) => {
              event.preventDefault();
              void save();
            }}
          >
            <h2>Профиль бота</h2>
            <label className="field">
              Имя бота
              <input
                maxLength={80}
                required
                disabled={saving}
                value={form.name}
                onChange={(event) => change({ name: event.target.value })}
              />
            </label>
            <label className="field">
              <span className={s.toolbar}>
                Приветствие <small>{form.welcome.length} / 1000</small>
              </span>
              <textarea
                rows={5}
                maxLength={1000}
                required
                disabled={saving}
                value={form.welcome}
                onChange={(event) => change({ welcome: event.target.value })}
              />
            </label>
            <label className={s.toggle}>
              <span>
                Сохранять диалоги
                <small>
                  При отключении прежние переписки останутся доступны.
                </small>
              </span>
              <input
                type="checkbox"
                role="switch"
                checked={form.history_enabled}
                disabled={saving}
                onChange={(event) =>
                  change({ history_enabled: event.target.checked })
                }
              />
            </label>
            <div className={s.actions}>
              <button
                className="btn btn-primary"
                disabled={
                  saving || !dirty || !form.name.trim() || !form.welcome.trim()
                }
              >
                {saving ? "Сохранение…" : "Сохранить"}
              </button>
              {dirty && (
                <button
                  className="btn btn-ghost"
                  type="button"
                  disabled={saving}
                  onClick={() => {
                    setDraft(undefined);
                    setFailure("");
                  }}
                >
                  Отменить
                </button>
              )}
              {notice && (
                <span className={s.success} role="status">
                  {notice}
                </span>
              )}
            </div>
            {failure && (
              <div role="alert" className={s.error}>
                {failure}
              </div>
            )}
          </form>
          <aside className={s.preview}>
            <h2>Предпросмотр</h2>
            <div className={s.widget}>
              <div className={s.widgetHead}>
                <b>{botInitial(siteKey, form.name)}</b>
                <div>
                  <strong>{form.name.trim() || "Имя бота"}</strong>
                  <small>Ассистент {site.name}</small>
                </div>
              </div>
              <div className={s.widgetBody}>
                <p>{form.welcome.trim() || "Здесь появится приветствие"}</p>
                {siteKey === "evobox" && (
                  <div className={s.examples} aria-hidden="true">
                    <span>Подобрать кассу</span>
                    <span>Задать вопрос</span>
                  </div>
                )}
              </div>
            </div>
            <small>
              {dirty
                ? "Изменения видны только здесь до сохранения."
                : "Так начинается разговор с посетителем."}
            </small>
          </aside>
        </div>
      )}
    </div>
  );
}

function History({
  profile,
  request,
  path,
  office,
  focused,
}: {
  profile?: Profile;
  request: RequestBot;
  path: string;
  office: string;
  focused?: string;
}) {
  const [offset, setOffset] = useState(0);
  const [selected, select] = useState<string>();
  const [query, search] = useState("");
  const { data, error, reload } = useResource<Threads>(
    request,
    path +
      "?offset=" +
      offset +
      (focused ? "&conversation=" + encodeURIComponent(focused) : ""),
  );
  const q = query.trim().toLowerCase();
  const threads = (data?.items || []).filter(
    (chat) =>
      !q ||
      [chat.name, chat.id].some((value) => value?.toLowerCase().includes(q)) ||
      chat.turns.some((turn) =>
        (turn.message + " " + turn.answer).toLowerCase().includes(q),
      ),
  );
  const current = threads.find((chat) => chat.id === selected) || threads[0];
  const move = (value: number) => {
    setOffset(value);
    select(undefined);
    search("");
  };

  return (
    <section className={s.history}>
      <div className={s.toolbar}>
        <h2>Диалоги</h2>
        <div className={s.actions}>
          {offset > 0 && (
            <button className="btn" onClick={() => move(offset - 20)}>
              Назад
            </button>
          )}
          {data?.more && (
            <button className="btn" onClick={() => move(offset + 20)}>
              Далее
            </button>
          )}
          <button className="btn" onClick={reload}>
            Обновить
          </button>
        </div>
      </div>
      {profile && !profile.history_enabled && (
        <small>Запись новых диалогов выключена в настройках.</small>
      )}
      {error ? (
        <div role="alert">{error}</div>
      ) : !data ? (
        <p role="status">Загрузка диалогов…</p>
      ) : !data.items.length ? (
        <div className={s.empty}>
          <IconChat size={36} />
          <strong>
            {offset ? "На этой странице нет диалогов" : "Диалогов пока нет"}
          </strong>
          {!offset && profile?.history_enabled && (
            <small>Здесь появятся вопросы посетителей и ответы бота.</small>
          )}
        </div>
      ) : (
        <div className={s.inbox}>
          <div className={s.rail}>
            <input
              type="search"
              className="input"
              placeholder="Поиск на странице"
              aria-label="Поиск по диалогам на странице"
              value={query}
              onChange={(event) => search(event.target.value)}
            />
            <div className={s.list}>
              {threads.map((thread) => (
                <button
                  key={thread.id}
                  aria-pressed={thread.id === current?.id}
                  onClick={() => select(thread.id)}
                >
                  <small>{shortDate(thread.latest)}</small>
                  <strong>{thread.name || "Посетитель"}</strong>
                  <span>{thread.turns.at(-1)?.message}</span>
                </button>
              ))}
            </div>
          </div>
          {!current ? (
            <div className={s.empty}>Совпадений нет</div>
          ) : (
            <div
              className={s.transcript}
              key={current.id}
              tabIndex={0}
              aria-label="Переписка"
            >
              <strong>{current.name || "Посетитель"}</strong>
              <details>
                <summary>Код диалога</summary>
                {current.id}
              </details>
              {current.requests?.map((r) => (
                <a
                  className={s.link}
                  key={r.id}
                  href={
                    office + "/requests?inquiry=" + encodeURIComponent(r.id)
                  }
                >
                  Заявка · {statuses[r.status]} ↗
                </a>
              ))}
              {current.turns.map((turn, i) => (
                <div key={i} className={s.turn}>
                  <small>{shortDate(turn.time)}</small>
                  <p>{turn.message}</p>
                  <div>
                    <strong>{profile?.name || "Бот"}</strong>
                    <p>{turn.answer}</p>
                  </div>
                </div>
              ))}
            </div>
          )}
        </div>
      )}
    </section>
  );
}
