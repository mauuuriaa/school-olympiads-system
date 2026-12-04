from django.urls import path
from . import views

urlpatterns = [
    path('', views.account_list, name='account_list'),
    path('new/', views.account_create, name='account_create'),
    path('<int:pk>/disable/', views.account_disable, name='account_disable'),
    path('set-password/<uidb64>/<token>/', views.PasswordSetView.as_view(), name='password_set'),
]
