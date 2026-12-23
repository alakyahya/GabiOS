"""The bulk redraw: half the list price, many days at once.

Plans are ordinary calls, a few days at a time, so each plan sees the ones before it. The drawings of a group then go
out as one message batch. Open batches are written down in data/day-art-batches.json: a restart picks them up again,
nothing that was paid for is lost, and stopping the redraw cancels what has not been drawn yet.
"""
import json
import os
from datetime import datetime, timezone

from . import claude_client
from .claude_client import ClaudeError

GROUP = 8          # days planned in one call and drawn in one batch
OPEN = 6           # batches that may wait for their answers at the same time
LOOK_SECONDS = 60  # between two looks at open batches


def _path(store):
    return store.base / 'day-art-batches.json'


_memory = {}  # the file as last read or written; this process is its only writer


def load(store):
    key = str(_path(store))
    if key not in _memory:
        try:
            _memory[key] = {'open': [], 'planned': {}, **json.loads(_path(store).read_text(encoding='utf-8'))}
        except (OSError, ValueError):
            _memory[key] = {'open': [], 'planned': {}}
    return _memory[key]


def save(store, state):
    path = _path(store)
    temporary = path.with_suffix('.tmp')
    temporary.write_text(json.dumps(state, ensure_ascii=False), encoding='utf-8')
    os.replace(temporary, path)
    store.changed('drawing')


def days_under_way(store):
    return {day for batch in load(store)['open'] for day in batch['plans']}


def collect(batch, answers):
    from . import day_art
    for day, plan in batch['plans'].items():
        answer = answers.get(day) or ClaudeError('Toplu işten yanıt gelmedi.')
        current = day_art.row(day)
        if current and current['models'] == day_art.MODEL and (current['updated'] or '') > batch['created']:
            continue  # drawn again by hand in the meantime
        try:
            if isinstance(answer, ClaudeError):
                raise answer
            text, cost = answer
            day_art.keep_drawing(day, plan, text, cost + batch['plan_cost'])
        except Exception as error:  # noqa: BLE001 - one bad drawing must not lose the others
            if not batch.get('cancelled'):
                day_art.tell(last_error=day_art.keep_failure(day, error))


def step():
    """One look at the bulk redraw. Returns the seconds until the next one, or None when nothing is under way."""
    from . import day_art
    store = day_art.STORE
    state = load(store)
    config = day_art.settings()
    wanted = bool(config.get('redraw'))
    if not (state['open'] or wanted) or not claude_client.batches_usable():
        return None
    for batch in list(state['open']):
        if not wanted and not batch.get('cancelled'):
            claude_client.batch_cancel(batch['id'])
            batch['cancelled'] = True
            save(store, state)
        answers = claude_client.batch_answers(batch['id'])
        if answers is not None:
            collect(batch, answers)
            state['open'].remove(batch)
            save(store, state)
    waiting = LOOK_SECONDS if state['open'] else None
    if not wanted:
        return waiting
    limit = config.get('redraw_limit')
    if len(state['open']) >= OPEN or limit == 0:
        if limit == 0 and not state['open']:
            day_art.save_settings({**day_art.settings(), 'redraw': False, 'redraw_limit': None})  # the trial is over
        return waiting
    if not state['planned']:
        taken = {day for batch in state['open'] for day in batch['plans']}
        days = [day for day in day_art.outdated_days() if day not in taken][:min(GROUP, limit or GROUP)]
        if not days:
            return waiting
        under_way = [(day, plan) for batch in reversed(state['open']) for day, plan in batch['plans'].items()]
        plans, cost = day_art.plan_days(days, under_way)
        for day in set(days) - set(plans):
            day_art.keep_failure(day, 'Plan okunamadı.')
        state['planned'] = {'plans': plans, 'cost': cost / len(plans)}
        save(store, state)  # paid for: kept even if sending the drawings fails below
        if not day_art.settings().get('redraw'):
            return waiting  # stopped while planning
    planned = state['planned']
    created = datetime.now(timezone.utc).isoformat()
    identifier = claude_client.batch_open({day: (day_art.draw_prompt(day, plan), day_art.DRAW_SYSTEM) for day, plan in planned['plans'].items()})
    state['open'].append({'id': identifier, 'created': created, 'plans': planned['plans'], 'plan_cost': planned['cost']})
    state['planned'] = {}
    save(store, state)
    if limit:
        day_art.save_settings({**day_art.settings(), 'redraw_limit': max(0, limit - len(planned['plans']))})
    return 2  # there may be room for the next group at once
