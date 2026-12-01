from django.core.paginator import Paginator

PAGE_SIZE = 10  # строк на странице; в макете их 6 только потому, что экран показан сокращённо


def paginate(request, queryset):
    """Возвращает страницу и данные для partials/_pager.html (ссылки сохраняют текущие фильтры)."""
    paginator = Paginator(queryset, PAGE_SIZE)
    page = paginator.get_page(request.GET.get('page'))
    params = request.GET.copy()
    params.pop('page', None)
    return page, {
        'page': page,
        'page_range': list(paginator.get_elided_page_range(page.number, on_each_side=1, on_ends=1)),
        'query': params.urlencode(),
    }