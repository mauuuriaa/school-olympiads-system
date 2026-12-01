from django import template
register = template.Library()
@register.filter
def get_item(dictionary, key):
    return dictionary.get(key, '')

@register.filter
def score_fmt(value):
    """82.00 -> 82, 82.50 -> 82.5, пусто -> —"""
    if value is None or value == '':
        return '—'
    return format(value.normalize(), 'f') if hasattr(value, 'normalize') else value


@register.filter
def short_name(mentor):
    """Иванова Елена Петровна -> Иванова Е. П."""
    if not mentor:
        return '—'
    parts = [mentor.surname, mentor.first_name, mentor.patronymic]
    return ' '.join([parts[0]] + [f'{p[0]}.' for p in parts[1:] if p])