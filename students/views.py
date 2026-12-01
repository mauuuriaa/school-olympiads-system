import re

from django.contrib import messages
from django.contrib.auth.decorators import login_required
from django.db.models import Count, Q
from django.shortcuts import get_object_or_404, redirect, render

from core.decorators import role_required
from core.models import UserProfile
from core.pagination import paginate
from .forms import StudentForm, StudentEditForm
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