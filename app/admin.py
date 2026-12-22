from django.contrib import admin

from .models import Order, Wallet

admin.site.register(Wallet)
admin.site.register(Order)
