from django.contrib import admin
from .models import Account, JournalEntry, JournalLine

@admin.register(Account)
class AccountAdmin(admin.ModelAdmin):
    list_display = ("code", "name", "account_type", "imputable", "active")
    list_filter = ("account_type", "active")
    search_fields = ("code", "name")

class JournalLineInline(admin.TabularInline):
    model = JournalLine
    extra = 2

@admin.register(JournalEntry)
class JournalEntryAdmin(admin.ModelAdmin):
    list_display = ("number", "date", "description", "posted")
    inlines = [JournalLineInline]
