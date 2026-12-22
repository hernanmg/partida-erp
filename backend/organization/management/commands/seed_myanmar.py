from django.core.management.base import BaseCommand
from organization.models import Company,BusinessUnit,CostCenter
class Command(BaseCommand):
 def handle(self,*args,**opts):
  c,_=Company.objects.get_or_create(cuit="30-71877256-3",defaults={"legal_name":"Myanmar SAS"})
  units=[("BIR","Birmania","Marca propia de ropa de moda"),("IAU","IA Uniformes","Ropa para empresas"),("IAS","IA Sports","Ropa deportiva")]
  for code,name,desc in units:
   u,_=BusinessUnit.objects.get_or_create(code=code,defaults={"company":c,"name":name,"description":desc})
   for suf,n in [("ADM","Administración"),("COM","Comercial"),("PROD","Producción"),("DIS","Diseño"),("LOG","Logística"),("MKT","Marketing")]:
    CostCenter.objects.get_or_create(code=f"{code}-{suf}",defaults={"business_unit":u,"name":n})
  self.stdout.write(self.style.SUCCESS("Myanmar SAS y sus unidades fueron creadas."))
