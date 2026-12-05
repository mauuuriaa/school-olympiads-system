import re

from django.contrib import messages
from django.contrib.auth.decorators import login_required
from django.db import transaction
from django.db.models import Count, Q
from django.shortcuts import get_object_or_404, redirect, render

from core.audit import log_event
from core.decorators import role_required
from core.models import UserProfile
from core.pagination import paginate
from . import importer
from .forms import StudentForm, StudentEditForm, StudentImportUploadForm
from .models import Student


def _class_key(value):
    m = re.match(r'(\d+)\s*(.*)', value)
    return (int(m.group(1)), m.group(2)) if m else (99, value)


def _list_context(request):
    q = request.GET.get('q', '').strip(); class_filter = request.GET.get('class', '').strip(); status = request.GET.get('status', '').strip()
    students = Student.objects.annotate(results_count=Count('results'))
    for word in q.split():  # «Иванов Иван» ищется по каждому слову в любом из трёх полей
        students = students.filter(Q(surname__icontains=word) | Q(first_name__icontains=word) | Q(patronymic__icontains=word))
    if class_filter: students = students.filter(school_class=class_filter)
    if status: students = students.filter(status=status)
    page, ctx = paginate(request, students.order_by('surname', 'first_name', 'patronymic'))
    classes = sorted(Student.objects.order_by().values_list('school_class', flat=True).distinct(), key=_class_key)
    ctx.update({'students': page.object_list, 'q': q, 'class_filter': class_filter, 'status': status,
                'classes': classes, 'total': Student.objects.count(), 'status_choices': Student.STATUS_CHOICES})
    return ctx


@login_required
@role_required(UserProfile.DEPUTY)
def student_list(request):
    return render(request, 'students/list.html', _list_context(request))


@login_required
@role_required(UserProfile.DEPUTY)
def student_create(request):
    # форма открывается окном поверх списка, как в макете
    if request.method == 'POST':
        data = request.POST.copy()
        if data.get('confirm_duplicate') == 'yes': data['confirm_possible_duplicate'] = 'on'
        form = StudentForm(data)
        if form.is_valid():
            student = form.save()
            messages.success(request, f'Обучающийся {student.full_name} добавлен.')
            return redirect('student_list')
        duplicate_warning = bool(form.non_field_errors()) and request.POST.get('confirm_duplicate') != 'yes'
    else:
        form, duplicate_warning = StudentForm(), False
    return render(request, 'students/list.html', {**_list_context(request), 'form': form, 'duplicate_warning': duplicate_warning})


@login_required
@role_required(UserProfile.DEPUTY)
def student_update(request, pk):
    student = get_object_or_404(Student, pk=pk)
    form = StudentEditForm(request.POST or None, instance=student)
    if request.method == 'POST' and form.is_valid():
        form.save()
        messages.success(request, f'Данные обучающегося {student.full_name} сохранены.')
        return redirect('student_list')
    return render(request, 'students/list.html', {**_list_context(request), 'form': form, 'edit': True, 'student': student})


@login_required
@role_required(UserProfile.DEPUTY)
def student_delete(request, pk):
    student = get_object_or_404(Student, pk=pk)
    results_count = student.results.count()
    # Обучающегося с результатами удалять нельзя: иначе результаты пропадут из отчётов.
    if request.method == 'POST' and not results_count:
        name = student.full_name
        student.delete()
        messages.success(request, f'Обучающийся {name} удалён.')
        return redirect('student_list')
    return render(request, 'confirm_delete.html', {
        'title': 'Удаление обучающегося', 'object_text': f'{student.full_name}, {student.school_class}',
        'blocked': results_count > 0,
        'blocked_text': f'У обучающегося есть результаты ({results_count}). Сначала удалите их в разделе «Результаты».',
        'back_url': 'student_list',
    })


# --------------------------------------------------------------------------- загрузка списка файлом

SESSION_KEY = 'student_import'
RESULT_KEY = 'student_import_result'
SHOWN_ERRORS = 200     # столько ошибок показываем на экране; остальные — числом
SHOWN_NAMES = 300


def _import_state(request):
    return request.session.get(SESSION_KEY)


def _import_missing(request):
    messages.error(request, 'Загрузка не начата или устарела. Выберите файл ещё раз.')
    return redirect('student_import')


def _import_page(request, step, **extra):
    """Загрузка открывается окном поверх списка учеников, как в макете."""
    return render(request, 'students/list.html', {**_list_context(request), 'import_step': step, **extra})


@login_required
@role_required(UserProfile.DEPUTY)
def student_import(request):
    """Шаг 1. Файл и режим."""
    if request.method == 'POST':
        form = StudentImportUploadForm(request.POST, request.FILES)
        if form.is_valid():
            try:
                table = importer.read_table(form.cleaned_data['file'])
            except importer.ImportFileError as exc:
                form.add_error('file', str(exc))
            else:
                request.session[SESSION_KEY] = {
                    'filename': form.cleaned_data['file'].name, 'mode': form.cleaned_data['mode'], 'table': table,
                    'mapping': importer.suggest_mapping(table['headers']),
                }
                return redirect('student_import_mapping')
    else:
        request.session.pop(SESSION_KEY, None)    # новая загрузка начинается с чистого листа
        form = StudentImportUploadForm()
    return _import_page(request, 1, upload_form=form, max_rows=importer.MAX_ROWS)


@login_required
@role_required(UserProfile.DEPUTY)
def student_import_mapping(request):
    """Шаг 2. Какой столбец что содержит."""
    state = _import_state(request)
    if not state:
        return _import_missing(request)
    table = state['table']
    mapping, errors = state['mapping'], []
    if request.method == 'POST':
        mapping = [request.POST.get(f'map_{i}', '') for i in range(len(table['headers']))]
        errors = importer.mapping_errors(table['headers'], mapping)
        state['mapping'] = mapping
        request.session[SESSION_KEY] = state
        if not errors:
            return redirect('student_import_preview')
    columns = [{'index': i, 'header': h, 'example': e, 'selected': m}
               for i, (h, e, m) in enumerate(zip(table['headers'], table['examples'], mapping))]
    return _import_page(request, 2, state=state, columns=columns, targets=importer.TARGETS, skip=importer.SKIP, errors=errors,
                        row_count=len(table['rows']), column_count=len(columns), mapped_count=sum(1 for m in mapping if m))


@login_required
@role_required(UserProfile.DEPUTY)
def student_import_preview(request):
    """Шаг 3. Проверка файла и подтверждение. В базе ничего не меняется."""
    state = _import_state(request)
    if not state:
        return _import_missing(request)
    table, mapping = state['table'], state['mapping']
    if importer.mapping_errors(table['headers'], mapping):
        return redirect('student_import_mapping')
    plan = importer.run_import(table, mapping, state['mode'])
    studying = Student.objects.filter(status=Student.STUDIES).count()
    leaving = len(plan.graduates) + len(plan.left)
    return _import_page(
        request, 3, state=state, plan=plan, row_count=len(table['rows']), column_count=len(table['headers']),
        errors=plan.errors[:SHOWN_ERRORS], more_errors=max(0, len(plan.errors) - SHOWN_ERRORS),
        sync=state['mode'] == importer.MODE_SYNC, studying=studying, leaving=leaving,
        # если в «полном» списке не хватает почти трети лицея, скорее всего, загружен не тот файл
        many_leaving=leaving > 0 and leaving * 10 >= studying * 3,
        new_names=plan.new[:SHOWN_NAMES], update_rows=plan.updates[:SHOWN_NAMES],
        graduate_names=plan.graduates[:SHOWN_NAMES], left_names=plan.left[:SHOWN_NAMES])


@login_required
@role_required(UserProfile.DEPUTY)
def student_import_apply(request):
    if request.method != 'POST':
        return redirect('student_import_preview')
    state = _import_state(request)
    if not state:
        return _import_missing(request)
    try:
        with transaction.atomic():
            # план строится заново внутри транзакции: пока заместитель смотрел сводку, список мог измениться
            plan = importer.run_import(state['table'], state['mapping'], state['mode'])
            if plan.errors:
                raise ValueError('errors')
            importer.apply_plan(plan)
    except ValueError:
        messages.error(request, 'С момента проверки данные изменились, и в файле появились ошибки. В базе ничего не изменено.')
        return redirect('student_import_preview')
    request.session.pop(SESSION_KEY, None)
    log_event(request, 'students_import', file=state['filename'], mode=state['mode'], new=len(plan.new), class_changed=len(plan.updates),
              graduates=len(plan.graduates), left=len(plan.left))
    request.session[RESULT_KEY] = {
        'filename': state['filename'], 'sheet': state['table'].get('sheet', ''), 'columns': len(state['table']['headers']),
        'sync': state['mode'] == importer.MODE_SYNC, 'new': len(plan.new), 'updated': len(plan.updates),
        'unchanged': plan.unchanged, 'graduates': len(plan.graduates), 'left': len(plan.left),
    }
    return redirect('student_import_done')


@login_required
@role_required(UserProfile.DEPUTY)
def student_import_done(request):
    """Экран «Загрузка завершена»; показывается один раз, обновление страницы ведёт к списку."""
    result = request.session.pop(RESULT_KEY, None)
    if not result:
        return redirect('student_list')
    return _import_page(request, 4, result=result)


@login_required
@role_required(UserProfile.DEPUTY)
def student_import_cancel(request):
    if request.method == 'POST':
        request.session.pop(SESSION_KEY, None)
        messages.success(request, 'Загрузка отменена, список не изменён.')
    return redirect('student_list')
