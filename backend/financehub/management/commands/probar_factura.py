from django.core.management.base import BaseCommand, CommandError
from pathlib import Path
from financehub.arca_reader_v2 import analyze_arca_pdf


class Command(BaseCommand):
    help = "Prueba el motor ARCA v2 con un PDF local."

    def add_arguments(self, parser):
        parser.add_argument("pdf_path")

    def handle(self, *args, **options):
        path = Path(options["pdf_path"])
        if not path.exists():
            raise CommandError(f"No existe: {path}")
        result = analyze_arca_pdf(path)
        for key, value in result.items():
            if key != "raw_text":
                self.stdout.write(f"{key}: {value}")
