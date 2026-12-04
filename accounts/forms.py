import re

from django import forms
from django.contrib.auth.models import User
from django.core.exceptions import ValidationError

from core.classes import clean_name
from core.models import Department

USERNAME_RE = re.compile(r'^[a-z0-9][a-z0-9._-]{2,39}$')


class AccountCreateForm(forms.Form):
    """Создание учётной записи руководителя кафедры. Пароль здесь не вводится: его задаёт сам руководитель по ссылке из письма."""
    full_name = forms.CharField(label='ФИО', max_length=200, widget=forms.TextInput(attrs={'placeholder': 'Фамилия Имя Отчество'}))
    username = forms.CharField(label='Логин', max_length=40, widget=forms.TextInput(attrs={'placeholder': 'Например, a.sokolova', 'autocomplete': 'off'}))
    email = forms.EmailField(label='Почта', max_length=254, widget=forms.EmailInput(attrs={'placeholder': 'name@example.edu'}))
    department = forms.ModelChoiceField(label='Кафедра', queryset=Department.objects.none(), empty_label='Выберите кафедру')

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields['department'].queryset = Department.objects.all()
        for field in self.fields.values():
            field.widget.attrs.setdefault('class', 'input')

    def clean_full_name(self):
        parts = self.cleaned_data['full_name'].split()
        if not 2 <= len(parts) <= 3:
            raise ValidationError('Укажите фамилию, имя и (если есть) отчество через пробел.')
        return ' '.join(clean_name(p) for p in parts)

    def clean_username(self):
        username = self.cleaned_data['username'].strip().lower()
        if not USERNAME_RE.match(username):
            raise ValidationError('От 3 до 40 символов: латинские буквы, цифры, точка, дефис и подчёркивание.')
        if User.objects.filter(username__iexact=username).exists():
            raise ValidationError('Такой логин уже занят.')
        return username

    def clean_email(self):
        email = self.cleaned_data['email'].strip().lower()
        if User.objects.filter(email__iexact=email).exists():
            raise ValidationError('Эта почта уже привязана к другой учётной записи.')
        return email
