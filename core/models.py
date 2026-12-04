from django.conf import settings
from django.db import models

class Department(models.Model):
    name = models.CharField('Название кафедры', max_length=150, unique=True)
    def __str__(self): return self.name
    class Meta: verbose_name = 'кафедра'; verbose_name_plural = 'кафедры'; ordering = ['name']

class Subject(models.Model):
    name = models.CharField('Название предмета', max_length=120, unique=True)
    department = models.ForeignKey(Department, verbose_name='Кафедра', on_delete=models.PROTECT, related_name='subjects')
    def __str__(self): return self.name
    class Meta: verbose_name = 'предмет'; verbose_name_plural = 'предметы'; ordering = ['name']

class UserProfile(models.Model):
    DEPUTY = 'deputy'
    HEAD = 'head'
    ROLE_CHOICES = [(DEPUTY, 'Заместитель директора'), (HEAD, 'Руководитель кафедры')]
    user = models.OneToOneField(settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name='profile')
    role = models.CharField('Роль', max_length=10, choices=ROLE_CHOICES, default=HEAD)
    department = models.ForeignKey(Department, verbose_name='Кафедра', null=True, blank=True, on_delete=models.PROTECT)
    full_name = models.CharField('ФИО', max_length=200, blank=True)
    def __str__(self): return f'{self.user.username} — {self.get_role_display()}'
    @property
    def display_name(self): return self.full_name or self.user.username
    class Meta: verbose_name = 'профиль пользователя'; verbose_name_plural = 'профили пользователей'
