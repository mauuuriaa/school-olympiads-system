from django.db import models

class Student(models.Model):
    STUDIES = 'studies'; GRADUATE = 'graduate'; LEFT = 'left'
    STATUS_CHOICES = [(STUDIES, 'Учится'), (GRADUATE, 'Выпускник'), (LEFT, 'Выбыл')]
    surname = models.CharField('Фамилия', max_length=80)
    first_name = models.CharField('Имя', max_length=80)
    patronymic = models.CharField('Отчество', max_length=80, blank=True)
    school_class = models.CharField('Класс', max_length=10, help_text='Например: 9 А')
    status = models.CharField('Статус', max_length=12, choices=STATUS_CHOICES, default=STUDIES)
    created_at = models.DateTimeField('Дата добавления', auto_now_add=True)
    class Meta:
        verbose_name = 'обучающийся'; verbose_name_plural = 'обучающиеся'
        ordering = ['surname', 'first_name', 'patronymic']
    def __str__(self):
        fio = f'{self.surname} {self.first_name} {self.patronymic}'.strip()
        return f'{fio} ({self.school_class})'
    @property
    def full_name(self): return f'{self.surname} {self.first_name} {self.patronymic}'.strip()
  


