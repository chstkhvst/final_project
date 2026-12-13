"""Streamlit UI для агента мастера смены ПромТеха."""
import json
import sys
from pathlib import Path

import streamlit as st

# Даём доступ к модулям из текущей папки (rag_adapter, mcp_adapter, agent)
sys.path.insert(0, str(Path(__file__).parent))

from agent import run_agent, save_outbox, _new_state  # noqa: E402

st.set_page_config(
    page_title="Ассистент мастера смены ПромТеха",
    layout="wide",
)

# --- Инициализация состояния Streamlit ---
if "messages" not in st.session_state:
    st.session_state.messages = []          # [{"role": "user"/"assistant", "content": str}]

if "agent_state" not in st.session_state:
    st.session_state.agent_state = None     # состояние текущего прогона агента

if "agent_log" not in st.session_state:
    st.session_state.agent_log = []         # накопительный лог шагов

if "pending_confirm" not in st.session_state:
    st.session_state.pending_confirm = None  # (name, args) или None

if "last_task" not in st.session_state:
    st.session_state.last_task = None

if "final_answer" not in st.session_state:
    st.session_state.final_answer = None

if "outbox_path" not in st.session_state:
    st.session_state.outbox_path = None

# Флаг «агент только что получил подтверждение и должен продолжить»
if "resume_after_confirm" not in st.session_state:
    st.session_state.resume_after_confirm = False


def log(msg: str) -> None:
    """Колбэк логирования для агента — пишет в session_state."""
    st.session_state.agent_log.append(msg)


def render_history() -> None:
    for m in st.session_state.messages:
        with st.chat_message(m["role"]):
            st.markdown(m["content"])


def render_log() -> None:
    if not st.session_state.agent_log:
        return
    with st.expander("🧠 Ход работы агента", expanded=False):
        for line in st.session_state.agent_log:
            st.text(line)


def _rerun() -> None:
    """Совместимость со старыми версиями Streamlit."""
    if hasattr(st, "rerun"):
        st.rerun()
    else:  # pragma: no cover
        st.experimental_rerun()


def drive_agent(task: str) -> None:
    """Прокручивает агента, пока он не закончит или не попросит подтверждения."""
    if st.session_state.agent_state is None:
        st.session_state.agent_state = _new_state()
        st.session_state.agent_log = []
        st.session_state.final_answer = None
        st.session_state.outbox_path = None

    with st.spinner("Агент работает..."):
        answer, stats, pending, intermediate_texts = run_agent(
            task,
            state=st.session_state.agent_state,
            log=log,
        )

    # 1) Показываем пользователю ВСЕ тексты-мысли, которые агент выдал
    #    в этом прогоне (включая фразу «не могу управлять» на шаге 2).
    for text in intermediate_texts:
        if text and text.strip():
            st.session_state.messages.append(
                {"role": "assistant", "content": text}
            )

    if pending is not None:
        st.session_state.pending_confirm = pending
        _rerun()
        return

    # Работа завершена
    if answer is None:
        answer = st.session_state.agent_state.get("answer") or ""

    # Финальный ответ уже мог попасть в intermediate_texts (это msg.content
    # последнего шага). Чтобы не дублировать — проверяем.
    if not (intermediate_texts and intermediate_texts[-1] == answer):
        st.session_state.messages.append(
            {"role": "assistant", "content": answer}
        )
    st.session_state.final_answer = answer

    # Сохраняем пакет в outbox (по правилу 7 — сменный лист пишется автоматически)
    try:
        run_dir = save_outbox(task, answer, stats)
        st.session_state.outbox_path = str(run_dir)
        st.session_state.agent_log.append(f"\n[outbox] Пакет сохранён: {run_dir}")
    except Exception as exc:  # noqa: BLE001
        st.session_state.agent_log.append(f"[outbox] Ошибка сохранения: {exc}")
        st.session_state.messages.append({
            "role": "assistant",
            "content": f"⚠️ Не удалось сохранить пакет в outbox: {exc}",
        })

    st.session_state.agent_state = None
    st.session_state.pending_confirm = None
    st.session_state.resume_after_confirm = False
    _rerun()


# --- UI ---
st.title("🏭 Ассистент мастера смены ПромТеха")
st.caption("Помогаю по оборудованию: статусы, документация, заявки на ремонт.")

render_history()
render_log()

# Приоритет 1: продолжить после подтверждения.
# Это КЛЮЧЕВОЕ: после клика по кнопке мы не ждём нового ввода,
# а сразу возвращаемся в run_agent с уже проставленным state["confirm"].
if st.session_state.resume_after_confirm and st.session_state.agent_state is not None:
    st.session_state.resume_after_confirm = False
    drive_agent(st.session_state.last_task)

# Приоритет 2: ждём подтверждения — показываем кнопки.
# Текст-мысль агента уже выведен в чат циклом по intermediate_texts.
elif st.session_state.pending_confirm is not None:
    pending = st.session_state.pending_confirm
    name, args = pending
    with st.container(border=True):
        st.warning(f"Агент запрашивает действие **{name}**")
        st.json(args)
        col1, col2 = st.columns(2)
        yes = col1.button("✅ Подтвердить", key="confirm_yes", use_container_width=True)
        no = col2.button("❌ Отклонить", key="confirm_no", use_container_width=True)

        if yes or no:
            st.session_state.agent_state["confirm"] = bool(yes)
            st.session_state.pending_confirm = None
            st.session_state.resume_after_confirm = True
            st.session_state.messages.append({
                "role": "user",
                "content": (
                    "Подтверждаю создание заявки." if yes
                    else "Отклоняю создание заявки."
                ),
            })
            _rerun()

# Приоритет 3: обычный ввод новой задачи
else:
    prompt = st.chat_input("Опишите задачу по оборудованию...")
    if prompt:
        st.session_state.messages.append({"role": "user", "content": prompt})
        with st.chat_message("user"):
            st.markdown(prompt)
        st.session_state.last_task = prompt
        st.session_state.agent_state = None
        st.session_state.agent_log = []
        st.session_state.final_answer = None
        st.session_state.outbox_path = None
        st.session_state.resume_after_confirm = False
        drive_agent(prompt)

# --- Боковая панель ---
with st.sidebar:
    st.header("Управление")

    if st.button("🔄 Новая сессия", use_container_width=True):
        st.session_state.messages = []
        st.session_state.agent_state = None
        st.session_state.agent_log = []
        st.session_state.pending_confirm = None
        st.session_state.last_task = None
        st.session_state.final_answer = None
        st.session_state.outbox_path = None
        st.session_state.resume_after_confirm = False
        _rerun()

    if st.session_state.messages:
        st.download_button(
            "💾 Скачать историю (JSON)",
            data=json.dumps(st.session_state.messages, ensure_ascii=False, indent=2),
            file_name="chat_history.json",
            mime="application/json",
            use_container_width=True,
        )

    if st.session_state.outbox_path:
        st.caption(f"Последний пакет:\n`{st.session_state.outbox_path}`")