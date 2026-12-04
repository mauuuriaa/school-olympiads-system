import re
import smtplib
from unittest import mock

from django.contrib.auth.models import User
from django.core import mail
from django.test import TestCase
from django.urls import reverse

from core.models import Department, UserProfile


class AccountsTests(TestCase):
    def setUp(self):
        self.math = Department.objects.create(name='Математика')
        self.deputy = User.objects.create_user('deputy', password='x')
        UserProfile.objects.create(user=self.deputy, role=UserProfile.DEPUTY, full_name='Зам Директора Иванович')
        self.client.login(username='deputy', password='x')

    def head(self, username='a.sokolova', **kw):
        user = User.objects.create_user(username, email=f'{username}@example.edu', password='Str0ng-pass!', **kw)
        UserProfile.objects.create(user=user, role=UserProfile.HEAD, department=self.math, full_name='Соколова Анна Викторовна')
        return user

    def data(self, **kw):
        return {'full_name': 'Ильин Дмитрий Сергеевич', 'username': 'd.ilyin', 'email': 'd.ilyin@example.edu',
                'department': self.math.pk, **kw}

    def test_list_shows_active_first_and_counts_disabled(self):
        self.head('a.sokolova')
        off = self.head('n.orlova')
        off.is_active = False
        off.save()
        r = self.client.get(reverse('account_list'))
        self.assertEqual(r.context['total'], 2)
        self.assertEqual([a.user.username for a in r.context['accounts']], ['a.sokolova', 'n.orlova'])
        self.assertContains(r, 'Отключённые записи остаются')
        self.assertContains(r, reverse('account_disable', args=[r.context['accounts'][0].pk]))
        self.assertNotContains(r, reverse('account_disable', args=[r.context['accounts'][1].pk]))   # у отключённой кнопки нет

    def test_only_deputy_has_access(self):
        self.client.logout()
        self.assertEqual(self.client.get(reverse('account_list')).status_code, 302)
        self.head()
        self.client.login(username='a.sokolova', password='Str0ng-pass!')
        for name in ('account_list', 'account_create'):
            self.assertRedirects(self.client.get(reverse(name)), reverse('home'))

    def test_nav_item_only_for_deputy(self):
        self.assertContains(self.client.get(reverse('home')), 'Учётные записи')
        self.head()
        self.client.login(username='a.sokolova', password='Str0ng-pass!')
        self.assertNotContains(self.client.get(reverse('home')), 'Учётные записи')

    def test_create_sends_link_and_user_sets_own_password(self):
        r = self.client.post(reverse('account_create'), self.data(), follow=True)
        self.assertRedirects(r, reverse('account_list'))
        user = User.objects.get(username='d.ilyin')
        self.assertFalse(user.has_usable_password())                 # заместитель пароль не задаёт
        self.assertEqual((user.profile.role, user.profile.department, user.profile.full_name),
                         (UserProfile.HEAD, self.math, 'Ильин Дмитрий Сергеевич'))
        self.assertEqual(len(mail.outbox), 1)
        self.assertEqual(mail.outbox[0].to, ['d.ilyin@example.edu'])
        self.assertIn('d.ilyin', mail.outbox[0].body)
        link = re.search(r'http://\S+/accounts/set-password/\S+/', mail.outbox[0].body).group(0)

        guest = self.client_class()
        r = guest.get(link, follow=True)
        self.assertTrue(r.context['validlink'])
        form_url = r.redirect_chain[-1][0]
        r = guest.post(form_url, {'new_password1': '12345', 'new_password2': '12345'})
        self.assertEqual(r.status_code, 200)                         # слабый пароль не принят
        r = guest.post(form_url, {'new_password1': 'Kafedra-2026!', 'new_password2': 'Kafedra-2026!'}, follow=True)
        self.assertRedirects(r, reverse('login'))
        self.assertTrue(guest.login(username='d.ilyin', password='Kafedra-2026!'))
        r = self.client_class().get(link, follow=True)               # ссылка одноразовая
        self.assertFalse(r.context['validlink'])

    def test_validation(self):
        self.head('d.ilyin')
        cases = [
            ({'username': 'D.Ilyin'}, 'username', 'занят'),                  # логин без учёта регистра
            ({'username': 'ab'}, 'username', 'От 3 до 40'),
            ({'username': 'иванов'}, 'username', 'От 3 до 40'),
            ({'email': 'D.ILYIN@example.edu', 'username': 'new.one'}, 'email', 'уже привязана'),
            ({'email': 'not-an-email'}, 'email', None),
            ({'full_name': 'Ильин'}, 'full_name', 'фамилию, имя'),
            ({'full_name': 'Ilyin Dmitry'}, 'full_name', None),
            ({'department': ''}, 'department', None),
        ]
        for patch, field, text in cases:
            r = self.client.post(reverse('account_create'), self.data(**patch))
            self.assertEqual(r.status_code, 200, patch)
            self.assertIn(field, r.context['form'].errors, patch)
            if text:
                self.assertIn(text, r.context['form'].errors[field][0])
        self.assertEqual(User.objects.count(), 2)                              # deputy + d.ilyin
        self.assertEqual(len(mail.outbox), 0)

    def test_mail_failure_creates_nothing(self):
        with mock.patch('accounts.views.send_mail', side_effect=smtplib.SMTPException('down')):
            r = self.client.post(reverse('account_create'), self.data())
        self.assertEqual(r.status_code, 200)
        self.assertContains(r, 'учётная запись не создана')
        self.assertFalse(User.objects.filter(username='d.ilyin').exists())
        self.assertFalse(UserProfile.objects.filter(full_name='Ильин Дмитрий Сергеевич').exists())

    def test_create_modal_opens_over_list(self):
        r = self.client.get(reverse('account_create'))
        self.assertContains(r, 'Пароль задаёт руководитель')
        self.assertContains(r, 'Выберите кафедру')
        self.assertContains(r, 'Всего записей')

    def test_disable_asks_then_blocks_login_and_open_session(self):
        user = self.head()
        profile = user.profile
        r = self.client.get(reverse('account_disable', args=[profile.pk]))
        self.assertContains(r, 'Отключить доступ?')
        self.assertContains(r, 'больше не сможет войти')
        user.refresh_from_db()
        self.assertTrue(user.is_active)                                       # просто открыть окно — ничего не меняет

        head_client = self.client_class()
        head_client.login(username='a.sokolova', password='Str0ng-pass!')
        self.assertEqual(head_client.get(reverse('result_list')).status_code, 200)

        r = self.client.post(reverse('account_disable', args=[profile.pk]), follow=True)
        self.assertRedirects(r, reverse('account_list'))
        user.refresh_from_db()
        self.assertFalse(user.is_active)
        self.assertContains(r, 'Отключена')
        self.assertEqual(head_client.get(reverse('result_list')).status_code, 302)   # открытая сессия перестала работать
        self.assertFalse(self.client_class().login(username='a.sokolova', password='Str0ng-pass!'))

    def test_disable_only_applies_to_department_heads(self):
        deputy_profile = self.deputy.profile
        self.assertEqual(self.client.post(reverse('account_disable', args=[deputy_profile.pk])).status_code, 404)
        self.deputy.refresh_from_db()
        self.assertTrue(self.deputy.is_active)

    def test_disable_requires_post_to_change(self):
        user = self.head()
        self.client.get(reverse('account_disable', args=[user.profile.pk]))
        user.refresh_from_db()
        self.assertTrue(user.is_active)
