import re
from django.core.exceptions import ValidationError

GRADES = list(range(5, 12))                       # классы 5–11
LETTERS = list('АБВГДЕ')                          # в параллели не больше шести классов: А–Е
CLASS_CHOICES = [f'{g} {l}' for g in GRADES for l in LETTERS]   # '5 А' … '11 Е'

_CLASS_RE = re.compile(r'^\s*(\d{1,2})\s*([А-Яа-я])\s*$')
_NAME_RE = re.compile(r'^[А-Яа-яЁё]+(?:-[А-Яа-яЁё]+)*$')


def class_label(grade, letter):
    return f'{grade} {letter}'


def parse_class(value):
    """'9 А' или '9а' -> (9, 'А'); если запись не похожа на класс — None."""
    m = _CLASS_RE.match(value or '')
    if not m:
        return None
    grade, letter = int(m.group(1)), m.group(2).upper()
    return (grade, letter) if grade in GRADES and letter in LETTERS else None


def clean_name(value, required=True):
    """Фамилия, имя, отчество: только русские буквы, первая буква заглавная."""
    value = (value or '').strip()
    if not value:
        if required:
            raise ValidationError('Обязательное поле.')
        return ''
    if not _NAME_RE.match(value):
        raise ValidationError('Только буквы русского алфавита, без пробелов и цифр (в двойных фамилиях допустим дефис).')
    return '-'.join(part.capitalize() for part in value.split('-'))