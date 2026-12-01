from students.models import Student

ROLE_LABELS = {'deputy': 'Зам. директора', 'head': 'Рук. кафедры'}


def ui(request):
    """Данные для оболочки страницы: подпись роли и число обучающихся в меню."""
    user = request.user
    if not user.is_authenticated:
        return {}
    profile = getattr(user, 'profile', None)
    data = {'role_label': ROLE_LABELS.get(profile.role, user.username) if profile else user.username}
    if profile and profile.role == 'deputy':
        data['nav_student_count'] = Student.objects.count()
    return data