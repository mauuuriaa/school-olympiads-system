"""Загрузка списка обучающихся из Excel/CSV (ТЗ, п. 4.3.1).

Порядок: файл → сопоставление столбцов → проверка и сводка → применение.
Проверка ничего не меняет в базе. Одна ошибка в файле отменяет всю загрузку, применение идёт одной транзакцией.
"""
import csv
import io
import re
from dataclasses import dataclass, field

from django.core.exceptions import ValidationError
from django.db import transaction
from openpyxl import load_workbook

from core.classes import clean_name, parse_class
from .models import Student

MAX_FILE_SIZE = 10 * 1024 * 1024
MAX_ROWS = 3000          # в лицее около 600 обучающихся; больше — почти наверняка не тот файл

MODE_ADD = 'add'         # дополнить: добавить новых, обновить класс найденным, остальных не трогать
MODE_SYNC = 'sync'       # полный список лицея: отсутствующие в файле становятся выпускниками / выбывшими
MODES = [
    (MODE_ADD, 'Дополнить список'),
    (MODE_SYNC, 'Полный список лицея (начало учебного года)'),
]

SKIP = 'skip'
TARGETS = [
    ('fio', 'ФИО одним столбцом'),
    ('surname', 'Фамилия'),
    ('first_name', 'Имя'),
    ('patronymic', 'Отчество'),
    ('class', 'Класс с буквой (например, 9 А)'),
    ('grade', 'Класс — только число'),
    ('letter', 'Буква класса'),
]
TARGET_LABELS = dict(TARGETS)


class ImportFileError(Exception):
    """Файл нельзя прочитать вообще: текст ошибки показывается пользователю."""


# --------------------------------------------------------------------------- чтение файла

def check_file_name(name):
    lower = (name or '').lower()
    if lower.endswith('.xlsm'):
        raise ImportFileError('Файлы с макросами (XLSM) не принимаются. Сохраните список как обычную книгу Excel (.xlsx) или CSV.')
    if lower.endswith('.xls'):
        raise ImportFileError('Старый формат .xls не поддерживается. Откройте файл в Excel и сохраните как .xlsx или CSV.')
    if not lower.endswith(('.xlsx', '.csv')):
        raise ImportFileError('Принимаются только файлы Excel (.xlsx) и CSV.')
    return 'csv' if lower.endswith('.csv') else 'xlsx'


def _text(value):
    if value is None:
        return ''
    if isinstance(value, float) and value.is_integer():
        value = int(value)
    return str(value).strip()


def _sheet_rows(uploaded):
    """[(название листа или None, [(номер строки, [значения])])]"""
    kind = check_file_name(uploaded.name)
    if uploaded.size > MAX_FILE_SIZE:
        raise ImportFileError('Файл больше 10 МБ.')
    raw = uploaded.read()
    if kind == 'csv':
        for encoding in ('utf-8-sig', 'cp1251'):   # Excel в русской Windows сохраняет CSV в cp1251
            try:
                text = raw.decode(encoding)
                break
            except UnicodeDecodeError:
                continue
        else:
            raise ImportFileError('Не удалось определить кодировку CSV. Сохраните файл в UTF-8.')
        first_line = text.split('\n', 1)[0]
        delimiter = max(';,\t', key=first_line.count) if any(d in first_line for d in ';,\t') else ';'
        reader = csv.reader(io.StringIO(text), delimiter=delimiter)
        return [(None, [(n, [_text(c) for c in row]) for n, row in enumerate(reader, 1)])]
    try:
        workbook = load_workbook(io.BytesIO(raw), read_only=True, data_only=True)
        return [(ws.title, [(n, [_text(c) for c in row]) for n, row in enumerate(ws.iter_rows(values_only=True), 1)])
                for ws in workbook.worksheets]
    except Exception:
        raise ImportFileError('Не удалось прочитать файл: он повреждён или это не книга Excel (.xlsx).')


def read_table(uploaded):
    """Читает файл в виде {'headers', 'examples', 'rows': [{'loc', 'cells'}]} — всё это можно хранить в сессии.

    Первая непустая строка листа — заголовки. Если листов несколько (например, по параллелям), строки собираются
    со всех листов, но только когда у них одинаковая шапка: иначе непонятно, что считать столбцами.
    """
    sheets = [(name, [(n, cells) for n, cells in rows if any(cells)]) for name, rows in _sheet_rows(uploaded)]
    sheets = [(name, rows) for name, rows in sheets if rows]
    if not sheets:
        raise ImportFileError('Файл пустой.')
    headers = sheets[0][1][0][1]
    many = len(sheets) > 1
    records = []
    for name, rows in sheets:
        head = rows[0][1]
        if [h.casefold() for h in head] != [h.casefold() for h in headers] and many:
            raise ImportFileError(f'У листа «{name}» другие заголовки столбцов, чем у листа «{sheets[0][0]}». '
                                  'Приведите листы к одной шапке или оставьте в файле один лист.')
        for n, cells in rows[1:]:
            loc = f'лист «{name}», строка {n}' if many else f'строка {n}'
            records.append((loc, cells))
    if not records:
        raise ImportFileError('В файле есть только строка заголовков, а строк с данными нет.')
    if len(records) > MAX_ROWS:
        raise ImportFileError(f'В файле {len(records)} строк с данными, а загрузить можно не больше {MAX_ROWS}. Проверьте, что это список обучающихся.')

    width = max([len(headers)] + [max((i + 1 for i, c in enumerate(cells) if c), default=0) for _, cells in records])
    headers = headers + [''] * (width - len(headers))
    rows = [{'loc': loc, 'cells': (cells + [''] * width)[:width]} for loc, cells in records]
    keep = [i for i in range(width) if headers[i] or any(r['cells'][i] for r in rows)]   # пустые столбцы без названия отбрасываем
    return {
        'sheet': (sheets[0][0] or '') if not many else f'листов: {len(sheets)}',
        'headers': [headers[i] or f'Столбец {i + 1}' for i in keep],
        'examples': [next((r['cells'][i] for r in rows if r['cells'][i]), '') for i in keep],
        'rows': [{'loc': r['loc'], 'cells': [r['cells'][i] for i in keep]} for r in rows],
    }


# --------------------------------------------------------------------------- сопоставление столбцов

def _norm_header(value):
    value = re.sub(r'[^а-яa-z0-9№ ]+', ' ', (value or '').lower().replace('ё', 'е'))
    return ' '.join(value.split())


def suggest_target(header):
    """Предлагает поле по названию столбца; '' — не распознано, SKIP — столбец явно лишний (номер по порядку)."""
    h = _norm_header(header)
    if not h:
        return ''
    if h.startswith('№') or h in ('n', 'no', 'номер', 'п п', 'номер п п', 'id'):
        return SKIP
    if 'фио' in h or h.replace(' ', '') == 'фио' or ('фамилия' in h and 'имя' in h) or h in ('ученик', 'ученица', 'обучающийся', 'учащийся'):
        return 'fio'
    if 'отчество' in h:
        return 'patronymic'
    if h.startswith('фамилия'):
        return 'surname'
    if h.startswith('имя'):
        return 'first_name'
    if h.startswith('буква') or h.startswith('литер'):
        return 'letter'
    if 'параллел' in h or 'номер класса' in h:
        return 'grade'
    if 'класс' in h or h in ('кл', 'группа'):
        return 'class'
    return ''


def suggest_mapping(headers):
    used, mapping = set(), []
    for header in headers:
        target = suggest_target(header)
        if target and target != SKIP and target in used:
            target = ''            # одно поле — один столбец: второй такой столбец пользователь определит сам
        used.add(target)
        mapping.append(target)
    # «класс с буквой» уже есть — отдельные число и букву не предлагаем; так же с ФИО одним столбцом
    for conflict, parts in (('class', ('grade', 'letter')), ('fio', ('surname', 'first_name', 'patronymic'))):
        if conflict in mapping:
            mapping = ['' if t in parts else t for t in mapping]
    return mapping


def mapping_errors(headers, mapping):
    errors = []
    for header, target in zip(headers, mapping):
        if target != SKIP and target not in TARGET_LABELS:
            errors.append(f'Укажите, что содержится в столбце «{header}», или выберите «Не загружать».')
    chosen = [t for t in mapping if t in TARGET_LABELS]
    for target in dict.fromkeys(chosen):
        if chosen.count(target) > 1:
            errors.append(f'Поле «{TARGET_LABELS[target]}» выбрано для нескольких столбцов.')
    have = set(chosen)
    if 'fio' in have and have & {'surname', 'first_name', 'patronymic'}:
        errors.append('Выберите что-то одно: ФИО одним столбцом или отдельные столбцы фамилии, имени и отчества.')
    elif 'fio' not in have and not {'surname', 'first_name'} <= have:
        errors.append('Нужны фамилия и имя: либо «ФИО одним столбцом», либо отдельные столбцы «Фамилия» и «Имя».')
    if 'class' in have and have & {'grade', 'letter'}:
        errors.append('Выберите что-то одно: класс с буквой одним столбцом или отдельно число и буква.')
    elif 'class' not in have and not {'grade', 'letter'} <= have:
        errors.append('Нужен класс с буквой: либо один столбец «Класс с буквой», либо отдельно «Класс — только число» и «Буква класса».')
    return errors


# --------------------------------------------------------------------------- разбор строк

def _name_part(label, value, required, problems):
    if not value:
        if required:
            problems.append(f'не указано поле «{label}»')
        return ''
    try:
        return clean_name(value, required=required)
    except ValidationError as exc:
        problems.append(f'{label} «{value}»: {exc.messages[0][0].lower() + exc.messages[0][1:]}')
        return ''


def parse_rows(table, mapping):
    """Возвращает (записи, ошибки). Ошибка — {'loc': 'строка 14', 'text': 'причина'}."""
    columns = {target: i for i, target in enumerate(mapping) if target in TARGET_LABELS}
    records, errors, seen = [], [], {}
    for row in table['rows']:
        cells, loc, problems = row['cells'], row['loc'], []
        get = lambda target: cells[columns[target]].strip() if target in columns else ''

        if 'fio' in columns:
            parts = get('fio').split()
            if len(parts) < 2 or len(parts) > 3:
                problems.append(f'в ячейке ФИО «{get("fio")}» должно быть два или три слова (фамилия, имя, отчество)')
                parts = ['', '', '']
            surname, first_name, patronymic = (parts + [''])[:3]
        else:
            surname, first_name, patronymic = get('surname'), get('first_name'), get('patronymic')
        surname = _name_part('Фамилия', surname, True, problems)
        first_name = _name_part('Имя', first_name, True, problems)
        patronymic = _name_part('Отчество', patronymic, False, problems)

        raw_class = get('class') if 'class' in columns else f'{get("grade")} {get("letter")}'.strip()
        school_class = ''
        if not raw_class:
            problems.append('не указан класс')
        else:
            parsed = parse_class(raw_class)
            if parsed:
                school_class = f'{parsed[0]} {parsed[1]}'
            else:
                problems.append(f'класс «{raw_class}» не распознан: нужен класс от 5 до 11 и буква от А до Е, например «9 А»')

        if problems:
            errors += [{'loc': loc, 'text': text[0].upper() + text[1:]} for text in problems]
            continue
        key = (_key(surname), _key(first_name), _key(patronymic), school_class)
        if key in seen:
            errors.append({'loc': loc, 'text': f'Ученик повторяет запись из строки «{seen[key]}». '
                                               'Если это тёзки из одного класса, добавьте второго вручную: так система спросит подтверждение.'})
            continue
        seen[key] = loc
        records.append({'loc': loc, 'surname': surname, 'first_name': first_name, 'patronymic': patronymic, 'school_class': school_class})
    return records, errors


def _key(value):
    return value.casefold().replace('ё', 'е')


# --------------------------------------------------------------------------- сопоставление с базой и план

@dataclass
class Plan:
    mode: str
    errors: list = field(default_factory=list)
    new: list = field(default_factory=list)            # записи файла, которых нет в базе
    updates: list = field(default_factory=list)        # (обучающийся, старый класс, новый класс)
    unchanged: int = 0
    graduates: list = field(default_factory=list)      # обучающиеся, которые станут выпускниками
    left: list = field(default_factory=list)           # обучающиеся, которые станут выбывшими

    @property
    def changes(self):
        return len(self.new) + len(self.updates) + len(self.graduates) + len(self.left)


def build_plan(records, mode):
    """Сопоставляет записи файла с обучающимися, у которых статус «учится» (ТЗ, «Сопоставление с базой»)."""
    plan = Plan(mode=mode)
    studying = list(Student.objects.filter(status=Student.STUDIES))
    index = {}
    for student in studying:
        index.setdefault((_key(student.surname), _key(student.first_name), _key(student.patronymic)), []).append(student)

    matched = {}
    for rec in records:
        candidates = index.get((_key(rec['surname']), _key(rec['first_name']), _key(rec['patronymic'])), [])
        if not candidates:
            plan.new.append(rec)
            continue
        student = None
        if len(candidates) == 1:
            student = candidates[0]
        else:
            # несколько тёзок: берём того, чей класс в базе совпадает с классом в файле или на параллель ниже
            grade = parse_class(rec['school_class'])[0]
            fit = [c for c in candidates if c.school_class == rec['school_class']
                   or (parse_class(c.school_class) or (None,))[0] == grade - 1]
            if len(fit) == 1:
                student = fit[0]
        if student is None:
            classes = ', '.join(sorted(c.school_class for c in candidates))
            plan.errors.append({'loc': rec['loc'], 'text': f'В базе несколько обучающихся с таким ФИО (классы: {classes}), '
                                                           f'выбрать нужного по классу «{rec["school_class"]}» не удалось.'})
            continue
        if student.pk in matched:
            plan.errors.append({'loc': rec['loc'], 'text': f'Найден тот же обучающийся, что и в строке «{matched[student.pk]}» '
                                                           f'({student.full_name}, {student.school_class}).'})
            continue
        matched[student.pk] = rec['loc']
        if student.school_class != rec['school_class']:
            plan.updates.append((student, student.school_class, rec['school_class']))
        else:
            plan.unchanged += 1

    if mode == MODE_SYNC:
        for student in studying:
            if student.pk in matched:
                continue
            parsed = parse_class(student.school_class)
            (plan.graduates if parsed and parsed[0] == 11 else plan.left).append(student)
    return plan


def run_import(table, mapping, mode):
    """Разбор + сопоставление: (план, все ошибки). Базу не меняет."""
    records, errors = parse_rows(table, mapping)
    plan = build_plan(records, mode)
    plan.errors = errors + plan.errors
    return plan


@transaction.atomic
def apply_plan(plan):
    """Применяет план целиком. Вызывать только для плана без ошибок."""
    if plan.errors:
        raise ValueError('План с ошибками применять нельзя.')
    Student.objects.bulk_create([Student(surname=r['surname'], first_name=r['first_name'], patronymic=r['patronymic'],
                                         school_class=r['school_class'], status=Student.STUDIES) for r in plan.new])
    changed = []
    for student, _old, new in plan.updates:
        student.school_class = new
        changed.append(student)
    Student.objects.bulk_update(changed, ['school_class'])
    Student.objects.filter(pk__in=[s.pk for s in plan.graduates]).update(status=Student.GRADUATE)
    Student.objects.filter(pk__in=[s.pk for s in plan.left]).update(status=Student.LEFT)
