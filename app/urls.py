from django.urls import path

from . import views

urlpatterns = [
    path('', views.orders, name='orders'),
    path('orders_executed', views.orders_executed, name='orders_executed'),
    path('order/new/', views.order_new, name='order_new'),
    path('order/<int:pk>/cancel/', views.order_cancel, name='order_cancel'),
    path('wallet', views.wallet, name='wallet'),
    path('wallet/new/', views.wallet_new, name='wallet_new'),
    path('tutorial', views.tutorial, name='tutorial'),
    path('register/', views.register, name='register'),
    path('profit_or_loss', views.profit_or_loss, name='profit_or_loss'),
]
