import streamlit as st
from db import db_query
from datetime import datetime, timedelta
import time
from calendar import monthrange


def _next_weekday(d):
    d = d + timedelta(days=1)
    while d.weekday() >= 5:
        d = d + timedelta(days=1)
    return d


def _add_months(d, months):
    year = d.year + (d.month - 1 + months) // 12
    month = (d.month - 1 + months) % 12 + 1
    day = min(d.day, monthrange(year, month)[1])
    return d.replace(year=year, month=month, day=day)


def _occurrence(start, freq, interval, i):
    if i == 0:
        return start
    if freq == "DAILY":
        return start + timedelta(days=i)
    if freq == "WEEKDAYS":
        d = start
        for _ in range(i):
            d = _next_weekday(d)
        return d
    if freq == "WEEKLY":
        return start + timedelta(weeks=interval * i)
    if freq == "MONTHLY":
        return _add_months(start, i)
    if freq == "YEARLY":
        return _add_months(start, 12 * interval * i)
    return start


def _is_series(ev_id):
    return bool(db_query("SELECT 1 FROM RULES WHERE EVENT_ID = ?", (ev_id,), fetch=True))


def _series_ids(ev_id):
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


# окно создания события
@st.dialog("Создать новое событие", width="large")
def create_event_modal(selected_ids):
    if not selected_ids:
        st.error("Сначала выберите календарь слева.")
        return

    cal_options = {}
    for cid in selected_ids:
        res = db_query("SELECT NAME, DEFAULT_DURATION FROM CALENDARS WHERE ID = ?", (cid,), fetch=True)
        if res:
            cal_options[res[0][0]] = (cid, res[0][1])

    target_name = st.selectbox("В какой календарь добавить?", options=list(cal_options.keys()))
    target_id, cal_default_duration = cal_options[target_name]

    default_name = ""
    if cal_default_duration:
        default_duration = cal_default_duration
    else:
        default_duration = 30
    default_all_day = False
    if st.session_state.get('selected_template_name'):
        default_name = st.session_state.selected_template_name
        default_duration = st.session_state.get('selected_template_duration', 60)
        default_all_day = st.session_state.get('selected_template_all_day', False)

    default_remind = 15
    if st.session_state.get('selected_template_remind_minutes') is not None:
        default_remind = st.session_state.selected_template_remind_minutes

    ev_name = st.text_input("Название события", value=default_name, key=f"ev_name_{default_name}_{default_duration}")
    ev_desc = st.text_area("Описание")
    ev_location = st.text_input("Адрес")

    is_all_day = st.toggle("Весь день", value=default_all_day)

    col1, col2 = st.columns(2)
    now = datetime.now()
    with col1:
        start_date = st.date_input("Дата начала", now)
    with col2:
        end_date = st.date_input("Дата окончания", now)

    if not is_all_day:
        c1, c2 = st.columns(2)
        with c1:
            start_time = st.time_input("Время начала", now.time())
        with c2:
            end_time = st.time_input("Время окончания", (now + timedelta(minutes=default_duration)).time())
    else:
        start_time = datetime.min.time()
        end_time = datetime.min.time()

    repeat_options = ["Не повторять", "Каждый день", "Каждый будний день", "Каждую неделю",
                      "Каждые 2 недели", "Каждый месяц", "Каждый год"]
    default_repeat = st.session_state.get('selected_template_repeat', "Не повторять")
    if default_repeat not in repeat_options:
        default_repeat = "Не повторять"
    repeat = st.selectbox("Повторение", repeat_options, index=repeat_options.index(default_repeat))

    default_repeat_count = st.session_state.get('selected_template_repeat_count', 5)
    if default_repeat_count is None or default_repeat_count < 2:
        default_repeat_count = 5

    repeat_count = 1
    if repeat != "Не повторять":
        repeat_count = st.number_input("Сколько раз повторить", min_value=2, value=int(default_repeat_count),
                                       step=1, key="repeat_count")

    is_busy = st.toggle("Занят", value=True)
    remind_minutes = st.number_input("Напомнить за (мин)", min_value=0, value=default_remind)

    # права для участников
    st.write("Права для участников:")
    c_ed, c_inv = st.columns(2)
    with c_ed:
        edit_rights = st.toggle("Могут редактировать", value=False)
    with c_inv:
        invite_rights = st.toggle("Могут приглашать", value=False)

    if st.button("Сохранить", type="primary"):
        if ev_name:
            start_dt = datetime.combine(start_date, start_time)
            end_dt = datetime.combine(end_date, end_time)
            duration = end_dt - start_dt

            final_freq, final_interval = None, 1
            if repeat == "Каждый день":
                final_freq = "DAILY"
            elif repeat == "Каждый будний день":
                final_freq = "WEEKDAYS"
            elif repeat == "Каждую неделю":
                final_freq = "WEEKLY"
            elif repeat == "Каждые 2 недели":
                final_freq, final_interval = "WEEKLY", 2
            elif repeat == "Каждый месяц":
                final_freq = "MONTHLY"
            elif repeat == "Каждый год":
                final_freq = "YEARLY"

            n = int(repeat_count) if final_freq else 1
            for i in range(n):
                occ_s = _occurrence(start_dt, final_freq, final_interval, i) if final_freq else start_dt
                occ_e = occ_s + duration

                res = db_query("""INSERT INTO EVENTS (CALENDAR_ID, CREATOR_ID, NAME, INFO, START_TIME, END_TIME,
                        ALL_DAY, BUSY, EDIT_RIGHTS, INVITE_RIGHTS, LOCATION) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?) RETURNING ID
                        """, (target_id, st.session_state.user_id, ev_name, ev_desc, occ_s, occ_e,
                                     is_all_day, is_busy, edit_rights, invite_rights, ev_location), fetch=True)

                if res:
                    event_id = res[0][0]
                    if final_freq:
                        db_query("INSERT INTO RULES (EVENT_ID, FREQUENCY, INTERVAL) VALUES (?, ?, ?)",
                                 (event_id, final_freq, final_interval))
                    if remind_minutes > 0:
                        db_query("INSERT INTO NOTES (EVENT_ID, USER_ID, MINUTES, CHANNEL) VALUES (?, ?, ?, ?)",
                                 (event_id, st.session_state.user_id, remind_minutes, "Push"))

            st.success("Событие создано!")
            st.session_state.selected_template_name = None
            st.session_state.selected_template_duration = None
            st.session_state.selected_template_all_day = False
            st.session_state.selected_template_remind_minutes = None
            st.session_state.selected_template_repeat = "Не повторять"
            st.session_state.selected_template_repeat_count = 1
            st.session_state.show_create_modal = False
            time.sleep(1) # чтобы я успел увидеть
            st.rerun()


#  окно редактирования события
@st.dialog("Редактировать событие", width="large")
def edit_event_modal(ev_id, name, info, start, end, location):
    new_name = st.text_input("Название", value=name)
    new_info = st.text_area("Описание", value=info if info else "")
    new_location = st.text_input("Адрес", value=location if location else "")
    new_start_date = st.date_input("Дата начала", value=start.date())
    new_start_time = st.time_input("Время начала", value=start.time())
    new_end_date = st.date_input("Дата окончания", value=end.date())
    new_end_time = st.time_input("Время окончания", value=end.time())

    series = _is_series(ev_id)
    scope = "single"
    if series:
        choice = st.radio("Что изменить?", ["Только это событие", "Всю серию"], index=0)
        scope = "series" if choice == "Всю серию" else "single"

    if st.button("Сохранить изменения", type="primary"):
        new_start_dt = datetime.combine(new_start_date, new_start_time)
        new_end_dt = datetime.combine(new_end_date, new_end_time)

        if series and scope == "series":
            delta = new_start_dt - start
            new_duration = new_end_dt - new_start_dt
            for sid in _series_ids(ev_id):
                row = db_query("SELECT START_TIME, END_TIME FROM EVENTS WHERE ID = ?", (sid,), fetch=True)
                if not row:
                    continue
                old_s, old_e = row[0]
                if not isinstance(old_s, datetime):
                    old_s = datetime.fromisoformat(str(old_s))
                shifted_s = old_s + delta
                shifted_e = shifted_s + new_duration
                db_query("UPDATE EVENTS SET NAME=?, INFO=?, START_TIME=?, END_TIME=?, LOCATION=? WHERE ID=?",
                         (new_name, new_info, shifted_s, shifted_e, new_location, sid))
        else:
            db_query("UPDATE EVENTS SET NAME=?, INFO=?, START_TIME=?, END_TIME=?, LOCATION=? WHERE ID=?",
                     (new_name, new_info, new_start_dt, new_end_dt, new_location, ev_id))
            if series:
                db_query("DELETE FROM RULES WHERE EVENT_ID = ?", (ev_id,))

        st.success("Обновлено!")
        time.sleep(1)
        st.rerun()
