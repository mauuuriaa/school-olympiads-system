from django.contrib import messages
from django.contrib.auth.decorators import login_required
from django.db import IntegrityError, transaction
from django.db.models import Count, Q
from django.shortcuts import get_object_or_404, render, redirect

from core.models import UserProfile, Subject
from core.decorators import role_required
from core.pagination import paginate

from .models import Result, Olympiad, Mentor, results_for_user
from .forms import ResultForm

DUPLICATE_TEXT = 'Такой результат уже есть: совпадают обучающийся, олимпиада, предмет, этап и учебный год.'
STAGE_HINTS = ['школьный', 'муниципальный', 'региональный', 'заключительный']


def _list_context(request):
    profile = getattr(request.user, 'profile', None)
    base = results_for_user(request.user)
    results = base
    q = request.GET.get('q', '').strip(); olympiad = request.GET.get('olympiad', '').strip(); year = request.GET.get('year', '').strip(); subject = request.GET.get('subject', '').strip(); stage = request.GET.get('stage', '').strip(); status = request.GET.get('status', '').strip()
    for word in q.split():
        results = results.filter(Q(student__surname__icontains=word) | Q(student__first_name__icontains=word) | Q(student__patronymic__icontains=word))
    if olympiad.isdigit(): results = results.filter(olympiad_id=olympiad)
    if year: results = results.filter(academic_year=year)
    if subject.isdigit(): results = results.filter(subject_id=subject)
    if stage: results = results.filter(stage=stage)
    if status: results = results.filter(status=status)
    if profile and profile.role == UserProfile.HEAD:
        subjects = Subject.objects.filter(department_id=profile.department_id)
    else:
        subjects = Subject.objects.all()
    stats = results.aggregate(total=Count('id'), winners=Count('id', filter=Q(status='Победитель')),
                              prizes=Count('id', filter=Q(status='Призёр')), participants=Count('id', filter=Q(status='Участник')))
    page, ctx = paginate(request, results)
    ctx.update({
        'results': page.object_list, 'stats': stats, 'q': q, 'selected_olympiad': olympiad, 'year': year, 'selected_subject': subject, 'stage': stage, 'selected_status': status,
        'olympiads': Olympiad.objects.all(), 'subjects': subjects,
        'years': base.order_by().values_list('academic_year', flat=True).distinct().order_by('-academic_year'),
        'stages': base.exclude(stage='').order_by().values_list('stage', flat=True).distinct().order_by('stage'),
        'status_choices': [c[0] for c in Result.STATUS_CHOICES],
    })
    return ctx


def _form_context(form, **extra):
    stages = sorted(set(STAGE_HINTS) | set(Result.objects.exclude(stage='').values_list('stage', flat=True)))
    return {'form': form, 'olympiad_names': Olympiad.objects.values_list('name', flat=True),
            'stage_names': stages, 'mentor_names': [str(m) for m in Mentor.objects.all()], **extra}


@login_required
@role_required(UserProfile.DEPUTY, UserProfile.HEAD)
def result_list(request):
    return render(request, 'results/list.html', _list_context(request))


def _save(form):
    """Сохраняет форму; при гонке с другим вводом ловит нарушение уникальности."""
    try:
        with transaction.atomic():
            form.save()
        return True
    except IntegrityError:
        form.add_error(None, DUPLICATE_TEXT)
        return False


@login_required
@role_required(UserProfile.DEPUTY, UserProfile.HEAD)
def result_create(request):
    if request.method == 'POST':
        form = ResultForm(request.POST, user=request.user)
        if form.is_valid() and _save(form):
            messages.success(request, 'Результат успешно добавлен.')
            return redirect('result_list')
    else: form = ResultForm(user=request.user)
    return render(request, 'results/list.html', {**_list_context(request), **_form_context(form)})


@login_required
@role_required(UserProfile.DEPUTY, UserProfile.HEAD)
def result_update(request, pk):
    # руководитель кафедры не может открыть чужой результат: для него такой записи «нет»
    result = get_object_or_404(results_for_user(request.user), pk=pk)
    if request.method == 'POST':
        form = ResultForm(request.POST, instance=result, user=request.user)
        if form.is_valid() and _save(form):
            messages.success(request, 'Результат сохранён.')
            return redirect('result_list')
    else: form = ResultForm(instance=result, user=request.user)
    return render(request, 'results/list.html', {**_list_context(request), **_form_context(form, edit=True, result=result)})


@login_required
@role_required(UserProfile.DEPUTY, UserProfile.HEAD)
def result_delete(request, pk):
    result = get_object_or_404(results_for_user(request.user), pk=pk)
    if request.method == 'POST':
        result.delete()
        messages.success(request, 'Результат удалён.')
        return redirect('result_list')
    return render(request, 'confirm_delete.html', {
        'title': 'Удаление результата', 'object_text': f'{result.student.full_name} — {result.olympiad.name}, {result.academic_year}',
        'blocked': False, 'back_url': 'result_list',
    })