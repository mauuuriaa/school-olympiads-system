from django.db import models
from students.models import Student
from core.models import Subject

class Olympiad(models.Model):
    name = models.CharField('Название олимпиады', max_length=200, unique=True)
    def __str__(self): return self.name
    class Meta: verbose_name = 'олимпиада'; verbose_name_plural = 'олимпиады'; ordering = ['name']

class Mentor(models.Model):
    surname = models.CharField('Фамилия', max_length=80)
    first_name = models.CharField('Имя', max_length=80)
    patronymic = models.CharField('Отчество', max_length=80, blank=True)
    def __str__(self): return f'{self.surname} {self.first_name} {self.patronymic}'.strip()
    class Meta: verbose_name = 'наставник'; verbose_name_plural = 'наставники'; ordering = ['surname','first_name']

class Result(models.Model):
    STATUS_CHOICES = [('Победитель','Победитель'), ('Призёр','Призёр'), ('Участник','Участник')]
    student = models.ForeignKey(Student, verbose_name='Обучающийся', on_delete=models.PROTECT, related_name='results')
    olympiad = models.ForeignKey(Olympiad, verbose_name='Олимпиада', on_delete=models.PROTECT, related_name='results')
    subject = models.ForeignKey(Subject, verbose_name='Предмет', null=True, blank=True, on_delete=models.PROTECT, related_name='results')
    stage = models.CharField('Этап', max_length=100, blank=True)
    academic_year = models.CharField('Учебный год', max_length=9)
    student_class = models.CharField('Класс обучения', max_length=10)
    olympiad_class = models.CharField('Класс олимпиады', max_length=10)
    score = models.DecimalField('Баллы', max_digits=7, decimal_places=2, null=True, blank=True)
    status = models.CharField('Статус результата', max_length=30, choices=STATUS_CHOICES)
    mentor = models.ForeignKey(Mentor, verbose_name='Наставник', null=True, blank=True, on_delete=models.SET_NULL, related_name='results')
    created_at = models.DateTimeField('Дата внесения', auto_now_add=True)
    class Meta:
        verbose_name = 'результат'; verbose_name_plural = 'результаты'; ordering = ['student__surname','student__first_name']
        constraints = [models.UniqueConstraint(fields=['student','subject','olympiad','stage','academic_year'], name='unique_student_subject_olympiad_stage_year', nulls_distinct=False)]
    def __str__(self): return f'{self.student} — {self.olympiad} ({self.academic_year})'


def results_for_user(user):
    """Результаты, доступные пользователю: заместителю директора все, руководителю кафедры только по предметам его кафедры."""
    qs = Result.objects.select_related('student', 'olympiad', 'subject', 'subject__department', 'mentor')
    profile = getattr(user, 'profile', None)
    if profile and profile.role == 'head':
        if not profile.department_id:
            return qs.none()
        return qs.filter(subject__department_id=profile.department_id)
    return qs