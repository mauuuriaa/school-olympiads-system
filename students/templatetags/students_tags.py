from django import template

register = template.Library()


@register.filter
def ru_plural(number, forms):
    """24|ru_plural:"ученик,ученика,учеников" -> «ученика» (без самого числа)."""
    one, few, many = forms.split(',')
    n = abs(int(number))
    if n % 10 == 1 and n % 100 != 11:
        return one
    if 2 <= n % 10 <= 4 and not 12 <= n % 100 <= 14:
        return few
    return many
