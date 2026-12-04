from django.contrib import admin
from .models import Department, Subject, UserProfile
admin.site.register(Department)
admin.site.register(Subject)


@admin.register(UserProfile)
class UserProfileAdmin(admin.ModelAdmin):
    list_display = ('user', 'full_name', 'role', 'department')
