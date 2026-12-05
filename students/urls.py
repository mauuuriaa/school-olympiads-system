from django.urls import path
from . import views
urlpatterns = [
    path('', views.student_list, name='student_list'),
    path('add/', views.student_create, name='student_create'),
    path('import/', views.student_import, name='student_import'),
    path('import/columns/', views.student_import_mapping, name='student_import_mapping'),
    path('import/check/', views.student_import_preview, name='student_import_preview'),
    path('import/apply/', views.student_import_apply, name='student_import_apply'),
    path('import/done/', views.student_import_done, name='student_import_done'),
    path('import/cancel/', views.student_import_cancel, name='student_import_cancel'),
    path('<int:pk>/edit/', views.student_update, name='student_update'),
    path('<int:pk>/delete/', views.student_delete, name='student_delete'),
]
