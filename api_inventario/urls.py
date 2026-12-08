from django.urls import path
from . import views

urlpatterns = [
    path('traer_usuarios/', views.traer_usuarios, name='traer_usuarios'),
    path('iniciar_sesion/', views.iniciar_sesion, name='iniciar_sesion'),
    path('listar_productos/', views.listar_productos, name='listar_productos'),
    path('productos_por_tipo/', views.productos_por_tipo, name='productos_por_tipo'),
    path('crear_venta/', views.crear_venta, name='crear_venta'),

    path('traer_categorias/', views.traer_categorias, name='traer_categorias'),
    path('crear_producto/', views.crear_producto, name='crear_producto'),
    path('totales_vendidos_por_dia/', views.totales_vendidos_por_dia, name='totales_vendidos_por_dia'),
    path('editar_producto/', views.editar_producto, name='editar_producto'),

    #Mantener vivo el servidor
    path('estoy_vivo/', views.estoy_vivo, name='estoy_vivo'),

    #Venta libre + lectura de nota por foto
    path('crear_venta_libre/', views.crear_venta_libre, name='crear_venta_libre'),
    path('editar_venta_libre/', views.editar_venta_libre, name='editar_venta_libre'),
    path('guardar_correccion/', views.guardar_correccion, name='guardar_correccion'),
    path('leer_nota/', views.leer_nota, name='leer_nota'),

    #Asociación de ventas libres a productos (aprendizaje)
    path('pendientes/', views.listar_pendientes, name='listar_pendientes'),
    path('asociar_pendiente/', views.asociar_pendiente, name='asociar_pendiente'),
    path('asociaciones/', views.listar_asociaciones, name='listar_asociaciones'),

    #Contador informativo del free tier de Gemini
    path('uso_gemini/', views.uso_gemini, name='uso_gemini'),

    #Estadísticas de gerencia (serie por mes/semana/dia, todos los puestos)
    path('resumen_gerencia/', views.resumen_gerencia, name='resumen_gerencia'),

    #Préstamos: notas pendientes de pago (globales, por día de Chile)
    path('crear_prestamo/', views.crear_prestamo, name='crear_prestamo'),
    path('prestamos_pendientes/', views.prestamos_pendientes, name='prestamos_pendientes'),
    path('pagar_prestamos/', views.pagar_prestamos, name='pagar_prestamos'),

]