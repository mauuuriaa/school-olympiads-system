from django.contrib import admin
from .models import Student
@admin.register(Student)
class StudentAdmin(admin.ModelAdmin):
    list_display = ('surname','first_name','patronymic','school_class','status')
    search_fields = ('surname','first_name','patronymic')
    list_filter = ('school_class','status')
