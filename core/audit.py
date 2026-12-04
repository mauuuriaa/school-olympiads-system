import logging

logger = logging.getLogger('security')


def log_event(request, event, **details):
    """Короткая запись о важном действии (кто, что, с каким результатом). Пока уходит в журнал сервера;
    отдельный журнал событий в базе из ТЗ — следующий шаг."""
    user = getattr(request, 'user', None)
    who = user.get_username() if user is not None and user.is_authenticated else '-'
    logger.info('%s | user=%s | %s', event, who, ' '.join(f'{k}={v}' for k, v in details.items()))
