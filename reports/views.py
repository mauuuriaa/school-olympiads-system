from django.contrib import messages
from django.contrib.auth.decorators import login_required
from django.db.models.functions import Length
from django.http import HttpResponse
from django.shortcuts import redirect, render
from openpyxl import Workbook
from openpyxl.styles import Font, Alignment
from core.decorators import role_required
from core.pagination import paginate
from core.models import UserProfile, Subject
from results.models import Result, Olympiad, Mentor

COLUMNS = {
 'number':'№ п/п', 'student':'Ученик', 'student_class':'Класс ученика', 'olympiad_class':'За какой класс написана олимпиада',
 'olympiad':'Олимпиада', 'subject':'Предмет', 'stage':'Этап', 'score':'Балл',
 'status':'Результат', 'mentor':'Наставник', 'academic_year':'Учебный год'
}


def _many(params, name):
    return [v for v in params.getlist(name) if v]


def _ids(params, name):
    return [v for v in params.getlist(name) if v.isdigit()]


def filtered_results(request):
    """Результаты по отмеченным условиям. Пустой фильтр = без ограничений; в каждом можно отметить несколько значений.
    Порядок строк всегда один: по классам (5 А, 5 Б … 11 Е), внутри класса по алфавиту."""
    p = request.GET
    qs = Result.objects.select_related('student', 'olympiad', 'subject', 'mentor')
    if _many(p, 'year'): qs = qs.filter(academic_year__in=_many(p, 'year'))
    if _ids(p, 'olympiad'): qs = qs.filter(olympiad_id__in=_ids(p, 'olympiad'))
    if _ids(p, 'subject'): qs = qs.filter(subject_id__in=_ids(p, 'subject'))
    if _many(p, 'stage'): qs = qs.filter(stage__in=_many(p, 'stage'))
    if _many(p, 'student_class'): qs = qs.filter(student_class__in=_many(p, 'student_class'))
    if _ids(p, 'mentor'): qs = qs.filter(mentor_id__in=_ids(p, 'mentor'))
    if _many(p, 'status'): qs = qs.filter(status__in=_many(p, 'status'))
    return qs.order_by(Length('student_class'), 'student_class', 'student__surname', 'student__first_name',
                       'student__patronymic', 'olympiad__name', 'subject__name', 'id')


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


@login_required
@role_required(UserProfile.DEPUTY)
def report_builder(request):
    params = request.GET
    selected = [c for c in params.getlist('columns') if c in COLUMNS]  # по умолчанию не отмечен ни один столбец
    fields = _filter_fields(params)
    run = 'run' in params
    page, pager, no_columns = None, {}, False
    if run and not selected:
        no_columns = True
    elif run:
        page, pager = paginate(request, filtered_results(request))
    chosen = [f"{f['label']}: {', '.join(o['text'] for o in f['options'] if o['checked'])}" for f in fields if any(o['checked'] for o in f['options'])]
    
    context = {
        'filter_fields': fields, 'columns': COLUMNS, 'selected': selected, 'column_list': list(COLUMNS.items()),
        'column_total': len(COLUMNS), 'no_columns': no_columns, 'rows': page.object_list if page else None,
        'summary': ' · '.join(chosen) or 'Все данные, без ограничений', **pager,
    }
    return render(request, 'reports/list_report.html', context)


@login_required
@role_required(UserProfile.DEPUTY)
def report_excel(request):
    selected = [c for c in request.GET.getlist('columns') if c in COLUMNS]
    if not selected:
        messages.error(request, 'Отметьте хотя бы один столбец отчёта.')
        return redirect('report_builder')
    qs = filtered_results(request)
    wb=Workbook(); ws=wb.active; ws.title='Список результатов'
    ws.append([COLUMNS[c] for c in selected])
    for cell in ws[1]:
        cell.font=Font(bold=True); cell.alignment=Alignment(horizontal='center',vertical='center')
    for number, result in enumerate(qs, 1):
        values={
          'number':number,'student':result.student.full_name,'student_class':result.student_class,'olympiad_class':result.olympiad_class,
          'student':result.student.full_name,'student_class':result.student_class,'olympiad_class':result.olympiad_class,
          'olympiad':result.olympiad.name,'subject':result.subject.name if result.subject else 'Без предмета',
          'stage':result.stage,'score':float(result.score) if result.score is not None else '',
          'status':result.status,'mentor':str(result.mentor) if result.mentor else '', 'academic_year':result.academic_year,
        }
        ws.append([values[c] for c in selected])
    for col in ws.columns:
        letter=col[0].column_letter
        ws.column_dimensions[letter].width=min(max(max(len(str(cell.value or '')) for cell in col)+2,12),38)
    response=HttpResponse(content_type='application/vnd.openxmlformats-officedocument.spreadsheetml.sheet')
    response['Content-Disposition']="attachment; filename*=UTF-8''results_list.xlsx"
    wb.save(response)
    return response