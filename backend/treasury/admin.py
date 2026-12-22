from django.contrib import admin
from .models import FinancialAccount, TreasuryMovement
admin.site.register(FinancialAccount)
admin.site.register(TreasuryMovement)
