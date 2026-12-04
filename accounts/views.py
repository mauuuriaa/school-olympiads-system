import smtplib

from django.contrib import messages
from django.contrib.auth import views as auth_views
from django.contrib.auth.decorators import login_required
from django.contrib.auth.models import User
from django.contrib.auth.tokens import default_token_generator
from django.core.mail import send_mail
from django.db import IntegrityError, transaction
from django.shortcuts import get_object_or_404, redirect, render
from django.template.loader import render_to_string
from django.urls import reverse, reverse_lazy
from django.utils.encoding import force_bytes
from django.utils.http import urlsafe_base64_encode

from core.audit import log_event
from core.decorators import role_required
from core.models import UserProfile
from .forms import AccountCreateForm


def _heads():
    """Руководители кафедр: сначала действующие (в порядке создания), отключённые остаются в списке ниже."""
    return (UserProfile.objects.filter(role=UserProfile.HEAD).select_related('user', 'department')
            .order_by('-user__is_active', 'user_id'))


def _list_context():
    accounts = list(_heads())
    return {'accounts': accounts, 'total': len(accounts)}


def send_password_link(request, user):
    """Письмо со ссылкой, по которой руководитель сам задаёт пароль. Заместитель директора пароля не видит."""
    link = request.build_absolute_uri(reverse('password_set', kwargs={
        'uidb64': urlsafe_base64_encode(force_bytes(user.pk)), 'token': default_token_generator.make_token(user)}))
    body = render_to_string('registration/password_set_email.txt', {
        'name': user.profile.display_name, 'username': user.username, 'link': link,
        'days': 7})
    send_mail('Доступ к системе СФАО', body, None, [user.email], fail_silently=False)


@login_required
@role_required(UserProfile.DEPUTY)
def account_list(request):
    return render(request, 'accounts/list.html', _list_context())


@login_required
@role_required(UserProfile.DEPUTY)
def account_create(request):
    form = AccountCreateForm(request.POST or None)
    if request.method == 'POST' and form.is_valid():
        data = form.cleaned_data
        try:
            with transaction.atomic():
                # пароля нет: вход закрыт, пока руководитель не задаст его по ссылке
                user = User.objects.create_user(username=data['username'], email=data['email'])
                UserProfile.objects.create(user=user, role=UserProfile.HEAD, department=data['department'], full_name=data['full_name'])
                # если письмо не ушло, запись не создаётся: иначе руководитель остался бы без доступа
                send_password_link(request, user)
        except IntegrityError:
            form.add_error('username', 'Такой логин уже занят.')
        except (smtplib.SMTPException, OSError):
            form.add_error(None, 'Не удалось отправить письмо на указанную почту, поэтому учётная запись не создана. '
                                 'Проверьте адрес и настройки почты сервера и повторите попытку.')
        else:
            log_event(request, 'account_created', login=user.username, department=data['department'].name)
            messages.success(request, f'Учётная запись создана. Письмо со ссылкой для установки пароля отправлено на {user.email}.')
            return redirect('account_list')
    return render(request, 'accounts/list.html', {**_list_context(), 'form': form})


@login_required
@role_required(UserProfile.DEPUTY)
def account_disable(request, pk):
    profile = get_object_or_404(_heads(), pk=pk)
    if request.method == 'POST':
        if profile.user.is_active:
            # неактивного пользователя Django не пускает ни при входе, ни по уже открытой сессии
            profile.user.is_active = False
            profile.user.save(update_fields=['is_active'])
            log_event(request, 'account_disabled', login=profile.user.username)
            messages.success(request, f'Доступ отключён: {profile.display_name}.')
        return redirect('account_list')
    return render(request, 'accounts/list.html', {**_list_context(), 'confirm': profile})


class PasswordSetView(auth_views.PasswordResetConfirmView):
    """Страница по ссылке из письма: руководитель сам задаёт пароль (не короче 8 символов)."""
    template_name = 'registration/password_set.html'
    success_url = reverse_lazy('login')

    def form_valid(self, form):
        response = super().form_valid(form)
        log_event(self.request, 'password_set', login=self.user.username)
        messages.success(self.request, 'Пароль задан. Теперь можно войти в систему.')
        return response
