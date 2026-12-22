import os
import sys
from pathlib import Path
root = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(root), str(root / 'iphone_runtime/python')]
os.environ['DJANGO_SETTINGS_MODULE'] = 'ia_erp.settings'
from django.core.management import execute_from_command_line
execute_from_command_line(sys.argv)
