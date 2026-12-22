"""Render, never apply, a deny-by-default private network policy for this exact node."""
import ipaddress
from .config import ConfigurationError

def render_policy(config,status):
    node=status.get('Self',{})
    if status.get('BackendState')!='Running' or node.get('DNSName','').rstrip('.')!=config.host:raise ConfigurationError('La identidad de esta laptop no coincide con el acceso privado autorizado.')
    if node.get('Tags'):raise ConfigurationError('La laptop debe conservar su identidad personal para usar el mismo acceso HTTPS. No se habilitará con una identidad de dispositivo etiquetado.')
    hosts={}
    for value in node.get('TailscaleIPs',[]):
        try:address=ipaddress.ip_address(value)
        except ValueError as exc:raise ConfigurationError('La dirección de la laptop no es válida.') from exc
        network=ipaddress.ip_network('100.64.0.0/10') if address.version==4 else ipaddress.ip_network('fd7a:115c:a1e0::/48')
        if address not in network:raise ConfigurationError('La dirección no pertenece a la red privada esperada.')
        hosts['erp-demo-v'+str(address.version)]=str(address)
    if not hosts:raise ConfigurationError('La laptop todavía no tiene una dirección privada verificable.')
    emails=sorted(config.members)
    return {'groups':{'group:erp-iphone':emails},'hosts':hosts,'grants':[{'src':['group:erp-iphone'],'dst':list(hosts),'ip':['tcp:443']}],
            'tests':[{'src':email,'accept':[host+':443' for host in hosts],'deny':[host+':'+str(port) for host in hosts for port in (5432,55432,55433,55435,18010,18011,18016,18013,18018,18019)]} for email in emails]}
