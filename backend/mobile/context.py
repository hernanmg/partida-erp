def mobile_context(request):
    from .permissions import route_allowed
    from django.urls import reverse
    user=request.user
    tabs=[]
    if user.is_authenticated:
        if user.has_perm('mobile.view_management'):tabs.append({'label':'Panel','icon':'grid','url':reverse('dashboard_v1')})
        if user.has_perm('mobile.view_receiptenvelope') or user.has_perm('mobile.receive_receipt'):tabs.append({'label':'Bandeja','icon':'inbox','url':reverse('inbox_list_v1')})
        if user.has_perm('mobile.receive_receipt'):tabs.append({'label':'Recibir','icon':'scan','url':reverse('receive_v13')})
        if user.has_perm('mobile.view_treasury'):tabs.append({'label':'Tesorería','icon':'wallet','url':reverse('treasury_v1')})
    blocked=[]
    if user.is_authenticated:
        from .permissions import READ_ROUTES
        from django.urls import NoReverseMatch
        for route,permission in READ_ROUTES.items():
            if not user.has_perm(permission):
                try:blocked.append(reverse(route))
                except NoReverseMatch:pass
    return {'blocked_paths':blocked,'mobile_tabs':tabs,'mobile_role':user.first_name if user.is_authenticated and user.first_name else 'Usuario autorizado','can_receive':user.is_authenticated and user.has_perm('mobile.receive_receipt'),'can_approve':user.is_authenticated and user.has_perm('mobile.approve_receipt')}
