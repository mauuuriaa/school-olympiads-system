import re
from collections import Counter

from django import forms
from django.core.exceptions import ValidationError
from django.db.models import Q

from core.classes import CLASS_CHOICES, GRADES, class_label, parse_class
from core.decorators import current_academic_year
from core.models import UserProfile
from students.models import Student
from .models import Result, Olympiad, Mentor

LETTER_RE = re.compile(r'[A-Za-zА-Яа-яЁё]')


class ResultForm(forms.ModelForm):
    student_text = forms.CharField(label='Ученик', max_length=250, widget=forms.TextInput(attrs={'list': 'student-list', 'autocomplete': 'off', 'placeholder': 'Начните вводить фамилию и выберите из списка'}))
    student_class = forms.ChoiceField(label='Класс ученика', required=False, choices=[('', 'Как в реестре')] + [(c, c) for c in CLASS_CHOICES])
    olympiad_class = forms.ChoiceField(label='За какой класс написана олимпиада', required=False, choices=[('', 'Как класс ученика')] + [(str(g), f'{g} класс') for g in GRADES])
    olympiad_name = forms.CharField(label='Олимпиада', max_length=200, widget=forms.TextInput(attrs={'list': 'olympiad-list', 'autocomplete': 'off'}))
    mentor_name = forms.CharField(label='Наставник', required=False, max_length=250, help_text='Фамилия Имя Отчество, необязательно', widget=forms.TextInput(attrs={'list': 'mentor-list', 'autocomplete': 'off'}))

    class Meta:
        model = Result
        fields = ['subject', 'stage', 'student_class', 'olympiad_class', 'score', 'status']
        widgets = {'stage': forms.TextInput(attrs={'placeholder': 'Например: муниципальный', 'list': 'stage-list', 'autocomplete': 'off'}), 'score': forms.NumberInput(attrs={'step': '0.01', 'min': '0'})}

    def __init__(self, *args, user=None, **kwargs):
        super().__init__(*args, **kwargs)
        self.user = user
        self._resolved_student = None
        condition = Q(status=Student.STUDIES)
        if self.instance.pk:
            # при правке оставляем и ученика этого результата, даже если он уже выпускник
            condition |= Q(pk=self.instance.student_id)
        students = list(Student.objects.filter(condition).order_by('surname', 'first_name', 'patronymic'))
        counts = Counter(f'{s.full_name} · {s.school_class}' for s in students)
        self._by_label, self._by_name, self.student_options, labels = {}, {}, [], {}
        for s in students:
            label = f'{s.full_name} · {s.school_class}'
            if counts[label] > 1:
                label += f' №{s.pk}'  # два одинаковых ученика: различаем номером
            parsed = parse_class(s.school_class)
            self._by_label[label.casefold()] = s
            self._by_name.setdefault(s.full_name.casefold(), []).append(s)
            self.student_options.append({'label': label, 'school_class': class_label(*parsed) if parsed else '', 'grade': parsed[0] if parsed else ''})
            labels[s.pk] = label
        if self.instance.pk:
            self.initial['student_text'] = labels.get(self.instance.student_id, '')
            self.initial['olympiad_name'] = self.instance.olympiad.name
            self.initial['mentor_name'] = str(self.instance.mentor) if self.instance.mentor else ''
            parsed = parse_class(self.instance.student_class)
            self.initial['student_class'] = class_label(*parsed) if parsed else self.instance.student_class
            self.initial['olympiad_class'] = str(self.instance.olympiad_class)
            for name in ('student_class', 'olympiad_class'):  # старые записи с нестандартным значением не теряем
                if self.initial[name] not in dict(self.fields[name].choices):
                    self.fields[name].choices = list(self.fields[name].choices) + [(self.initial[name], self.initial[name])]
        self.fields['subject'].required = False
        self.fields['subject'].empty_label = 'Без предмета'
        self.fields['status'].label = 'Результат'
        self.fields['status'].choices = [('', 'Выберите результат')] + list(Result.STATUS_CHOICES)
        self.fields['score'].label = 'Балл'
        self.fields['score'].required = False
        self.order_fields(['student_text', 'student_class', 'olympiad_class', 'olympiad_name', 'subject', 'stage', 'status', 'score', 'mentor_name'])
        for field in self.fields.values():
            field.widget.attrs.setdefault('class', 'input')
        if user and hasattr(user, 'profile') and user.profile.role == UserProfile.HEAD:
            if user.profile.department_id:
                self.fields['subject'].queryset = self.fields['subject'].queryset.filter(department_id=user.profile.department_id)
            else:
                self.fields['subject'].queryset = self.fields['subject'].queryset.none()

    def clean_student_text(self):
        text = ' '.join((self.cleaned_data.get('student_text') or '').split()).casefold()
        student = self._by_label.get(text)
        if not student:
            same_name = self._by_name.get(text, [])
            if len(same_name) == 1:
                student = same_name[0]
            elif len(same_name) > 1:
                raise ValidationError('Учеников с таким ФИО несколько. Выберите нужного из списка (с классом).')
        if not student:
            raise ValidationError('Такого ученика нет в реестре. Выберите ученика из списка; новых учеников добавляют в разделе «Ученики».')
        self._resolved_student = student
        return self.cleaned_data['student_text']

    def clean_stage(self):
        stage = ' '.join((self.cleaned_data.get('stage') or '').split())
        if stage and not LETTER_RE.search(stage):
            raise ValidationError('Этап — это название (например, «муниципальный»), а не число.')
        return stage

    def clean(self):
        cleaned = super().clean()
        student = self._resolved_student if 'student_text' in cleaned else None
        if student:
            self.instance.student = student
            if not cleaned.get('student_class'):
                parsed = parse_class(student.school_class)
                cleaned['student_class'] = class_label(*parsed) if parsed else student.school_class
            if not cleaned.get('olympiad_class'):
                parsed = parse_class(cleaned['student_class'])
                cleaned['olympiad_class'] = str(parsed[0]) if parsed else ''
            if not cleaned['olympiad_class']:
                self.add_error('olympiad_class', 'Укажите, за какой класс написана олимпиада.')
        profile = getattr(self.user, 'profile', None)
        subject = cleaned.get('subject')
        if profile and profile.role == UserProfile.HEAD:
            if not subject:
                self.add_error('subject', 'Руководитель кафедры должен указать предмет своей кафедры.')
            elif subject.department_id != profile.department_id:
                self.add_error('subject', 'Можно выбирать только предметы своей кафедры.')
        # Дубль: тот же обучающийся, предмет, олимпиада, этап и учебный год.
        name = (cleaned.get('olympiad_name') or '').strip()
        if student and name and not self.errors:
            olympiad = Olympiad.objects.filter(name__iexact=name).first()
            if olympiad:
                year = self.instance.academic_year or current_academic_year()
                same = Result.objects.filter(student=student, olympiad=olympiad, subject=subject, academic_year=year)
                if self.instance.pk:
                    same = same.exclude(pk=self.instance.pk)
                stage = (cleaned.get('stage') or '').strip().casefold()  # этап сравниваем без учёта регистра
                if any(r.stage.strip().casefold() == stage for r in same):
                    self.add_error(None, 'Такой результат уже есть: совпадают обучающийся, олимпиада, предмет, этап и учебный год.')
        return cleaned

    def save(self, commit=True):
        result = super().save(commit=False)
        result.student = self._resolved_student
        if not result.academic_year:  # год проставляется при создании; при правке остаётся прежним
            result.academic_year = current_academic_year()
        olympiad_name = self.cleaned_data['olympiad_name'].strip()
        result.olympiad = Olympiad.objects.filter(name__iexact=olympiad_name).first() or Olympiad.objects.create(name=olympiad_name)
        mentor_name = self.cleaned_data.get('mentor_name', '').strip()
        if mentor_name:
            parts = mentor_name.split()
            result.mentor, _ = Mentor.objects.get_or_create(surname=parts[0], first_name=parts[1] if len(parts) > 1 else '', patronymic=' '.join(parts[2:]) if len(parts) > 2 else '')
        else: result.mentor = None
        if commit: result.save()
        return result