from django.contrib.auth.decorators import login_required
from django.shortcuts import render
from core.decorators import current_academic_year
from students.models import Student
from results.models import results_for_user

@login_required
def home(request):
    qs = results_for_user(request.user)
    context = {
        'academic_year': current_academic_year().replace('/', ' / '),
        'result_count': qs.count(), 'winner_count': qs.filter(status='Победитель').count(),
        'prize_count': qs.filter(status='Призёр').count(), 'participant_count': qs.filter(status='Участник').count(),
    }
    return render(request, 'core/home.html', context)