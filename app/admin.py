from django.contrib import admin

from .models import AccessAlert, Order, Trade, Wallet


@admin.register(Order)
class OrderAdmin(admin.ModelAdmin):
    list_display = ('profile', 'choice', 'crypto', 'quantity', 'filled', 'price', 'status', 'datetime')
    list_filter = ('status', 'choice', 'crypto')
    readonly_fields = ('filled',)


@admin.register(Trade)
class TradeAdmin(admin.ModelAdmin):
    list_display = ('crypto', 'quantity', 'price', 'total', 'datetime')
    list_filter = ('crypto',)

    # The history is written by the matching engine only.
    def has_add_permission(self, request):
        return False

    def has_change_permission(self, request, obj=None):
        return False


admin.site.register(Wallet)


@admin.register(AccessAlert)
class AccessAlertAdmin(admin.ModelAdmin):
    list_display = ('created_at', 'username', 'ip', 'seen')
    search_fields = ('username', 'ip')

    def has_add_permission(self, request):
        return False

    def has_change_permission(self, request, obj=None):
        return False
