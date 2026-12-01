from django.urls import path
from . import views
urlpatterns=[path('',views.report_builder,name='report_builder'),path('excel/',views.report_excel,name='report_excel')]
