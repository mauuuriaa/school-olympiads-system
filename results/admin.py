from django.contrib import admin
from .models import Olympiad, Mentor, Result
admin.site.register(Olympiad)
admin.site.register(Mentor)
@admin.register(Result)
class ResultAdmin(admin.ModelAdmin):
    list_display=('student','olympiad','subject','academic_year','stage','status','score')
    list_filter=('academic_year','status','subject','stage')
    search_fields=('student__surname','student__first_name','olympiad__name')
