from functools import wraps
from django.contrib import messages
from django.shortcuts import redirect

def role_required(*roles):
    def decorator(view):
        @wraps(view)
        def wrapped(request, *args, **kwargs):
            profile = getattr(request.user, 'profile', None)
            if not request.user.is_authenticated:
                return redirect('login')
            if not profile or profile.role not in roles:
                messages.error(request, 'У вас недостаточно прав для выполнения этого действия.')
                return redirect('home')
            return view(request, *args, **kwargs)
        return wrapped
    return decorator

def current_academic_year():
    from datetime import date
    today = date.today()
    start = today.year if today.month >= 9 else today.year - 1
    return f'{start}/{start + 1}'
