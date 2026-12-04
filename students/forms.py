from django import forms
from django.core.exceptions import ValidationError
from core.classes import GRADES, LETTERS, class_label, clean_name, parse_class
from . import importer
from .models import Student


class StudentFormBase(forms.ModelForm):
    grade = forms.ChoiceField(label='Класс', choices=[('', 'Класс')] + [(str(g), str(g)) for g in GRADES])
    letter = forms.ChoiceField(label='Буква', choices=[('', 'Буква')] + [(l, l) for l in LETTERS])

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        if self.instance.pk:
            parsed = parse_class(self.instance.school_class)
            if parsed:
                self.initial['grade'], self.initial['letter'] = str(parsed[0]), parsed[1]
        self.order_fields(['surname', 'first_name', 'patronymic', 'grade', 'letter', 'status'])
        for field in self.fields.values():
            field.widget.attrs.setdefault('class', 'input')

    def clean_surname(self): return clean_name(self.cleaned_data.get('surname'))
    def clean_first_name(self): return clean_name(self.cleaned_data.get('first_name'))
    def clean_patronymic(self): return clean_name(self.cleaned_data.get('patronymic'), required=False)

    def clean(self):
        cleaned = super().clean()
        if cleaned.get('grade') and cleaned.get('letter'):
            cleaned['school_class'] = class_label(cleaned['grade'], cleaned['letter'])
            self.instance.school_class = cleaned['school_class']
        return cleaned


class StudentForm(StudentFormBase):
    """Добавление: при совпадении ФИО и класса просим подтверждение (тёзки возможны)."""
    confirm_possible_duplicate = forms.BooleanField(required=False, widget=forms.HiddenInput())

    class Meta:
        model = Student
        fields = ['surname', 'first_name', 'patronymic']
        widgets = {'surname': forms.TextInput(attrs={'placeholder': 'Иванов'}), 'first_name': forms.TextInput(attrs={'placeholder': 'Иван'}), 'patronymic': forms.TextInput(attrs={'placeholder': 'Иванович (необязательно)'})}

    def clean(self):
        cleaned = super().clean()
        if all(cleaned.get(k) for k in ['surname', 'first_name', 'school_class']):
            exists = Student.objects.filter(surname__iexact=cleaned['surname'], first_name__iexact=cleaned['first_name'],
                                            patronymic__iexact=cleaned.get('patronymic', ''), school_class=cleaned['school_class'])
            if exists.exists() and not cleaned.get('confirm_possible_duplicate'):
                self.add_error(None, 'В реестре уже есть обучающийся с таким ФИО и классом. Подтвердите сохранение, если это тёзка.')
        return cleaned


class StudentEditForm(StudentFormBase):
    """Редактирование: можно сменить класс, исправить ФИО и поставить статус «Выбыл»."""
    class Meta:
        model = Student
        fields = ['surname', 'first_name', 'patronymic', 'status']

class StudentImportUploadForm(forms.Form):
    """Шаг 1 загрузки списка: файл и режим."""
    file = forms.FileField(label='Файл со списком')
    mode = forms.ChoiceField(label='Что сделать со списком', choices=importer.MODES, initial=importer.MODE_ADD, widget=forms.RadioSelect)

    def clean_file(self):
        uploaded = self.cleaned_data['file']
        try:
            importer.check_file_name(uploaded.name)
        except importer.ImportFileError as exc:
            raise ValidationError(str(exc))
        if uploaded.size > importer.MAX_FILE_SIZE:
            raise ValidationError('Файл больше 10 МБ.')
        return uploaded
