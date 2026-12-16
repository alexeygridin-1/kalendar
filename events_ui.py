import streamlit as st
from db import db_query
from datetime import datetime, timedelta
from calendar_net import show_calendar_grid
from event_window import create_event_modal, edit_event_modal
from participants import show_event_participants, invite_users_modal
from streamlit_autorefresh import st_autorefresh


def is_series_event(ev_id):
    return bool(db_query("SELECT 1 FROM RULES WHERE EVENT_ID = ?", (ev_id,), fetch=True))


def get_series_ids(ev_id):
    rule = db_query("SELECT FREQUENCY, INTERVAL FROM RULES WHERE EVENT_ID = ?", (ev_id,), fetch=True)
    if not rule:
        return [ev_id]
    freq, interval = rule[0]
    ev = db_query("SELECT NAME, CREATOR_ID, CALENDAR_ID FROM EVENTS WHERE ID = ?", (ev_id,), fetch=True)
    if not ev:
        return [ev_id]
    name, creator, cal = ev[0]
    rows = db_query("""SELECT E.ID FROM EVENTS E JOIN RULES R ON E.ID = R.EVENT_ID
                       WHERE E.NAME = ? AND E.CREATOR_ID = ? AND E.CALENDAR_ID = ?
                         AND R.FREQUENCY = ? AND R.INTERVAL = ?""",
                    (name, creator, cal, freq, interval), fetch=True)
    return [r[0] for r in rows] if rows else [ev_id]


def delete_event(ev_id, whole_series=False):
    ids = get_series_ids(ev_id) if whole_series else [ev_id]
    for i in ids:
        db_query("DELETE FROM NOTES WHERE EVENT_ID = ?", (i,))
        db_query("DELETE FROM MEMBERS WHERE EVENT_ID = ?", (i,))
        db_query("DELETE FROM RULES WHERE EVENT_ID = ?", (i,))
        db_query("DELETE FROM EVENTS WHERE ID = ?", (i,))


# окно деталей события
@st.dialog("Детали события", width="large")
def event_details_modal(ev_id):
    # достаю инфу о событии и о календаре к которому он принадлежит
    query = """SELECT E.NAME, E.INFO, E.START_TIME, E.END_TIME, E.LOCATION, C.NAME, C.COLOR,
               E.CREATOR_ID, E.EDIT_RIGHTS, E.INVITE_RIGHTS, R.FREQUENCY, R.INTERVAL
               FROM EVENTS E JOIN CALENDARS C ON E.CALENDAR_ID = C.ID
               LEFT JOIN RULES R ON E.ID = R.EVENT_ID WHERE E.ID = ?"""
    res = db_query(query, (ev_id,), fetch=True)

    if res:
        name, info, start, end, location, cal_name, cal_color, creator_id, edit_rights, invite_rights, freq, interval = res[0]

        # название события
        st.markdown(f"{name}")

        # календарь с цветной точкой
        st.markdown(f"""<div style="display: flex; align-items: center; margin-bottom: 15px;">
                <div style="background-color: {cal_color}; width: 12px; height: 12px; border-radius: 50%; margin-right: 8px;"></div>
                <span style="color: gray; font-size: 14px;">{cal_name}</span>
            </div>""", unsafe_allow_html=True)

        if freq:
            names = {"DAILY": "каждый день", "WEEKDAYS": "по будням", "WEEKLY": "каждую неделю",
                     "MONTHLY": "каждый месяц", "YEARLY": "каждый год"}
            st.caption(f"Повтор: {names.get(str(freq).strip().upper(), '')}")

        # время, адрес, описание
        st.write(f"Время: {start.strftime('%d.%m.%Y %H:%M')} - {end.strftime('%H:%M')}")
        if location:
            st.write(f"Адрес: {location}")
        if info:
            st.write(f"Описание: {info}")

        st.divider()
        # список участников
        show_event_participants(ev_id, creator_id)
        st.divider()

        # кнопки действий
        col1, col2, col3 = st.columns(3)

        with col1:
            if creator_id == st.session_state.user_id or edit_rights:
                if st.button("Редактировать", use_container_width=True):
                    # сохраняю данные и закрываю это окно, чтобы открыть окно редактирования
                    st.session_state.action = ("edit", ev_id, name, info, start, end, location)
                    st.rerun()

        with col2:
            if creator_id == st.session_state.user_id or invite_rights:
                if st.button("Пригласить", use_container_width=True):
                    # сохраняю айди события и закрываю это окно, чтобы открыть окно приглашения
                    st.session_state.action = ("invite", ev_id)
                    st.rerun()

        with col3:
            if creator_id == st.session_state.user_id:
                if is_series_event(ev_id):
                    if st.button("Удалить это", use_container_width=True, type="primary"):
                        delete_event(ev_id, whole_series=False)
                        st.rerun()
                    if st.button("Удалить серию", use_container_width=True):
                        delete_event(ev_id, whole_series=True)
                        st.rerun()
                else:
                    if st.button("Удалить", use_container_width=True, type="primary"):
                        delete_event(ev_id, whole_series=False)
                        st.rerun()
    else:
        st.error("Событие не найдено.")


# проверка напоминаний
def check_reminders(events):
    now = datetime.now()
    # в памяти храню напоминания которые уже выскочили
    if 'shown_reminders' not in st.session_state:
        st.session_state.shown_reminders = []

    for ev in events:
        ev_id = ev[0]
        name = ev[1]
        start = ev[2]
        remind_min = ev[11]  # минут до начала

        if remind_min and remind_min > 0:
            # вычисляю время когда нужно напомнить
            reminder_time = start - timedelta(minutes=remind_min)

            # если сейчас
            if reminder_time <= now < start:
                # создаю уникальный ключ для каждого повторения
                reminder_key = f"{ev_id}_{start.strftime('%Y%m%d%H%M')}"
                if reminder_key not in st.session_state.shown_reminders:
                    st.toast(f"Напоминание: {name} начнется в {start.strftime('%H:%M')}!")
                    st.session_state.shown_reminders.append(reminder_key)


def show_events_ui():
    # обновляю страницу каждую минуту чтобы проверять напоминания
    st_autorefresh(interval=60000, key="reminder_autorefresh")

    # проверяю, было ли нажатие кнопки в окне деталей
    if 'action' in st.session_state and st.session_state.action:
        act = st.session_state.action
        st.session_state.action = None
        if act[0] == "edit":
            edit_event_modal(act[1], act[2], act[3], act[4], act[5], act[6])
        elif act[0] == "invite":
            invite_users_modal(act[1])

    if st.session_state.get('show_create_modal', False):
        st.session_state.show_create_modal = False
        create_event_modal(st.session_state.selected_calendar_ids)

    if not st.session_state.selected_calendar_ids:
        st.info("<- Поставьте галочку на календаре в меню слева.")
        return

    if len(st.session_state.selected_calendar_ids) == 1:
        cal_info = db_query("SELECT NAME FROM CALENDARS WHERE ID = ?", (st.session_state.selected_calendar_ids[0],),
                            fetch=True)
        title_name = cal_info[0][0] if cal_info else "Календарь"
    else:
        title_name = "Выбранные календари"

    st.title(f"События: {title_name}")

    view_mode = st.selectbox("Режим отображения", ["1 день", "3 дня", "5 дней", "7 дней", "Месяц", "Расписание"])
    today = datetime.now()
    start_filter = today.replace(hour=0, minute=0, second=0, microsecond=0)

    if view_mode == "1 день":
        end_filter = start_filter + timedelta(days=1)
    elif view_mode == "3 дня":
        end_filter = start_filter + timedelta(days=3)
    elif view_mode == "5 дней":
        end_filter = start_filter + timedelta(days=5)
    elif view_mode == "7 дней":
        end_filter = start_filter + timedelta(days=7)
    elif view_mode == "Месяц":
        start_filter = today.replace(day=1, hour=0, minute=0, second=0, microsecond=0)
        end_filter = start_filter.replace(year=today.year + 1, month=1) if today.month == 12 else start_filter.replace(
            month=today.month + 1)
    else:
        start_filter = datetime(2000, 1, 1)
        end_filter = datetime(2100, 1, 1)

    search_query = st.text_input("Поиск по названию события", placeholder="Введите название...")
    view_type = st.radio("Вид", ["Список", "Сетка календаря"], horizontal=True)
    st.divider()

    if view_type == "Сетка календаря":
        # получаю результат клика от сетки
        result = show_calendar_grid(start_filter, end_filter)

        # если клик был по событию, открываю окно деталей
        if result and result.get("callback") == "eventClick":
            event_id = int(result["eventClick"]["event"]["id"].split("_")[0])
            event_details_modal(event_id)
        return

    placeholders = ""
    for _ in range(len(st.session_state.selected_calendar_ids)):
        placeholders = placeholders + "?,"
    placeholders = placeholders[:-1]

    query = f"""SELECT E.ID, E.NAME, E.START_TIME, E.END_TIME, E.INFO, E.BUSY, E.CREATOR_ID, E.EDIT_RIGHTS, E.INVITE_RIGHTS,
        R.FREQUENCY, R.INTERVAL, N.MINUTES, C.COLOR, M.STATUS as MY_STATUS, E.LOCATION FROM EVENTS E
        JOIN CALENDARS C ON E.CALENDAR_ID = C.ID LEFT JOIN RULES R ON E.ID = R.EVENT_ID
        LEFT JOIN NOTES N ON E.ID = N.EVENT_ID LEFT JOIN MEMBERS M ON E.ID = M.EVENT_ID AND M.USER_ID = ?
        WHERE E.CALENDAR_ID IN ({placeholders}) AND E.START_TIME < ? AND E.START_TIME >= ?"""
    params = [st.session_state.user_id] + list(st.session_state.selected_calendar_ids) + [end_filter, start_filter]

    if search_query:
        query += " AND E.NAME LIKE ?"
        params.append(f"%{search_query}%")
    query += " ORDER BY E.START_TIME"

    events = db_query(query, tuple(params), fetch=True)

    # вызываю проверку напоминаний для всех событий
    check_reminders(events)

    if not events:
        st.info(f"На этот период событий нет.")
    else:
        for ev in events:
            ev_id, name, start, end, info, busy, creator_id, edit_rights, invite_rights, freq, interval, remind_min, cal_color, my_status, location = ev

            with st.container(border=True):
                col_a, col_b = st.columns([4, 1])
                with col_a:
                    status_color = "#e74c3c" if busy else "#2ecc71"
                    status_text = "Занят" if busy else "Свободен"

                    freq_text = ""
                    if freq:
                        freq_str = str(freq).strip().upper()
                        if freq_str == "DAILY":
                            freq_text = " | Повтор: каждый день"
                        elif freq_str == "WEEKDAYS":
                            freq_text = " | Повтор: по будням"
                        elif freq_str == "WEEKLY":
                            freq_text = " | Повтор: каждую неделю"
                        elif freq_str == "MONTHLY":
                            freq_text = " | Повтор: каждый месяц"
                        elif freq_str == "YEARLY":
                            freq_text = " | Повтор: каждый год"

                    remind_text = f" | Напомнить за {remind_min} мин." if remind_min else ""
                    location_text = f" | Адрес: {location}" if location else ""

                    st.markdown(f"""<div style="border-left: 5px solid {cal_color}; padding-left: 15px; margin-bottom: 10px;">
                        <div style="font-size: 18px; font-weight: bold; margin-bottom: 5px;">
                            <span style="color: {status_color};">{status_text}</span> {name}
                        </div>
                        <div style="color: gray; font-size: 14px; margin: 0;">
                            Время: {start.strftime('%d.%m.%Y %H:%M')} - {end.strftime('%H:%M')}{freq_text}{remind_text}{location_text}
                        </div>
                    </div>""", unsafe_allow_html=True)

                    if info: st.write(info)

                    st.divider()
                    show_event_participants(ev_id, creator_id)

                with col_b:
                    unique_key = f"{ev_id}_{start.strftime('%Y%m%d%H%M')}"

                    if creator_id == st.session_state.user_id or edit_rights:
                        if st.button("Ред.", key=f"edit_{unique_key}"):
                            edit_event_modal(ev_id, name, info, start, end, location)

                    if creator_id == st.session_state.user_id or invite_rights:
                        if st.button("Пригласить", key=f"inv_{unique_key}"):
                            invite_users_modal(ev_id)

                    if creator_id == st.session_state.user_id:
                        with st.popover("Удалить"):
                            if is_series_event(ev_id):
                                st.write("Событие входит в серию. Что удалить?")
                                c1, c2 = st.columns(2)
                                with c1:
                                    if st.button("Только это", key=f"del1_{unique_key}"):
                                        delete_event(ev_id, whole_series=False)
                                        st.rerun()
                                with c2:
                                    if st.button("Всю серию", key=f"del2_{unique_key}", type="primary"):
                                        delete_event(ev_id, whole_series=True)
                                        st.rerun()
                            else:
                                st.write("Вы уверены?")
                                if st.button("Да, удалить", key=f"del_{unique_key}", type="primary"):
                                    delete_event(ev_id, whole_series=False)
                                    st.rerun()
