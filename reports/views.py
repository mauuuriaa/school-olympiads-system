from django.contrib import messages
from django.contrib.auth.decorators import login_required
from django.db.models import Case, F, IntegerField, Value, When
from django.db.models.functions import Length
from django.http import HttpResponse
from django.shortcuts import redirect, render
from openpyxl import Workbook
from openpyxl.styles import Alignment, Font, PatternFill

from core.decorators import role_required
from core.models import Subject, UserProfile
from core.pagination import paginate
from results.models import Mentor, Olympiad, Result
from .templatetags.report_tags import score_fmt, short_name

COLUMNS = {
    'number': '№ п/п', 'student': 'Ученик', 'student_class': 'Класс ученика', 'olympiad_class': 'За какой класс написана олимпиада',
    'olympiad': 'Олимпиада', 'subject': 'Предмет', 'stage': 'Этап', 'score': 'Балл',
    'status': 'Результат', 'mentor': 'Наставник', 'academic_year': 'Учебный год',
}

STATUS_ORDER = ['Победитель', 'Призёр', 'Участник']
STAGE_ORDER = ['школьный', 'муниципальный', 'региональный', 'заключительный']

# ---------------------------------------------------------------------------
# Порядок строк.
#
# Каждый признак описан так, как его ждёт человек, а не как лежит в базе:
#   • классы идут 5 А, 5 Б … 10 А, 11 Е (а не «10» раньше «5»);
#   • этапы — от школьного к заключительному, а не по алфавиту;
#   • результаты — победитель, призёр, участник;
#   • баллы — от большего к меньшему;
#   • строки без предмета / наставника / балла всегда в конце, даже при обратном порядке.
# keys: (поле или выражение, по убыванию, может быть пустым)
# ---------------------------------------------------------------------------
SORTS = {
    'fio': {
        'label': 'ФИО ученика', 'hint': 'по алфавиту, А → Я', 'rev_hint': 'в обратном порядке, Я → А',
        'keys': [('student__surname', False, False), ('student__first_name', False, False), ('student__patronymic', False, False)],
    },
    'score': {
        'label': 'Балл', 'hint': 'от большего балла к меньшему, без балла в конце', 'rev_hint': 'от меньшего балла к большему, без балла в конце',
        'keys': [('score', True, True)],
    },
    'status': {
        'label': 'Результат', 'hint': 'победители, затем призёры, затем участники', 'rev_hint': 'участники, затем призёры, затем победители',
        'keys': [('status_rank', False, False)],
    },
    'subject': {
        'label': 'Предмет', 'hint': 'по алфавиту, «Без предмета» в конце', 'rev_hint': 'в обратном порядке, «Без предмета» в конце',
        'keys': [('subject__name', False, True)],
    },
    'olympiad': {
        'label': 'Олимпиада', 'hint': 'по алфавиту', 'rev_hint': 'в обратном порядке',
        'keys': [('olympiad__name', False, False)],
    },
    'student_class': {
        'label': 'Класс ученика', 'hint': 'от младших к старшим: 5 А … 11 Е', 'rev_hint': 'от старших к младшим: 11 Е … 5 А',
        'keys': [(Length('student_class'), False, False), ('student_class', False, False)],
    },
    'olympiad_class': {
        'label': 'Класс олимпиады', 'hint': 'от меньшего класса к большему', 'rev_hint': 'от большего класса к меньшему',
        'keys': [(Length('olympiad_class'), False, False), ('olympiad_class', False, False)],
    },
    'stage': {
        'label': 'Этап', 'hint': 'школьный → муниципальный → региональный → заключительный, без этапа в конце',
        'rev_hint': 'от заключительного к школьному, без этапа в конце',
        'keys': [('stage_rank', False, False), ('stage', False, False)],
    },
    'mentor': {
        'label': 'Наставник', 'hint': 'по алфавиту, без наставника в конце', 'rev_hint': 'в обратном порядке, без наставника в конце',
        'keys': [('mentor__surname', False, True), ('mentor__first_name', False, True)],
    },
    'year': {
        'label': 'Учебный год', 'hint': 'от новых к старым', 'rev_hint': 'от старых к новым',
        'keys': [('academic_year', True, False)],
    },
}

# Признаки, по которым можно разделить отчёт на группы: (название, как подписать группу).
# Группы идут в естественном порядке признака из SORTS. По ФИО и баллу группы не делят.
GROUPS = {
    'subject': ('Предмет', lambda r: r.subject.name if r.subject else 'Без предмета'),
    'olympiad': ('Олимпиада', lambda r: r.olympiad.name),
    'student_class': ('Класс ученика', lambda r: r.student_class),
    'olympiad_class': ('Класс олимпиады', lambda r: f'{r.olympiad_class} класс'),
    'stage': ('Этап', lambda r: r.stage or 'Этап не указан'),
    'mentor': ('Наставник', lambda r: str(r.mentor) if r.mentor else 'Без наставника'),
    'status': ('Результат', lambda r: r.status),
    'year': ('Учебный год', lambda r: r.academic_year),
}

# После выбранных признаков строки добирают порядок в таком виде, чтобы он был одинаковым при каждом открытии отчёта.
TIE_BREAKERS = ['fio', 'olympiad', 'subject', 'stage']


def report_options(params):
    """Как показать результаты: разделение на группы, признак сортировки внутри группы и обратный порядок."""
    group = params.get('group', '')
    group = group if group in GROUPS else ''
    sort = params.get('sort', 'fio')
    sort = sort if sort in SORTS else 'fio'
    return {
        'group': group, 'sort': sort, 'reverse': params.get('reverse') == '1',
        # заголовки групп имеют смысл только при разделении на группы
        'headers': bool(group) and params.get('headers') == '1',
    }


def order_text(opts):
    sort = SORTS[opts['sort']]
    text = f"сортировка: {sort['label'].lower()} ({sort['rev_hint'] if opts['reverse'] else sort['hint']})"
    if opts['group']:
        text = f"группы: {GROUPS[opts['group']][0].lower()} · внутри группы {text}"
    return text


def _order_by(opts):
    parts = []
    if opts['group']:
        parts.append((opts['group'], False))
    parts.append((opts['sort'], opts['reverse']))
    parts += [(key, False) for key in TIE_BREAKERS]
    expressions, used = [], set()
    for key, reverse in parts:
        if key in used:
            continue
        used.add(key)
        for field, desc, nullable in SORTS[key]['keys']:
            expr = F(field) if isinstance(field, str) else field
            if desc != reverse:
                expressions.append(expr.desc(nulls_last=True))
            else:
                expressions.append(expr.asc(nulls_last=True if nullable else None))
    expressions.append(F('id').asc())
    return expressions


def _many(params, name):
    return [v for v in params.getlist(name) if v]


def _ids(params, name):
    return [v for v in params.getlist(name) if v.isdigit()]


def filtered_results(request):
    """Результаты по отмеченным условиям. Пустой фильтр = без ограничений; в каждом можно отметить несколько значений.
    Порядок строк задаёт блок «Как показать результаты» (по умолчанию — по ФИО)."""
    p = request.GET
    qs = Result.objects.select_related('student', 'olympiad', 'subject', 'mentor').annotate(
        status_rank=Case(*[When(status=s, then=Value(i)) for i, s in enumerate(STATUS_ORDER)],
                         default=Value(len(STATUS_ORDER)), output_field=IntegerField()),
        # этап без названия и нестандартные этапы идут после четырёх основных
        stage_rank=Case(*[When(stage__iexact=s, then=Value(i)) for i, s in enumerate(STAGE_ORDER)],
                        When(stage='', then=Value(99)), default=Value(50), output_field=IntegerField()),
    )
    if _many(p, 'year'): qs = qs.filter(academic_year__in=_many(p, 'year'))
    if _ids(p, 'olympiad'): qs = qs.filter(olympiad_id__in=_ids(p, 'olympiad'))
    if _ids(p, 'subject'): qs = qs.filter(subject_id__in=_ids(p, 'subject'))
    if _many(p, 'stage'): qs = qs.filter(stage__in=_many(p, 'stage'))
    if _many(p, 'student_class'): qs = qs.filter(student_class__in=_many(p, 'student_class'))
    if _ids(p, 'mentor'): qs = qs.filter(mentor_id__in=_ids(p, 'mentor'))
    if _many(p, 'status'): qs = qs.filter(status__in=_many(p, 'status'))
    return qs.order_by(*_order_by(report_options(p)))


def _multi(params, name, label, empty, options):
    chosen = set(params.getlist(name))
    return {'name': name, 'label': label, 'empty': empty,
            'options': [{'value': str(v), 'text': str(t), 'checked': str(v) in chosen} for v, t in options]}


def _filter_fields(params):
    classes = sorted(Result.objects.order_by().values_list('student_class', flat=True).distinct(), key=lambda c: (len(c), c))
    return [
        _multi(params, 'year', 'Учебный год', 'Все годы', [(y, y) for y in Result.objects.order_by().values_list('academic_year', flat=True).distinct().order_by('-academic_year')]),
        _multi(params, 'olympiad', 'Олимпиада', 'Все олимпиады', [(o.id, o.name) for o in Olympiad.objects.all()]),
        _multi(params, 'subject', 'Предмет', 'Все предметы', [(s.id, s.name) for s in Subject.objects.all()]),
        _multi(params, 'stage', 'Этап', 'Все этапы', [(s, s) for s in Result.objects.exclude(stage='').order_by().values_list('stage', flat=True).distinct().order_by('stage')]),
        _multi(params, 'student_class', 'Класс ученика', 'Все классы', [(c, c) for c in classes]),
        _multi(params, 'mentor', 'Наставник', 'Все наставники', [(m.id, m) for m in Mentor.objects.all()]),
        _multi(params, 'status', 'Результат', 'Все результаты', list(Result.STATUS_CHOICES)),
    ]


def _cells(result, number, for_excel=False):
    """Значения всех столбцов одной строки. Экран показывает «—» и краткое имя наставника, Excel — чистые данные."""
    subject = result.subject.name if result.subject else 'Без предмета'
    if for_excel:
        score = float(result.score) if result.score is not None else ''
        mentor, stage = (str(result.mentor) if result.mentor else ''), result.stage
    else:
        score, mentor, stage = score_fmt(result.score), short_name(result.mentor), result.stage or '—'
    return {
        'number': number, 'student': result.student.full_name, 'student_class': result.student_class,
        'olympiad_class': result.olympiad_class, 'olympiad': result.olympiad.name, 'subject': subject,
        'stage': stage, 'score': score, 'status': result.status, 'mentor': mentor, 'academic_year': result.academic_year,
    }


def _preview_rows(page, selected, opts):
    """Строки страницы для таблицы; перед первой строкой каждой группы — заголовок группы (и в начале страницы)."""
    title, label = GROUPS[opts['group']] if opts['headers'] else (None, None)
    items, previous, first = [], None, page.start_index()
    for offset, result in enumerate(page.object_list):
        if label:
            group = f'{title}: {label(result)}'
            if group != previous:
                items.append({'header': group})
                previous = group
        cells = _cells(result, first + offset)
        items.append({'cells': [cells[key] for key in selected]})
    return items


@login_required
@role_required(UserProfile.DEPUTY)
def report_builder(request):
    params = request.GET
    selected = [c for c in params.getlist('columns') if c in COLUMNS]  # по умолчанию не отмечен ни один столбец
    fields = _filter_fields(params)
    opts = report_options(params)
    run = 'run' in params
    page, pager, no_columns, rows = None, {}, False, None
    if run and not selected:
        no_columns = True
    elif run:
        page, pager = paginate(request, filtered_results(request))
        rows = _preview_rows(page, selected, opts)
    chosen = [f"{f['label']}: {', '.join(o['text'] for o in f['options'] if o['checked'])}" for f in fields if any(o['checked'] for o in f['options'])]

    context = {
        'filter_fields': fields, 'columns': COLUMNS, 'selected': selected, 'column_list': list(COLUMNS.items()),
        'column_total': len(COLUMNS), 'no_columns': no_columns, 'rows': rows, 'page': page,
        'summary': ' · '.join(chosen) or 'Все данные, без ограничений',
        'opts': opts, 'order_text': order_text(opts), 'run': run,
        'group_options': [(key, title) for key, (title, _) in GROUPS.items()],
        'sort_options': [(key, s['label'], s['hint'], s['rev_hint']) for key, s in SORTS.items()],
        'sort_hint': SORTS[opts['sort']]['rev_hint' if opts['reverse'] else 'hint'],
        **pager,
    }
    return render(request, 'reports/list_report.html', context)


@login_required
@role_required(UserProfile.DEPUTY)
def report_excel(request):
    selected = [c for c in request.GET.getlist('columns') if c in COLUMNS]
    if not selected:
        messages.error(request, 'Отметьте хотя бы один столбец отчёта.')
        return redirect('report_builder')
    opts = report_options(request.GET)
    title, label = GROUPS[opts['group']] if opts['headers'] else (None, None)

    wb = Workbook()
    ws = wb.active
    ws.title = 'Список результатов'
    ws.append([COLUMNS[c] for c in selected])
    for cell in ws[1]:
        cell.font = Font(bold=True)
        cell.alignment = Alignment(horizontal='center', vertical='center')
    ws.freeze_panes = 'A2'
    widths = [len(COLUMNS[c]) for c in selected]
    previous = None
    for number, result in enumerate(filtered_results(request), 1):
        if label:
            group = f'{title}: {label(result)}'
            if group != previous:
                ws.append([group])
                row = ws.max_row
                if len(selected) > 1:
                    ws.merge_cells(start_row=row, start_column=1, end_row=row, end_column=len(selected))
                head = ws.cell(row=row, column=1)
                head.font = Font(bold=True)
                head.fill = PatternFill('solid', fgColor='E6F1EE')
                head.alignment = Alignment(horizontal='left', vertical='center')
                previous = group
        cells = _cells(result, number, for_excel=True)
        values = [cells[c] for c in selected]
        ws.append(values)
        widths = [max(w, len(str(v))) for w, v in zip(widths, values)]
    for index, width in enumerate(widths, 1):
        ws.column_dimensions[ws.cell(row=1, column=index).column_letter].width = min(max(width + 2, 12), 38)

    response = HttpResponse(content_type='application/vnd.openxmlformats-officedocument.spreadsheetml.sheet')
    response['Content-Disposition'] = "attachment; filename*=UTF-8''results_list.xlsx"
    wb.save(response)
    return response
