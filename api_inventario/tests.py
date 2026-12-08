from datetime import datetime, timedelta, timezone
from unittest.mock import patch

from django.apps import apps
from django.conf import settings
from django.core.exceptions import ImproperlyConfigured
from django.db import connection
from django.test import TestCase
from django.test.utils import CaptureQueriesContext
from django.urls import reverse

from .models import AsociacionProducto, Dueno, PendienteProducto, Prestamo, Productos, Tipo, Ventas, VentasLibres

# Con los settings normales el runner crearía test_<db> en el servidor de producción.
if settings.DATABASES['default']['ENGINE'] != 'django.db.backends.sqlite3':
    raise ImproperlyConfigured(
        'Pruebas solo sobre SQLite: python manage.py test --settings=inventario.settings_test'
    )

FECHA = '2026-11-17'
MOMENTO = datetime(2026, 11, 17, 12, 0, tzinfo=timezone.utc)
ROPA, PAQUETERIA, UTILES = 1, 2, 3
MIREYA = 1


def setUpModule():
    """Los modelos son managed=False: el runner no crea sus tablas."""
    with connection.schema_editor() as editor:
        for modelo in apps.get_app_config('api_inventario').get_models():
            editor.create_model(modelo)


class ResumenGerenciaPorTipoTests(TestCase):
    @classmethod
    def setUpTestData(cls):
        for tip_id, nombre in ((ROPA, 'Ropa'), (PAQUETERIA, 'Paqueteria'), (UTILES, 'Utiles escolares')):
            Tipo.objects.create(tip_id=tip_id, tip_nombre=nombre)
        Dueno.objects.create(due_id=MIREYA, due_nombre='Mireya')
        cls.polera = cls._producto('Polera', 9999, ROPA)
        cls.cinta = cls._producto('Cinta', 8888, PAQUETERIA)
        cls.sin_tipo = cls._producto('Varios', 7777, None)

    @staticmethod
    def _producto(nombre, precio, tipo, dueno=MIREYA):
        return Productos.objects.create(pro_nombre=nombre, pro_precio=precio, pro_tipo_id=tipo, pro_dueno_id=dueno)

    def _libre(self, nombre, valor, puesto=1, momento=MOMENTO):
        return VentasLibres.objects.create(
            vl_nombre=nombre, vl_valor=valor, vl_fecha_registro=momento, vl_puesto=puesto,
        )

    def _venta_antigua(self, producto, cantidad=1):
        return Ventas.objects.create(
            ven_fecha_registro=MOMENTO, ven_productos=f'{producto.pro_id}_{cantidad}', ven_puesto=1,
        )

    def _asociar(self, texto, producto):
        return AsociacionProducto.objects.create(ap_texto=texto, ap_producto=producto, ap_fecha=MOMENTO)

    def _resumen(self, nivel='dia'):
        respuesta = self.client.get(reverse('resumen_gerencia'), {'nivel': nivel, 'fecha': FECHA})
        self.assertEqual(respuesta.status_code, 200)
        return respuesta.json()

    def test_libre_asociada_suma_vl_valor_y_no_pro_precio(self):
        self._asociar('polera', self.polera)
        self._libre('polera', 1500)

        self.assertEqual(self._resumen()['por_tipo'], {'Ropa': 1500})

    def test_libre_sin_asociacion_ni_producto_va_a_sin_tipo(self):
        self._libre('cosa desconocida', 1200)

        resumen = self._resumen()

        self.assertEqual(resumen['por_tipo'], {'Sin tipo': 1200})
        self.assertEqual(resumen['total'], 1200)

    def test_nombre_con_mayusculas_acentos_y_espacios_resuelve(self):
        self._asociar('polera nino', self.polera)
        self._libre('  POLERA   Niño ', 2000)

        self.assertEqual(self._resumen()['por_tipo'], {'Ropa': 2000})

    def test_producto_asociado_sin_tipo_va_a_sin_tipo(self):
        self._asociar('varios', self.sin_tipo)
        self._libre('varios', 700)

        resumen = self._resumen()

        self.assertEqual(resumen['por_tipo'], {'Sin tipo': 700})
        self.assertEqual(resumen['total'], 700)

    def test_varias_libres_acumulan_separadas_por_tipo(self):
        self._asociar('polera', self.polera)
        self._asociar('cinta', self.cinta)
        self._libre('polera', 1000)
        self._libre('Polera', 500, puesto=2)
        self._libre('cinta', 300)

        self.assertEqual(self._resumen()['por_tipo'], {'Ropa': 1500, 'Paqueteria': 300})

    def test_venta_antigua_y_libre_acumulan_en_el_mismo_tipo(self):
        self._venta_antigua(self.polera)
        self._asociar('polera', self.polera)
        self._libre('polera', 1500)

        self.assertEqual(self._resumen()['por_tipo'], {'Ropa': 9999 + 1500})

    def test_asociar_pendiente_incluye_ventas_pasadas_sin_cambiar_totales(self):
        self._libre('Polera Niño', 1500)
        self._libre('sin asociar', 400, puesto=2)
        antes = self._resumen()
        self.assertEqual(antes['por_tipo'], {'Sin tipo': 1900})

        respuesta = self.client.post(
            reverse('asociar_pendiente'),
            {'texto': 'Polera Niño', 'producto_id': self.polera.pro_id},
            content_type='application/json',
        )
        self.assertEqual(respuesta.status_code, 200)

        despues = self._resumen()
        self.assertEqual(despues['por_tipo'], {'Ropa': 1500, 'Sin tipo': 400})
        for campo in ('total', 'serie', 'por_dueno', 'por_puesto', 'ventas_count'):
            self.assertEqual(despues[campo], antes[campo], campo)

    def test_numero_de_queries_no_crece_con_la_cantidad_de_libres(self):
        self._asociar('texto 0', self.polera)
        self._libre('texto 0', 100)
        with CaptureQueriesContext(connection) as con_una_libre:
            self._resumen()

        for indice in range(1, 30):
            self._asociar(f'texto {indice}', self.cinta)
            self._libre(f'texto {indice}', 100)
        with CaptureQueriesContext(connection) as con_treinta_libres:
            resumen = self._resumen()

        self.assertEqual(len(con_treinta_libres), len(con_una_libre))
        self.assertEqual(resumen['por_tipo'], {'Ropa': 100, 'Paqueteria': 2900})

    def test_ejemplo_del_usuario_romy_y_parche_curita(self):
        self._producto('Parche Curita', 300, PAQUETERIA)
        self._libre('romy', 2000)
        self._libre('parche curita', 1500)

        resumen = self._resumen()

        self.assertEqual(resumen['por_tipo'], {'Paqueteria': 1500, 'Sin tipo': 2000})
        self.assertEqual(resumen['total'], 3500)

    def test_nombre_de_producto_con_acentos_resuelve_sin_asociacion(self):
        self._producto('Cuadérno  Grande', 100, UTILES)
        self._libre('CUADERNO grande', 900)

        self.assertEqual(self._resumen()['por_tipo'], {'Utiles escolares': 900})

    def test_asociacion_tiene_prioridad_sobre_nombre_de_producto(self):
        self._asociar('cinta', self.polera)
        self._libre('cinta', 600)

        self.assertEqual(self._resumen()['por_tipo'], {'Ropa': 600})

    def test_asociacion_sin_tipo_cae_a_busqueda_por_nombre(self):
        self._asociar('cinta', self.sin_tipo)
        self._libre('cinta', 600)

        self.assertEqual(self._resumen()['por_tipo'], {'Paqueteria': 600})

    def test_nombre_ambiguo_entre_tipos_va_a_sin_tipo(self):
        self._producto('Lapiz', 100, ROPA)
        self._producto('LÁPIZ', 200, UTILES)
        self._libre('lapiz', 800)

        self.assertEqual(self._resumen()['por_tipo'], {'Sin tipo': 800})

    def test_duplicado_sin_tipo_no_anula_el_tipo_conocido(self):
        self._producto('CINTA', 200, None)
        self._libre('cinta', 1500)

        self.assertEqual(self._resumen()['por_tipo'], {'Paqueteria': 1500})

    def test_duplicado_con_tipo_fuera_del_catalogo_no_anula_el_tipo_conocido(self):
        Tipo.objects.create(tip_id=99, tip_nombre='Otro')
        self._producto('CINTA', 200, 99)
        self._libre('cinta', 1500)

        self.assertEqual(self._resumen()['por_tipo'], {'Paqueteria': 1500})

    def test_nombre_repetido_con_el_mismo_tipo_no_es_ambiguo(self):
        self._producto('Lapiz', 100, UTILES)
        self._producto('LÁPIZ', 200, UTILES)
        self._libre('lapiz', 800)

        self.assertEqual(self._resumen()['por_tipo'], {'Utiles escolares': 800})

    def test_producto_encontrado_por_nombre_sin_tipo_va_a_sin_tipo(self):
        self._libre('varios', 700)

        self.assertEqual(self._resumen()['por_tipo'], {'Sin tipo': 700})

    def test_libre_de_puesto_sin_dueno_no_descuadra(self):
        self._libre('polera', 1000)
        self._libre('polera', 5000, puesto=3)

        resumen = self._resumen()

        self.assertEqual(resumen['por_tipo'], {'Ropa': 1000})
        self.assertEqual(resumen['total'], 1000)
        self.assertEqual(resumen['por_puesto'], {'1': 1000, '3': 5000})

    def test_ventas_antiguas_con_tipo_sin_tipo_y_sin_dueno(self):
        self._venta_antigua(self.polera)
        self._venta_antigua(self.sin_tipo)
        self._venta_antigua(self._producto('Sin dueno', 4000, ROPA, dueno=None))

        resumen = self._resumen()

        self.assertEqual(resumen['por_tipo'], {'Ropa': 9999, 'Sin tipo': 7777})
        self.assertEqual(resumen['total'], 9999 + 7777)

    def test_por_tipo_respeta_el_orden_y_omite_montos_en_cero(self):
        self._producto('Cuaderno', 100, UTILES)
        self._libre('romy', 10)
        self._libre('cuaderno', 20)
        self._libre('cinta', 30)
        self._libre('polera', 40)

        self.assertEqual(
            list(self._resumen()['por_tipo'].items()),
            [('Ropa', 40), ('Paqueteria', 30), ('Utiles escolares', 20), ('Sin tipo', 10)],
        )

    def test_libre_con_valor_cero_no_crea_clave(self):
        self._libre('romy', 0)

        self.assertEqual(self._resumen()['por_tipo'], {})

    def test_suma_de_tipos_es_igual_al_total_en_cada_nivel(self):
        self._venta_antigua(self.polera, cantidad=2)
        self._venta_antigua(self.sin_tipo)
        self._venta_antigua(self._producto('Sin dueno', 4000, ROPA, dueno=None))
        self._libre('romy', 2000)
        self._libre('cinta', 1500, puesto=2)
        self._libre('polera', 5000, puesto=3)
        self._libre('polera', 700, momento=datetime(2026, 11, 18, 12, 0, tzinfo=timezone.utc))
        self._libre('cinta', 300, momento=datetime(2026, 11, 2, 12, 0, tzinfo=timezone.utc))

        base_dia = 2 * 9999 + 7777 + 2000 + 1500
        for nivel, esperado in (('dia', base_dia), ('semana', base_dia + 700), ('mes', base_dia + 1000)):
            with self.subTest(nivel=nivel):
                resumen = self._resumen(nivel)
                self.assertEqual(resumen['total'], esperado)
                self.assertEqual(sum(resumen['por_tipo'].values()), resumen['total'])

    def test_una_sola_query_de_productos_sin_importar_la_cantidad_de_ventas(self):
        self._producto('nombre 0', 100, ROPA)
        self._libre('nombre 0', 100)
        self._venta_antigua(self.polera)
        with CaptureQueriesContext(connection) as con_una_libre:
            self._resumen()

        for indice in range(1, 30):
            self._producto(f'nombre {indice}', 100, PAQUETERIA)
            self._libre(f'nombre {indice}', 100)
            self._venta_antigua(self.cinta)
        with CaptureQueriesContext(connection) as con_treinta_libres:
            self._resumen()

        consultas_de_productos = [q for q in con_treinta_libres if 'FROM "productos"' in q['sql']]
        self.assertEqual(len(consultas_de_productos), 1)
        self.assertEqual(len(con_treinta_libres), len(con_una_libre))


class MetodoPagoCrearVentaLibreTests(TestCase):
    ITEMS = [{'nombre': 'gasa', 'valor': 500}, {'nombre': 'curita', 'valor': 1000}]

    def _crear(self, **extra):
        return self.client.post(
            reverse('crear_venta_libre'), {'puesto': 1, 'items': self.ITEMS, **extra}, content_type='application/json',
        )

    def _metodos_guardados(self):
        return list(VentasLibres.objects.values_list('vl_metodo_pago', flat=True))

    def test_cada_metodo_se_guarda_en_todas_las_filas(self):
        for metodo in ('efectivo', 'tarjeta', 'transferencia'):
            with self.subTest(metodo=metodo):
                VentasLibres.objects.all().delete()

                respuesta = self._crear(metodo_pago=metodo)

                self.assertEqual(respuesta.status_code, 200)
                self.assertEqual(self._metodos_guardados(), [metodo, metodo])

    def test_sin_metodo_de_pago_guarda_efectivo(self):
        self.assertEqual(self._crear().status_code, 200)

        self.assertEqual(self._metodos_guardados(), ['efectivo', 'efectivo'])

    def test_metodo_invalido_responde_400_sin_guardar_nada(self):
        for invalido in ('cheque', 'Tarjeta', '', 1, True, None, ['tarjeta'], {'metodo': 'tarjeta'}):
            with self.subTest(invalido=invalido):
                respuesta = self._crear(metodo_pago=invalido)

                self.assertEqual(respuesta.status_code, 400)
                self.assertEqual(respuesta.json()['codigo'], 'PAYLOAD_INVALIDO')
                self.assertEqual(VentasLibres.objects.count(), 0)
                self.assertEqual(PendienteProducto.objects.count(), 0)

    def test_respuesta_no_cambia_al_enviar_metodo(self):
        self.assertEqual(self._crear(metodo_pago='tarjeta').json(), {
            'message': 'Ventas libres creadas',
            'ventas_creadas': 2,
            'asociaciones': {'auto': 0, 'pendientes': 2},
        })


class ResumenGerenciaMetodoPagoTests(TestCase):
    @classmethod
    def setUpTestData(cls):
        Tipo.objects.create(tip_id=ROPA, tip_nombre='Ropa')
        Dueno.objects.create(due_id=MIREYA, due_nombre='Mireya')
        cls.con_dueno = Productos.objects.create(
            pro_nombre='Polera', pro_precio=9999, pro_tipo_id=ROPA, pro_dueno_id=MIREYA,
        )
        cls.sin_dueno = Productos.objects.create(pro_nombre='Huerfano', pro_precio=4000, pro_tipo_id=ROPA)

    def _libre(self, valor, metodo='efectivo', puesto=1, momento=MOMENTO):
        return VentasLibres.objects.create(
            vl_nombre='romy', vl_valor=valor, vl_fecha_registro=momento, vl_puesto=puesto, vl_metodo_pago=metodo,
        )

    def _venta_antigua(self, producto):
        return Ventas.objects.create(ven_fecha_registro=MOMENTO, ven_productos=f'{producto.pro_id}_1', ven_puesto=1)

    def _resumen(self, nivel='dia'):
        respuesta = self.client.get(reverse('resumen_gerencia'), {'nivel': nivel, 'fecha': FECHA})
        self.assertEqual(respuesta.status_code, 200)
        return respuesta.json()

    def test_sin_ventas_llegan_las_tres_claves_en_cero(self):
        self.assertEqual(self._resumen()['por_metodo_pago'], {'efectivo': 0, 'tarjeta': 0, 'transferencia': 0})

    def test_metodo_sin_ventas_llega_en_cero(self):
        self._libre(1500, 'tarjeta')

        self.assertEqual(self._resumen()['por_metodo_pago'], {'efectivo': 0, 'tarjeta': 1500, 'transferencia': 0})

    def test_suma_vl_valor_por_metodo(self):
        self._libre(100, 'efectivo')
        self._libre(200, 'tarjeta')
        self._libre(300, 'tarjeta', puesto=2)
        self._libre(400, 'transferencia')

        self.assertEqual(self._resumen()['por_metodo_pago'], {'efectivo': 100, 'tarjeta': 500, 'transferencia': 400})

    def test_venta_antigua_cuenta_como_efectivo(self):
        self._venta_antigua(self.con_dueno)

        self.assertEqual(self._resumen()['por_metodo_pago'], {'efectivo': 9999, 'tarjeta': 0, 'transferencia': 0})

    def test_montos_sin_dueno_no_cuentan(self):
        self._venta_antigua(self.sin_dueno)
        self._libre(5000, 'tarjeta', puesto=3)

        resumen = self._resumen()

        self.assertEqual(resumen['por_metodo_pago'], {'efectivo': 0, 'tarjeta': 0, 'transferencia': 0})
        self.assertEqual(resumen['total'], 0)

    def test_suma_de_metodos_es_igual_al_total_en_cada_nivel(self):
        self._venta_antigua(self.con_dueno)
        self._venta_antigua(self.sin_dueno)
        self._libre(2000, 'efectivo')
        self._libre(1500, 'tarjeta', puesto=2)
        self._libre(5000, 'transferencia', puesto=3)
        self._libre(700, 'transferencia', momento=datetime(2026, 11, 18, 12, 0, tzinfo=timezone.utc))
        self._libre(300, 'tarjeta', momento=datetime(2026, 11, 2, 12, 0, tzinfo=timezone.utc))

        base_dia = 9999 + 2000 + 1500
        for nivel, esperado in (('dia', base_dia), ('semana', base_dia + 700), ('mes', base_dia + 1000)):
            with self.subTest(nivel=nivel):
                resumen = self._resumen(nivel)
                self.assertEqual(resumen['total'], esperado)
                self.assertEqual(sum(resumen['por_metodo_pago'].values()), resumen['total'])
                self.assertEqual(sum(resumen['por_tipo'].values()), resumen['total'])

    def test_numero_de_queries_no_crece_con_la_cantidad_de_ventas(self):
        self._libre(100, 'tarjeta')
        with CaptureQueriesContext(connection) as con_una_venta:
            self._resumen()

        for _ in range(30):
            self._libre(100, 'transferencia')
        with CaptureQueriesContext(connection) as con_treinta_ventas:
            self._resumen()

        self.assertEqual(len(con_treinta_ventas), len(con_una_venta))


class TotalesPorDiaTipoYMetodoPagoTests(TestCase):
    @classmethod
    def setUpTestData(cls):
        for tip_id, nombre in ((ROPA, 'Ropa'), (PAQUETERIA, 'Paqueteria'), (UTILES, 'Utiles escolares')):
            Tipo.objects.create(tip_id=tip_id, tip_nombre=nombre)
        Dueno.objects.create(due_id=MIREYA, due_nombre='Mireya')
        cls.polera = cls._producto('Polera', 1000, ROPA)
        cls.cinta = cls._producto('Cinta', 500, PAQUETERIA)
        cls.varios = cls._producto('Varios', 300, None)

    @staticmethod
    def _producto(nombre, precio, tipo):
        return Productos.objects.create(pro_nombre=nombre, pro_precio=precio, pro_tipo_id=tipo, pro_dueno_id=MIREYA)

    def _libre(self, nombre, valor=100, metodo='efectivo', puesto=1):
        return VentasLibres.objects.create(
            vl_nombre=nombre, vl_valor=valor, vl_fecha_registro=MOMENTO, vl_puesto=puesto, vl_metodo_pago=metodo,
        )

    def _venta(self, producto, cantidad=1, puesto=1, monto=None, productos=None):
        return Ventas.objects.create(
            ven_fecha_registro=MOMENTO, ven_productos=productos or f'{producto.pro_id}_{cantidad}',
            ven_monto_total=producto.pro_precio * cantidad if monto is None else monto, ven_puesto=puesto,
        )

    def _asociar(self, texto, producto):
        return AsociacionProducto.objects.create(ap_texto=texto, ap_producto=producto, ap_fecha=MOMENTO)

    def _totales(self, **filtros):
        respuesta = self.client.get(reverse('totales_vendidos_por_dia'), {'fecha': FECHA, **filtros})
        self.assertEqual(respuesta.status_code, 200)
        return respuesta.json()['respuesta']

    def _item(self, **filtros):
        productos = self._totales(**filtros)['productos']
        self.assertEqual(len(productos), 1)
        return productos[0]

    def test_libre_asociada_toma_el_tipo_de_la_asociacion(self):
        self._asociar('romy', self.polera)
        self._libre('Romy')

        self.assertEqual(self._item()['tipo'], 'Ropa')

    def test_asociacion_tiene_prioridad_sobre_el_nombre_exacto(self):
        self._asociar('cinta', self.polera)
        self._libre('cinta')

        self.assertEqual(self._item()['tipo'], 'Ropa')

    def test_libre_sin_asociacion_resuelve_por_nombre_exacto_normalizado(self):
        self._producto('Cuadérno  Grande', 100, UTILES)
        self._libre('  CUADERNO grande ')

        self.assertEqual(self._item()['tipo'], 'Utiles escolares')

    def test_libre_con_nombre_ambiguo_queda_sin_tipo(self):
        self._producto('Lapiz', 100, ROPA)
        self._producto('LÁPIZ', 200, UTILES)
        self._libre('lapiz')

        self.assertEqual(self._item()['tipo'], 'Sin tipo')

    def test_libre_sin_coincidencia_queda_sin_tipo(self):
        self._libre('cosa desconocida')

        self.assertEqual(self._item()['tipo'], 'Sin tipo')

    def test_libre_informa_su_metodo_de_pago(self):
        for metodo in ('efectivo', 'tarjeta', 'transferencia'):
            with self.subTest(metodo=metodo):
                VentasLibres.objects.all().delete()
                self._libre('romy', metodo=metodo)

                self.assertEqual(self._item()['metodo_pago'], metodo)

    def test_venta_de_tabla_ventas_informa_su_tipo_y_efectivo(self):
        for producto, tipo in ((self.polera, 'Ropa'), (self.cinta, 'Paqueteria'), (self.varios, 'Sin tipo')):
            with self.subTest(tipo=tipo):
                Ventas.objects.all().delete()
                self._venta(producto)

                item = self._item()

                self.assertEqual(item['tipo'], tipo)
                self.assertEqual(item['metodo_pago'], 'efectivo')

    def test_claves_existentes_del_item_no_cambian(self):
        self._venta(self.polera, cantidad=2)
        romy = self._libre('romy', 700, 'tarjeta')

        self.assertEqual(self._totales()['productos'], [
            {'cantidad': 2, 'producto': 'Polera', 'precio': 1000, 'precio_total': 2000,
             'tipo': 'Ropa', 'metodo_pago': 'efectivo', 'id_venta_libre': None},
            {'cantidad': 1, 'producto': 'romy', 'precio': 700, 'precio_total': 700,
             'tipo': 'Sin tipo', 'metodo_pago': 'tarjeta', 'id_venta_libre': romy.vl_id},
        ])

    def test_totales_no_cambian(self):
        self._venta(self.polera, cantidad=2)
        self._libre('polera', 700, 'tarjeta', puesto=1)
        self._libre('cinta', 400, 'transferencia', puesto=2)

        totales = self._totales()

        self.assertEqual(totales['total_vendido'], 3100)
        self.assertEqual(totales['vendido_mireya'], 2700)
        self.assertEqual(totales['vendido_ivan'], 400)
        self.assertEqual(totales['vendido_ropa'], 2000)
        self.assertEqual(totales['vendido_paqueteria'], 0)

    def test_filtro_por_puesto_se_mantiene(self):
        self._venta(self.polera, puesto=1)
        self._venta(self.cinta, puesto=2)
        self._libre('polera', 700, 'tarjeta', puesto=1)
        self._libre('cinta', 400, 'transferencia', puesto=2)

        totales = self._totales(puesto=2)

        self.assertEqual(totales['total_vendido'], 900)
        self.assertEqual(
            [(p['producto'], p['tipo'], p['metodo_pago']) for p in totales['productos']],
            [('Cinta', 'Paqueteria', 'efectivo'), ('cinta', 'Paqueteria', 'transferencia')],
        )

    def test_mismo_tipo_que_resumen_gerencia_para_las_mismas_ventas(self):
        self._producto('Lapiz', 100, ROPA)
        self._producto('LÁPIZ', 200, UTILES)
        self._producto('CINTA', 200, None)
        self._asociar('romy', self.polera)
        self._asociar('varios', self.varios)
        self._venta(self.polera)
        self._venta(self.varios)
        for indice, nombre in enumerate(('Romy', 'cinta', 'lapiz', 'varios', 'desconocido', 'POLERA'), start=1):
            self._libre(nombre, valor=10 ** indice)

        por_tipo = {}
        for item in self._totales()['productos']:
            por_tipo[item['tipo']] = por_tipo.get(item['tipo'], 0) + item['precio_total']
        resumen = self.client.get(reverse('resumen_gerencia'), {'nivel': 'dia', 'fecha': FECHA}).json()

        self.assertEqual(por_tipo, resumen['por_tipo'])

    def _assert_desgloses_suman_total(self, totales):
        self.assertEqual(sum(totales['por_tipo'].values()), totales['total_vendido'])
        self.assertEqual(sum(totales['por_metodo_pago'].values()), totales['total_vendido'])

    def test_dia_vacio_trae_todas_las_claves_en_cero(self):
        totales = self._totales()

        self.assertEqual(totales['por_metodo_pago'], {'efectivo': 0, 'tarjeta': 0, 'transferencia': 0})
        self.assertEqual(totales['por_tipo'], {'Ropa': 0, 'Paqueteria': 0, 'Utiles escolares': 0, 'Sin tipo': 0})

    def test_por_metodo_pago_suma_cada_metodo(self):
        self._libre('romy', 100, 'efectivo')
        self._libre('romy', 200, 'tarjeta')
        self._libre('romy', 300, 'tarjeta', puesto=2)
        self._libre('romy', 400, 'transferencia')

        totales = self._totales()

        self.assertEqual(totales['por_metodo_pago'], {'efectivo': 100, 'tarjeta': 500, 'transferencia': 400})
        self._assert_desgloses_suman_total(totales)

    def test_metodo_desconocido_acumula_en_efectivo_sin_fallar(self):
        self._libre('romy', 100, 'cheque')
        self._libre('romy', 200, 'tarjeta')

        totales = self._totales()

        self.assertEqual(totales['por_metodo_pago'], {'efectivo': 100, 'tarjeta': 200, 'transferencia': 0})
        self._assert_desgloses_suman_total(totales)

    def test_por_tipo_suma_los_cuatro_tipos(self):
        self._producto('Cuaderno', 100, UTILES)
        self._libre('polera', 10)
        self._libre('cinta', 20)
        self._libre('cuaderno', 30)
        self._libre('desconocido', 40)

        totales = self._totales()

        self.assertEqual(totales['por_tipo'], {'Ropa': 10, 'Paqueteria': 20, 'Utiles escolares': 30, 'Sin tipo': 40})
        self._assert_desgloses_suman_total(totales)

    def test_desgloses_respetan_el_filtro_por_puesto(self):
        self._venta(self.polera, puesto=1)
        self._venta(self.cinta, puesto=2)
        self._libre('polera', 700, 'tarjeta', puesto=1)
        self._libre('desconocido', 400, 'transferencia', puesto=2)

        totales = self._totales(puesto=2)

        self.assertEqual(totales['por_tipo'], {'Ropa': 0, 'Paqueteria': 500, 'Utiles escolares': 0, 'Sin tipo': 400})
        self.assertEqual(totales['por_metodo_pago'], {'efectivo': 500, 'tarjeta': 0, 'transferencia': 400})

    def test_venta_de_tabla_ventas_suma_a_su_tipo_y_a_efectivo(self):
        self._venta(self.polera, cantidad=2)
        self._venta(self.varios)

        totales = self._totales()

        self.assertEqual(totales['por_tipo'], {'Ropa': 2000, 'Paqueteria': 0, 'Utiles escolares': 0, 'Sin tipo': 300})
        self.assertEqual(totales['por_metodo_pago'], {'efectivo': 2300, 'tarjeta': 0, 'transferencia': 0})

    def test_diferencia_entre_monto_cobrado_y_items_va_a_sin_tipo_y_efectivo(self):
        # Cobrado 1800: polera (1000 recalculado) + producto borrado (sin ítem).
        self._venta(self.polera, monto=1800, productos=f'{self.polera.pro_id}_1;999999_1')
        self._libre('cinta', 400, 'tarjeta')

        totales = self._totales()

        self.assertEqual(totales['total_vendido'], 2200)
        self.assertEqual(totales['por_tipo'], {'Ropa': 1000, 'Paqueteria': 400, 'Utiles escolares': 0, 'Sin tipo': 800})
        self.assertEqual(totales['por_metodo_pago'], {'efectivo': 1800, 'tarjeta': 400, 'transferencia': 0})

    def test_precio_actual_mayor_a_lo_cobrado_no_ajusta_ni_deja_negativos(self):
        self._venta(self.polera, monto=900)
        self._libre('cinta', 400, 'transferencia')

        totales = self._totales()

        self.assertEqual(totales['total_vendido'], 1300)
        self.assertEqual(totales['por_tipo'], {'Ropa': 1000, 'Paqueteria': 400, 'Utiles escolares': 0, 'Sin tipo': 0})
        self.assertEqual(totales['por_metodo_pago'], {'efectivo': 1000, 'tarjeta': 0, 'transferencia': 400})
        for desglose in (totales['por_tipo'], totales['por_metodo_pago']):
            self.assertTrue(all(monto >= 0 for monto in desglose.values()), desglose)

    def test_dia_sin_ventas_libres_no_consulta_catalogo_ni_asociaciones(self):
        self._venta(self.polera)

        # ventas + producto de la venta + ventas_libres
        with self.assertNumQueries(3):
            totales = self._totales()

        self.assertEqual(totales['productos'][0]['tipo'], 'Ropa')

    def test_una_query_de_asociaciones_y_una_de_catalogo_sin_importar_las_libres(self):
        self._libre('texto 0')
        with CaptureQueriesContext(connection) as con_una_libre:
            self._totales()

        for indice in range(1, 30):
            self._asociar(f'texto {indice}', self.cinta)
            self._libre(f'texto {indice}')
        with CaptureQueriesContext(connection) as con_treinta_libres:
            self._totales()

        self.assertEqual(len(con_treinta_libres), len(con_una_libre))
        self.assertEqual(len([q for q in con_treinta_libres if 'FROM "asociaciones_producto"' in q['sql']]), 1)
        self.assertEqual(len([q for q in con_treinta_libres if 'FROM "productos"' in q['sql']]), 1)


class CrearVentaLibreTests(TestCase):
    ITEMS_VALIDOS = [{'nombre': 'gasa', 'valor': 500}, {'nombre': 'curita', 'valor': 1000}, {'nombre': 'polera', 'valor': 2000}]

    @classmethod
    def setUpTestData(cls):
        cls.polera = Productos.objects.create(pro_nombre='Polera', pro_precio=9999)

    def _crear(self, items, puesto=1):
        return self.client.post(
            reverse('crear_venta_libre'), {'puesto': puesto, 'items': items}, content_type='application/json',
        )

    def _assert_sin_escrituras(self):
        self.assertEqual(VentasLibres.objects.count(), 0)
        self.assertEqual(AsociacionProducto.objects.count(), 0)
        self.assertEqual(PendienteProducto.objects.count(), 0)

    def test_valor_fuera_de_int4_responde_400_sin_guardar_nada(self):
        items = self.ITEMS_VALIDOS[:2] + [{'nombre': 'polera', 'valor': 99999999999}]

        respuesta = self._crear(items)

        self.assertEqual(respuesta.status_code, 400)
        self.assertEqual(respuesta.json()['codigo'], 'PAYLOAD_INVALIDO')
        self._assert_sin_escrituras()

    def test_primer_valor_sobre_el_limite_int4_se_rechaza(self):
        self.assertEqual(self._crear([{'nombre': 'gasa', 'valor': 2147483648}]).status_code, 400)
        self._assert_sin_escrituras()

    def test_valor_en_el_limite_int4_se_acepta(self):
        self.assertEqual(self._crear([{'nombre': 'gasa', 'valor': 2147483647}]).status_code, 200)
        self.assertEqual(VentasLibres.objects.get().vl_valor, 2147483647)

    @patch('api_inventario.views.traceback.print_exc')
    def test_fallo_a_mitad_del_bucle_no_deja_filas_parciales(self, _print_exc):
        # 1er ítem crea asociación, 2do crea pendiente, 3ro revienta.
        with patch('api_inventario.views._mejor_match_producto', side_effect=[self.polera.pro_id, None, RuntimeError]):
            respuesta = self._crear(self.ITEMS_VALIDOS)

        self.assertEqual(respuesta.status_code, 500)
        self.assertEqual(respuesta.json()['codigo'], 'ERROR_BD')
        self._assert_sin_escrituras()

    @patch('api_inventario.views.traceback.print_exc')
    def test_reintento_tras_fallo_no_duplica_ventas(self, _print_exc):
        with patch('api_inventario.views._mejor_match_producto', side_effect=[None, RuntimeError]):
            self._crear(self.ITEMS_VALIDOS)

        self.assertEqual(self._crear(self.ITEMS_VALIDOS).status_code, 200)

        self.assertEqual(VentasLibres.objects.count(), 3)

    def test_venta_valida_mantiene_el_contrato_de_respuesta(self):
        respuesta = self._crear(self.ITEMS_VALIDOS)

        self.assertEqual(respuesta.status_code, 200)
        self.assertEqual(respuesta.json(), {
            'message': 'Ventas libres creadas',
            'ventas_creadas': 3,
            'asociaciones': {'auto': 1, 'pendientes': 2},
        })
        self.assertEqual(VentasLibres.objects.count(), 3)
        self.assertEqual(AsociacionProducto.objects.get().ap_producto_id, self.polera.pro_id)
        self.assertEqual(PendienteProducto.objects.count(), 2)


class EditarVentaLibreTests(TestCase):
    def setUp(self):
        self.libre = VentasLibres.objects.create(
            vl_nombre='gasa', vl_valor=500, vl_fecha_registro=MOMENTO, vl_puesto=2, vl_metodo_pago='efectivo',
        )
        self.validos = {'id': self.libre.vl_id, 'nombre': '  Gasa grande ', 'valor': 1500, 'metodo_pago': 'tarjeta'}

    def _editar(self, **cambios):
        return self.client.post(
            reverse('editar_venta_libre'), {**self.validos, **cambios}, content_type='application/json',
        )

    def _assert_sin_cambios(self):
        self.libre.refresh_from_db()
        self.assertEqual((self.libre.vl_nombre, self.libre.vl_valor, self.libre.vl_metodo_pago), ('gasa', 500, 'efectivo'))

    def test_edita_nombre_valor_y_metodo_sin_tocar_fecha_ni_puesto(self):
        respuesta = self._editar()

        self.assertEqual(respuesta.status_code, 200)
        self.assertEqual(respuesta.json(), {'respuesta': {
            'id_venta_libre': self.libre.vl_id, 'producto': 'Gasa grande', 'precio': 1500, 'metodo_pago': 'tarjeta',
        }})
        self.libre.refresh_from_db()
        self.assertEqual(
            (self.libre.vl_nombre, self.libre.vl_valor, self.libre.vl_metodo_pago, self.libre.vl_fecha_registro, self.libre.vl_puesto),
            ('Gasa grande', 1500, 'tarjeta', MOMENTO, 2),
        )

    def test_payload_invalido_responde_400_sin_modificar(self):
        casos = {
            'id ausente': {'id': None}, 'id cero': {'id': 0}, 'id texto': {'id': '1'}, 'id bool': {'id': True},
            'id sobre int4': {'id': 2147483648},
            'nombre vacio': {'nombre': '   '}, 'nombre largo': {'nombre': 'x' * 101}, 'nombre no texto': {'nombre': 5},
            'valor cero': {'valor': 0}, 'valor negativo': {'valor': -1}, 'valor decimal': {'valor': 10.5},
            'valor texto': {'valor': '100'}, 'valor bool': {'valor': True}, 'valor sobre int4': {'valor': 2147483648},
            'metodo invalido': {'metodo_pago': 'cheque'}, 'metodo ausente': {'metodo_pago': None},
        }
        for caso, cambios in casos.items():
            with self.subTest(caso=caso):
                respuesta = self._editar(**cambios)

                self.assertEqual(respuesta.status_code, 400)
                self.assertEqual(respuesta.json()['codigo'], 'PAYLOAD_INVALIDO')
                self._assert_sin_cambios()

    def test_cuerpo_que_no_es_objeto_responde_400(self):
        respuesta = self.client.post(reverse('editar_venta_libre'), [], content_type='application/json')

        self.assertEqual(respuesta.status_code, 400)
        self.assertEqual(respuesta.json()['codigo'], 'PAYLOAD_INVALIDO')
        self._assert_sin_cambios()

    def test_renombrar_a_texto_nuevo_sin_asociacion_lo_deja_pendiente(self):
        self._editar(nombre='curita')
        self.assertEqual(PendienteProducto.objects.get(pp_texto='curita').pp_veces, 1)

        self._editar(nombre='gasa')
        self._editar(nombre='  CURITA ')

        self.assertEqual(PendienteProducto.objects.get(pp_texto='curita').pp_veces, 2)

    def test_mismo_nombre_normalizado_no_toca_el_aprendizaje(self):
        self.assertEqual(self._editar(nombre='  GÁSA ').status_code, 200)

        self.assertEqual(PendienteProducto.objects.count(), 0)
        self.assertEqual(AsociacionProducto.objects.count(), 0)

    def test_id_inexistente_responde_404(self):
        respuesta = self._editar(id=self.libre.vl_id + 1)

        self.assertEqual(respuesta.status_code, 404)
        self.assertEqual(respuesta.json()['codigo'], 'VENTA_NO_ENCONTRADA')
        self._assert_sin_cambios()

    def test_totales_por_dia_expone_id_venta_libre_solo_en_libres(self):
        producto = Productos.objects.create(pro_nombre='Polera', pro_precio=1000)
        Ventas.objects.create(ven_fecha_registro=MOMENTO, ven_productos=f'{producto.pro_id}_1', ven_monto_total=1000, ven_puesto=1)

        respuesta = self.client.get(reverse('totales_vendidos_por_dia'), {'fecha': FECHA})

        ids = {item['producto']: item['id_venta_libre'] for item in respuesta.json()['respuesta']['productos']}
        self.assertEqual(ids, {'Polera': None, 'gasa': self.libre.vl_id})


class EditarVentaLibreBordesQATests(TestCase):
    """QA: límites, rollback, aislamiento y reflejo en totales/resumen de la edición."""

    def setUp(self):
        self.libre = VentasLibres.objects.create(
            vl_nombre='gasa', vl_valor=500, vl_fecha_registro=MOMENTO, vl_puesto=1, vl_metodo_pago='efectivo',
        )
        self.otra = VentasLibres.objects.create(
            vl_nombre='curita', vl_valor=800, vl_fecha_registro=MOMENTO, vl_puesto=1, vl_metodo_pago='efectivo',
        )
        self.validos = {'id': self.libre.vl_id, 'nombre': 'gasa', 'valor': 500, 'metodo_pago': 'efectivo'}

    def _post(self, cuerpo):
        return self.client.post(reverse('editar_venta_libre'), cuerpo, content_type='application/json')

    def _editar(self, **cambios):
        return self._post({**self.validos, **cambios})

    def _fila(self, venta):
        venta.refresh_from_db()
        return (venta.vl_nombre, venta.vl_valor, venta.vl_metodo_pago)

    def test_limites_validos_se_aceptan(self):
        casos = {
            'valor minimo 1': ({'valor': 1}, ('gasa', 1, 'efectivo')),
            'valor maximo int4': ({'valor': 2147483647}, ('gasa', 2147483647, 'efectivo')),
            'nombre de 100': ({'nombre': 'n' * 100}, ('n' * 100, 500, 'efectivo')),
            'nombre de 100 con espacios alrededor': ({'nombre': '  ' + 'm' * 100 + '  '}, ('m' * 100, 500, 'efectivo')),
            'transferencia': ({'metodo_pago': 'transferencia'}, ('gasa', 500, 'transferencia')),
        }
        for caso, (cambios, esperado) in casos.items():
            with self.subTest(caso=caso):
                self.assertEqual(self._editar(**cambios).status_code, 200)
                self.assertEqual(self._fila(self.libre), esperado)

    def test_mas_payloads_invalidos_responden_400_sin_modificar(self):
        casos = {
            'id negativo': {'id': -1}, 'id decimal entero': {'id': float(self.libre.vl_id)},
            'id lista': {'id': [self.libre.vl_id]}, 'nombre null': {'nombre': None},
            'nombre lista': {'nombre': ['gasa']}, 'valor null': {'valor': None}, 'valor 1.0': {'valor': 1.0},
            'metodo en mayusculas': {'metodo_pago': 'Tarjeta'}, 'metodo con espacios': {'metodo_pago': ' tarjeta'},
        }
        for caso, cambios in casos.items():
            with self.subTest(caso=caso):
                respuesta = self._editar(**cambios)
                self.assertEqual(respuesta.status_code, 400)
                self.assertEqual(respuesta.json()['codigo'], 'PAYLOAD_INVALIDO')
                self.assertEqual(self._fila(self.libre), ('gasa', 500, 'efectivo'))

    def test_claves_ausentes_responden_400(self):
        for clave in ('id', 'nombre', 'valor', 'metodo_pago'):
            with self.subTest(clave=clave):
                cuerpo = {k: v for k, v in self.validos.items() if k != clave}
                self.assertEqual(self._post(cuerpo).status_code, 400)

    def test_cuerpos_json_que_no_son_objeto_responden_400(self):
        for cuerpo in ('null', '"texto"', '5', '[1, 2]'):
            with self.subTest(cuerpo=cuerpo):
                respuesta = self.client.post(reverse('editar_venta_libre'), cuerpo, content_type='application/json')
                self.assertEqual(respuesta.status_code, 400)
                self.assertEqual(respuesta.json()['codigo'], 'PAYLOAD_INVALIDO')

    def test_id_maximo_int4_inexistente_es_404_y_no_400(self):
        respuesta = self._editar(id=2147483647)

        self.assertEqual(respuesta.status_code, 404)
        self.assertEqual(respuesta.json()['codigo'], 'VENTA_NO_ENCONTRADA')

    def test_get_no_esta_permitido(self):
        self.assertEqual(self.client.get(reverse('editar_venta_libre')).status_code, 405)

    def test_solo_modifica_la_venta_indicada(self):
        self._editar(nombre='gasa grande', valor=1500, metodo_pago='tarjeta')

        self.assertEqual(self._fila(self.otra), ('curita', 800, 'efectivo'))

    def test_misma_edicion_dos_veces_es_idempotente(self):
        primera = self._editar(nombre='venda', valor=900, metodo_pago='tarjeta')
        segunda = self._editar(nombre='venda', valor=900, metodo_pago='tarjeta')

        self.assertEqual(primera.json(), segunda.json())
        self.assertEqual(VentasLibres.objects.count(), 2)
        self.assertEqual(PendienteProducto.objects.get(pp_texto='venda').pp_veces, 1)

    @patch('api_inventario.views.traceback.print_exc')
    def test_fallo_en_aprendizaje_revierte_la_edicion(self, _print_exc):
        with patch('api_inventario.views._aprender_texto', side_effect=RuntimeError):
            respuesta = self._editar(nombre='venda', valor=900, metodo_pago='tarjeta')

        self.assertEqual(respuesta.status_code, 500)
        self.assertEqual(respuesta.json()['codigo'], 'ERROR_BD')
        self.assertEqual(self._fila(self.libre), ('gasa', 500, 'efectivo'))

    def test_renombrar_a_texto_de_un_producto_crea_asociacion_automatica(self):
        polera = Productos.objects.create(pro_nombre='Polera', pro_precio=9999)

        self._editar(nombre='polera')

        self.assertEqual(AsociacionProducto.objects.get(ap_texto='polera').ap_producto_id, polera.pro_id)
        self.assertFalse(PendienteProducto.objects.exists())

    def test_renombrar_a_texto_ya_asociado_no_crea_pendiente(self):
        polera = Productos.objects.create(pro_nombre='Polera', pro_precio=9999)
        AsociacionProducto.objects.create(ap_texto='polerita', ap_producto=polera, ap_fecha=MOMENTO)

        self._editar(nombre='Polerita')

        self.assertEqual(AsociacionProducto.objects.count(), 1)
        self.assertFalse(PendienteProducto.objects.exists())

    def test_totales_por_dia_reflejan_la_edicion(self):
        self._editar(valor=1500, metodo_pago='tarjeta')

        datos = self.client.get(reverse('totales_vendidos_por_dia'), {'fecha': FECHA, 'puesto': 1}).json()['respuesta']

        self.assertEqual(datos['total_vendido'], 1500 + 800)
        self.assertEqual(datos['por_metodo_pago'], {'efectivo': 800, 'tarjeta': 1500, 'transferencia': 0})
        self.assertEqual(sum(datos['por_tipo'].values()), datos['total_vendido'])

    def test_resumen_gerencia_refleja_la_edicion_sin_mover_dia_ni_dueno(self):
        self._editar(valor=1500, metodo_pago='transferencia')

        resumen = self.client.get(reverse('resumen_gerencia'), {'nivel': 'dia', 'fecha': FECHA}).json()

        self.assertEqual(resumen['total'], 1500 + 800)
        self.assertEqual(resumen['por_metodo_pago'], {'efectivo': 800, 'tarjeta': 0, 'transferencia': 1500})
        self.assertEqual(resumen['por_dueno']['mireya'], 1500 + 800)


class CrearVentaLibreRegresionQATests(TestCase):
    """QA: el refactor a _aprender_texto no cambia los contadores de crear_venta_libre."""

    def test_texto_ya_asociado_no_suma_ni_auto_ni_pendiente(self):
        polera = Productos.objects.create(pro_nombre='Polera', pro_precio=9999)
        AsociacionProducto.objects.create(ap_texto='polerita', ap_producto=polera, ap_fecha=MOMENTO)

        respuesta = self.client.post(
            reverse('crear_venta_libre'),
            {'puesto': 1, 'items': [{'nombre': 'Polerita', 'valor': 100}, {'nombre': 'gasa', 'valor': 200}]},
            content_type='application/json',
        )

        self.assertEqual(respuesta.status_code, 200)
        self.assertEqual(respuesta.json()['asociaciones'], {'auto': 0, 'pendientes': 1})
        self.assertIsInstance(respuesta.json()['asociaciones']['auto'], int)

    def test_mismo_texto_pendiente_repetido_suma_veces(self):
        self.client.post(
            reverse('crear_venta_libre'),
            {'puesto': 1, 'items': [{'nombre': 'gasa', 'valor': 1}, {'nombre': ' GASA ', 'valor': 2}]},
            content_type='application/json',
        )

        self.assertEqual(PendienteProducto.objects.get(pp_texto='gasa').pp_veces, 2)


def _utc(*partes):
    return datetime(*partes, tzinfo=timezone.utc)


class FechaRegistroDelTelefonoTests(TestCase):
    """Instante de la venta enviado por el teléfono (ISO 8601 con offset), guardado en UTC."""
    ITEMS = [{'nombre': 'gasa', 'valor': 500}, {'nombre': 'curita', 'valor': 1000}]

    @classmethod
    def setUpTestData(cls):
        cls.polera = Productos.objects.create(pro_nombre='Polera', pro_precio=1000)

    def _crear_libre(self, **extra):
        return self.client.post(
            reverse('crear_venta_libre'), {'puesto': 1, 'items': self.ITEMS, **extra}, content_type='application/json',
        )

    def _crear_venta(self, **extra):
        arr = [{'pro_id': self.polera.pro_id, 'pro_cantidad': 1, 'pro_subtotal': 1000, 'puesto': 1}]
        return self.client.post(reverse('crear_venta'), {'arr': arr, **extra}, content_type='application/json')

    # Formato inválido: 400 sin guardar.
    INVALIDAS = (
        'ayer', '', 123, None, ['2026-11-20T15:30:12-03:00'],
        '2026-11-20T15:30:12',           # sin offset
        '2026-11-20',                     # solo fecha, sin offset
        '2026-11-20T25:00:00-03:00',      # hora imposible
    )

    def _fuera_de_rango(self):
        """Formato válido pero reloj del teléfono desajustado: se guarda con la hora del servidor."""
        return (
            '2019-12-31T12:00:00-03:00',      # antes de 2020
            '9999-12-31T23:59:59-03:00',      # desborda al pasar a UTC
            '0001-01-01T00:00:00+01:00',      # desborda al pasar a UTC
            (datetime.now(timezone.utc) + timedelta(days=8)).isoformat(),
        )

    def _assert_guarda_con_hora_del_servidor(self, crear, modelo, campo):
        for fuera in self._fuera_de_rango():
            with self.subTest(fecha_registro=fuera):
                modelo.objects.all().delete()
                antes = datetime.now(timezone.utc)
                with self.assertLogs('api_inventario.views', level='WARNING') as logs:
                    respuesta = crear(fecha_registro=fuera)
                despues = datetime.now(timezone.utc)

                self.assertEqual(respuesta.status_code, 200)
                momentos = list(modelo.objects.values_list(campo, flat=True))
                self.assertTrue(momentos)
                for momento in momentos:
                    self.assertTrue(antes <= momento <= despues, momento)
                self.assertIn('fuera de rango', logs.output[0])

    def test_libre_guarda_el_instante_del_telefono_en_utc_en_todos_los_items(self):
        respuesta = self._crear_libre(fecha_registro='2026-11-20T15:30:12-03:00')

        self.assertEqual(respuesta.status_code, 200)
        self.assertEqual(
            list(VentasLibres.objects.values_list('vl_fecha_registro', flat=True)),
            [_utc(2026, 11, 20, 18, 30, 12)] * 2,
        )

    def test_libre_sin_fecha_registro_usa_la_hora_del_servidor(self):
        antes = datetime.now(timezone.utc)
        self.assertEqual(self._crear_libre().status_code, 200)
        despues = datetime.now(timezone.utc)

        for momento in VentasLibres.objects.values_list('vl_fecha_registro', flat=True):
            self.assertTrue(antes <= momento <= despues, momento)

    def test_libre_con_fecha_registro_fuera_de_rango_guarda_con_la_hora_del_servidor(self):
        self._assert_guarda_con_hora_del_servidor(self._crear_libre, VentasLibres, 'vl_fecha_registro')

    def test_venta_antigua_con_fecha_registro_fuera_de_rango_guarda_con_la_hora_del_servidor(self):
        self._assert_guarda_con_hora_del_servidor(self._crear_venta, Ventas, 'ven_fecha_registro')

    def test_libre_con_fecha_registro_invalida_responde_400_sin_guardar(self):
        for invalida in self.INVALIDAS:
            with self.subTest(fecha_registro=invalida):
                respuesta = self._crear_libre(fecha_registro=invalida)

                self.assertEqual(respuesta.status_code, 400)
                self.assertEqual(respuesta.json()['codigo'], 'PAYLOAD_INVALIDO')
                self.assertEqual(VentasLibres.objects.count(), 0)
                self.assertEqual(PendienteProducto.objects.count(), 0)

    def test_libre_acepta_hasta_siete_dias_en_el_futuro(self):
        futura = datetime.now(timezone.utc) + timedelta(days=6, hours=23)

        self.assertEqual(self._crear_libre(fecha_registro=futura.isoformat()).status_code, 200)

    def test_venta_antigua_guarda_el_instante_del_telefono(self):
        respuesta = self._crear_venta(fecha_registro='2026-11-20T22:30:00-03:00')

        self.assertEqual(respuesta.status_code, 200)
        self.assertEqual(Ventas.objects.get().ven_fecha_registro, _utc(2026, 11, 21, 1, 30))

    def test_venta_antigua_sin_fecha_registro_usa_la_hora_del_servidor(self):
        antes = datetime.now(timezone.utc)
        self.assertEqual(self._crear_venta().status_code, 200)

        self.assertTrue(antes <= Ventas.objects.get().ven_fecha_registro <= datetime.now(timezone.utc))

    def test_venta_antigua_con_fecha_registro_invalida_responde_400_sin_guardar(self):
        for invalida in self.INVALIDAS:
            with self.subTest(fecha_registro=invalida):
                respuesta = self._crear_venta(fecha_registro=invalida)

                self.assertEqual(respuesta.status_code, 400)
                self.assertEqual(Ventas.objects.count(), 0)


class DiasEnHoraDeChileTests(TestCase):
    """`fecha` y los buckets se interpretan en hora local de Chile (America/Santiago)."""

    @classmethod
    def setUpTestData(cls):
        Dueno.objects.create(due_id=MIREYA, due_nombre='Mireya')
        cls.polera = Productos.objects.create(pro_nombre='Polera', pro_precio=1000, pro_dueno_id=MIREYA)

    def _libre(self, momento, valor=100):
        return VentasLibres.objects.create(vl_nombre='romy', vl_valor=valor, vl_fecha_registro=momento, vl_puesto=1)

    def _totales(self, **params):
        respuesta = self.client.get(reverse('totales_vendidos_por_dia'), params)
        self.assertEqual(respuesta.status_code, 200)
        return respuesta.json()['respuesta']

    def _resumen(self, **params):
        respuesta = self.client.get(reverse('resumen_gerencia'), params)
        self.assertEqual(respuesta.status_code, 200)
        return respuesta.json()

    def _buckets_con_ventas(self, resumen):
        return {s['bucket']: s['total'] for s in resumen['serie'] if s['total']}

    def test_venta_de_las_2230_de_chile_cae_en_su_dia_local(self):
        self._libre(_utc(2026, 11, 21, 1, 30), 700)  # 22:30 del 20-11 en Chile (-03)
        Ventas.objects.create(
            ven_fecha_registro=_utc(2026, 11, 21, 1, 30), ven_productos=f'{self.polera.pro_id}_1',
            ven_monto_total=1000, ven_puesto=1,
        )

        self.assertEqual(self._totales(fecha='2026-11-20')['total_vendido'], 1700)
        self.assertEqual(self._totales(fecha='2026-11-21')['total_vendido'], 0)
        dia = self._resumen(nivel='dia', fecha='2026-11-20', zona='local')
        self.assertEqual(dia['total'], 1700)
        self.assertEqual(self._buckets_con_ventas(dia), {'22': 1700})
        # App 1.12 (sin zona): mismo día local, claves en hora UTC.
        dia_utc = self._resumen(nivel='dia', fecha='2026-11-20')
        self.assertEqual(dia_utc['total'], 1700)
        self.assertEqual(self._buckets_con_ventas(dia_utc), {'1': 1700})
        self.assertEqual(self._resumen(nivel='dia', fecha='2026-11-21')['total'], 0)
        self.assertEqual(self._buckets_con_ventas(self._resumen(nivel='semana', fecha='2026-11-20')), {'2026-11-20': 1700})
        self.assertEqual(self._buckets_con_ventas(self._resumen(nivel='mes', fecha='2026-11-20')), {'2026-11-20': 1700})

    def test_limites_del_dia_local(self):
        self._libre(_utc(2026, 11, 20, 2, 59, 59), 1)   # 23:59:59 del 19-11
        self._libre(_utc(2026, 11, 20, 3, 0), 10)        # 00:00 del 20-11
        self._libre(_utc(2026, 11, 21, 2, 59, 59), 100)  # 23:59:59 del 20-11
        self._libre(_utc(2026, 11, 21, 3, 0), 1000)      # 00:00 del 21-11

        self.assertEqual(self._totales(fecha='2026-11-20')['total_vendido'], 110)
        self.assertEqual(
            self._buckets_con_ventas(self._resumen(nivel='dia', fecha='2026-11-20', zona='local')), {'0': 10, '23': 100},
        )
        self.assertEqual(self._buckets_con_ventas(self._resumen(nivel='dia', fecha='2026-11-20')), {'3': 10, '2': 100})

    def test_con_zona_local_los_buckets_por_hora_van_en_hora_local(self):
        self._libre(_utc(2026, 11, 17, 13, 15), 1)  # 10:15 en Chile
        self._libre(_utc(2026, 11, 17, 17, 45), 2)  # 14:45 en Chile

        resumen = self._resumen(nivel='dia', fecha='2026-11-17', zona='local')

        self.assertEqual(self._buckets_con_ventas(resumen), {'10': 1, '14': 2})

    def test_sin_zona_los_buckets_por_hora_siguen_en_utc(self):
        self._libre(_utc(2026, 11, 17, 13, 15), 1)  # 10:15 en Chile
        self._libre(_utc(2026, 11, 17, 17, 45), 2)  # 14:45 en Chile

        resumen = self._resumen(nivel='dia', fecha='2026-11-17')

        self.assertEqual(self._buckets_con_ventas(resumen), {'13': 1, '17': 2})
        self.assertEqual([s['bucket'] for s in resumen['serie']], [str(hora) for hora in range(24)])

    def test_zona_no_cambia_las_claves_de_semana_y_mes(self):
        self._libre(_utc(2026, 11, 21, 1, 30), 700)  # 22:30 del 20-11 en Chile

        for nivel in ('semana', 'mes'):
            with self.subTest(nivel=nivel):
                sin_zona = self._resumen(nivel=nivel, fecha='2026-11-20')
                con_zona = self._resumen(nivel=nivel, fecha='2026-11-20', zona='local')
                self.assertEqual(self._buckets_con_ventas(sin_zona), {'2026-11-20': 700})
                self.assertEqual(sin_zona['serie'], con_zona['serie'])

    @patch('api_inventario.views._ahora_utc', return_value=_utc(2026, 11, 21, 1, 30))
    def test_sin_fecha_hoy_es_la_fecha_local(self, _ahora):
        self._libre(_utc(2026, 11, 21, 1, 0), 500)  # 22:00 del 20-11 en Chile

        totales = self._totales()
        self.assertEqual(totales['fecha'], '20-11-2026')
        self.assertEqual(totales['total_vendido'], 500)
        resumen = self._resumen(nivel='dia')
        self.assertEqual(resumen['fecha'], '2026-11-20')
        self.assertEqual(resumen['total'], 500)

    def test_mes_que_cruza_el_fin_del_horario_de_verano(self):
        # Abril 2026: el 05-04 a las 00:00 (-03) vuelve a las 23:00 del 04-04 (-04).
        self._libre(_utc(2026, 4, 1, 2, 30), 1)      # 23:30 del 31-03 (-03): fuera
        self._libre(_utc(2026, 4, 1, 3, 30), 10)     # 00:30 del 01-04 (-03)
        self._libre(_utc(2026, 4, 5, 2, 30), 100)    # 23:30 del 04-04 (-03), primera vez
        self._libre(_utc(2026, 4, 5, 3, 30), 1000)   # 23:30 del 04-04 (-04), segunda vez
        self._libre(_utc(2026, 5, 1, 3, 30), 10000)  # 23:30 del 30-04 (-04)
        self._libre(_utc(2026, 5, 1, 4, 0), 100000)  # 00:00 del 01-05 (-04): fuera

        mes = self._resumen(nivel='mes', fecha='2026-04-15')

        self.assertEqual(len(mes['serie']), 30)
        self.assertEqual(mes['total'], 11110)
        self.assertEqual(
            self._buckets_con_ventas(mes), {'2026-04-01': 10, '2026-04-04': 1100, '2026-04-30': 10000},
        )
        dia = self._resumen(nivel='dia', fecha='2026-04-04', zona='local')
        self.assertEqual(self._buckets_con_ventas(dia), {'23': 1100})
        self.assertEqual(self._totales(fecha='2026-04-04')['total_vendido'], 1100)
        self.assertEqual(self._totales(fecha='2026-04-05')['total_vendido'], 0)

    def test_dia_que_salta_la_medianoche_por_horario_de_verano(self):
        # 06-09-2026: las 00:00 (-04) pasan a ser 01:00 (-03); el día empieza a las 04:00 UTC.
        self._libre(_utc(2026, 9, 6, 3, 59), 1)   # 23:59 del 05-09 (-04)
        self._libre(_utc(2026, 9, 6, 4, 0), 10)   # 01:00 del 06-09 (-03)

        self.assertEqual(self._totales(fecha='2026-09-06')['total_vendido'], 10)
        self.assertEqual(self._buckets_con_ventas(self._resumen(nivel='dia', fecha='2026-09-06', zona='local')), {'1': 10})
        self.assertEqual(self._totales(fecha='2026-09-05')['total_vendido'], 1)


class UmbralMatchTests(TestCase):
    def _crear(self, nombre):
        respuesta = self.client.post(
            reverse('crear_venta_libre'), {'puesto': 1, 'items': [{'nombre': nombre, 'valor': 500}]},
            content_type='application/json',
        )
        self.assertEqual(respuesta.status_code, 200)
        return respuesta.json()['asociaciones']

    def _assert_pendiente(self, nombre):
        self.assertEqual(self._crear(nombre), {'auto': 0, 'pendientes': 1})
        self.assertFalse(AsociacionProducto.objects.exists())
        self.assertEqual(PendienteProducto.objects.get().pp_texto, nombre)

    def test_ratio_justo_0_8_asocia(self):
        # 2*coincidencias/total: 8/10, 12/15 y 16/20.
        casos = (('abcde', 'abcdx'), ('fghijklm', 'fghijkz'), ('nopqrstu12', 'nopqrstu34'))
        for nombre_producto, texto in casos:
            with self.subTest(texto=texto):
                producto = Productos.objects.create(pro_nombre=nombre_producto)
                self.assertEqual(self._crear(texto), {'auto': 1, 'pendientes': 0})
                self.assertEqual(AsociacionProducto.objects.get(ap_texto=texto).ap_producto_id, producto.pro_id)
        self.assertFalse(PendienteProducto.objects.exists())

    def test_ratio_justo_bajo_0_8_queda_pendiente(self):
        Productos.objects.create(pro_nombre='abcdefghijklmnopqrs12345')
        self._assert_pendiente('abcdefghijklmnopqrs67890')  # 38/48 = 0,7917

    def test_empate_en_el_maximo_queda_pendiente(self):
        for nombre in ('abcdx', 'abcdy'):
            Productos.objects.create(pro_nombre=nombre)
        self._assert_pendiente('abcdz')  # 0,8 con ambos

    def test_empate_bajo_el_maximo_no_impide_asociar(self):
        for nombre in ('abcdx', 'abcdy'):
            Productos.objects.create(pro_nombre=nombre)
        mejor = Productos.objects.create(pro_nombre='abcdz')

        self.assertEqual(self._crear('abcdz'), {'auto': 1, 'pendientes': 0})
        self.assertEqual(AsociacionProducto.objects.get().ap_producto_id, mejor.pro_id)


class PendientesRangoPrecioTests(TestCase):
    def _pendiente(self, texto, veces=1):
        PendienteProducto.objects.create(pp_texto=texto, pp_veces=veces, pp_fecha_ultimo=MOMENTO)

    def _libre(self, nombre, valor):
        VentasLibres.objects.create(vl_nombre=nombre, vl_valor=valor, vl_fecha_registro=MOMENTO, vl_puesto=1)

    def _listar(self):
        respuesta = self.client.get(reverse('listar_pendientes'))
        self.assertEqual(respuesta.status_code, 200)
        return respuesta.json()

    def _rango(self, texto):
        fila = next(p for p in self._listar()['pendientes'] if p['texto'] == texto)
        return fila['precio_min'], fila['precio_max']

    def test_sin_ventas_rango_null_y_contrato_completo(self):
        self._pendiente('gasa', veces=3)
        self._libre('gasa grande', 900)

        self.assertEqual(self._listar(), {
            'pendientes': [{
                'texto': 'gasa', 'veces': 3, 'ultima': '2026-11-17 12:00', 'precio_min': None, 'precio_max': None,
            }],
            'total': 1,
        })

    def test_un_solo_precio(self):
        self._pendiente('gasa')
        self._libre('gasa', 500)
        self.assertEqual(self._rango('gasa'), (500, 500))

    def test_varios_precios(self):
        self._pendiente('gasa')
        for valor in (700, 300, 1500):
            self._libre('gasa', valor)
        self.assertEqual(self._rango('gasa'), (300, 1500))

    def test_precio_cero_no_es_null(self):
        self._pendiente('gasa')
        self._libre('gasa', 0)
        self.assertEqual(self._rango('gasa'), (0, 0))

    def test_agrupa_mayusculas_acentos_y_espacios(self):
        self._pendiente('polera nino')
        self._libre('  POLERA   Niño ', 2000)
        self._libre('polera nino', 1500)
        self._libre('Pólera niño', 2500)
        self.assertEqual(self._rango('polera nino'), (1500, 2500))

    def test_cada_pendiente_tiene_su_propio_rango(self):
        self._pendiente('gasa')
        self._pendiente('curita')
        self._libre('Gasa', 500)
        self._libre('curita', 100)
        self._libre('curita', 200)
        self.assertEqual(self._rango('gasa'), (500, 500))
        self.assertEqual(self._rango('curita'), (100, 200))

    def test_dos_consultas_sin_importar_la_cantidad(self):
        self._pendiente('texto 0')
        self._libre('texto 0', 100)
        with self.assertNumQueries(2):
            self._listar()

        for indice in range(1, 30):
            self._pendiente(f'texto {indice}')
            self._libre(f'Texto {indice}', 100)
        with self.assertNumQueries(2):
            self.assertEqual(self._listar()['total'], 30)


# ---------------------------------------------------------------------------
# Préstamos: notas de texto libre pendientes de pago (globales, por día de Chile)
# ---------------------------------------------------------------------------

AHORA_FIJA = _utc(2026, 12, 9, 2, 30)  # 2026-12-08 23:30 en Chile (verano, -03)


def _prestamo(texto='Juan 5000', dia='2026-12-08', puesto=1, pagado_en=None):
    return Prestamo.objects.create(
        pr_texto=texto, pr_dia=dia, pr_fecha_registro=AHORA_FIJA, pr_puesto=puesto, pr_pagado_en=pagado_en,
    )


@patch('api_inventario.views._ahora_utc', return_value=AHORA_FIJA)
class CrearPrestamoTests(TestCase):
    def _crear(self, cuerpo):
        return self.client.post(reverse('crear_prestamo'), cuerpo, content_type='application/json')

    def test_crea_con_fecha_del_telefono_con_milisegundos_y_responde_201(self, _ahora):
        respuesta = self._crear({'texto': 'Juan debe 5000', 'puesto': 2, 'fecha_registro': '2026-12-08T23:30:15.123-03:00'})

        prestamo = Prestamo.objects.get()
        self.assertEqual(respuesta.status_code, 201)
        self.assertEqual(respuesta.json(), {
            'id': prestamo.pr_id, 'texto': 'Juan debe 5000', 'dia': '2026-12-08', 'puesto': 2, 'pagado': False,
        })
        self.assertEqual(prestamo.pr_fecha_registro, datetime(2026, 12, 9, 2, 30, 15, 123000, tzinfo=timezone.utc))
        self.assertIsNone(prestamo.pr_pagado_en)

    def test_dia_es_el_de_chile_y_no_el_de_utc(self, _ahora):
        casos = (
            ('2026-12-08T23:30:15.123456-03:00', '2026-12-08'),  # µs; en UTC ya es 09
            ('2026-12-09T02:30:00Z', '2026-12-08'),              # mismo instante en UTC
            ('2026-07-15T23:30:00-04:00', '2026-07-15'),         # invierno
            ('2026-04-05T02:30:00Z', '2026-04-04'),              # 23:30 -03, antes del cambio
            ('2026-04-05T03:30:00Z', '2026-04-04'),              # 23:30 -04, después del cambio (fin verano)
            ('2026-09-06T03:30:00Z', '2026-09-05'),              # 23:30 -04, antes del inicio de verano
            ('2026-09-06T04:30:00Z', '2026-09-06'),              # 01:30 -03, medianoche inexistente
        )
        for fecha_registro, dia in casos:
            with self.subTest(fecha_registro=fecha_registro):
                respuesta = self._crear({'texto': 'x', 'puesto': 1, 'fecha_registro': fecha_registro})
                self.assertEqual(respuesta.status_code, 201)
                self.assertEqual(respuesta.json()['dia'], dia)
                self.assertEqual(str(Prestamo.objects.get(pr_id=respuesta.json()['id']).pr_dia), dia)

    def test_sin_fecha_registro_usa_la_hora_del_servidor(self, _ahora):
        respuesta = self._crear({'texto': 'Ana 2000', 'puesto': 1})

        self.assertEqual(respuesta.status_code, 201)
        self.assertEqual(respuesta.json()['dia'], '2026-12-08')
        self.assertEqual(Prestamo.objects.get().pr_fecha_registro, AHORA_FIJA)

    def test_reloj_del_telefono_desajustado_usa_la_hora_del_servidor(self, _ahora):
        respuesta = self._crear({'texto': 'x', 'puesto': 1, 'fecha_registro': '2019-12-31T12:00:00-03:00'})

        self.assertEqual(respuesta.status_code, 201)
        self.assertEqual(Prestamo.objects.get().pr_fecha_registro, AHORA_FIJA)

    def test_recorta_espacios_de_los_extremos_y_acepta_200_caracteres(self, _ahora):
        texto = 'a' * 200
        respuesta = self._crear({'texto': f'  \n{texto} \t', 'puesto': 1})

        self.assertEqual(respuesta.status_code, 201)
        self.assertEqual(respuesta.json()['texto'], texto)
        self.assertEqual(Prestamo.objects.get().pr_texto, texto)

    def test_conserva_espacios_y_saltos_internos(self, _ahora):
        respuesta = self._crear({'texto': ' Juan  5000\nPedro 300 ', 'puesto': 1})

        self.assertEqual(respuesta.json()['texto'], 'Juan  5000\nPedro 300')

    def test_payload_invalido_responde_400_sin_guardar(self, _ahora):
        validos = {'texto': 'Juan', 'puesto': 1, 'fecha_registro': '2026-12-08T23:30:00-03:00'}
        invalidos = (
            {'texto': ''}, {'texto': '   \n '}, {'texto': 'a' * 201}, {'texto': None}, {'texto': 5},
            {'puesto': 0}, {'puesto': -1}, {'puesto': '1'}, {'puesto': True}, {'puesto': None}, {'puesto': 2147483648},
            {'fecha_registro': '2026-12-08T23:30:00'}, {'fecha_registro': '2026-12-08'},
            {'fecha_registro': 'ayer'}, {'fecha_registro': None}, {'fecha_registro': 123},
        )
        for cambio in invalidos:
            with self.subTest(cambio=cambio):
                respuesta = self._crear({**validos, **cambio})
                self.assertEqual(respuesta.status_code, 400)
                self.assertEqual(respuesta.json()['codigo'], 'PAYLOAD_INVALIDO')
        for faltante in ('texto', 'puesto'):
            with self.subTest(faltante=faltante):
                cuerpo = dict(validos)
                del cuerpo[faltante]
                self.assertEqual(self._crear(cuerpo).status_code, 400)
        self.assertEqual(self._crear(['no', 'objeto']).status_code, 400)
        self.assertFalse(Prestamo.objects.exists())

    def test_mensajes_de_400(self, _ahora):
        self.assertEqual(self._crear({'texto': ' ', 'puesto': 1}).json(), {
            'error': 'Texto requerido: entre 1 y 200 caracteres', 'codigo': 'PAYLOAD_INVALIDO',
        })
        self.assertEqual(self._crear({'texto': 'x', 'puesto': 0}).json(), {
            'error': 'Puesto requerido: entero mayor a 0 (máximo 2147483647)', 'codigo': 'PAYLOAD_INVALIDO',
        })
        self.assertEqual(self._crear({'texto': 'x', 'puesto': 1, 'fecha_registro': '2026-12-08T23:30:00'}).json(), {
            'error': 'fecha_registro inválida: ISO 8601 con offset (ej. 2026-11-20T15:30:12-03:00)', 'codigo': 'PAYLOAD_INVALIDO',
        })

    def test_solo_acepta_post(self, _ahora):
        self.assertEqual(self.client.get(reverse('crear_prestamo')).status_code, 405)


class PrestamosPendientesTests(TestCase):
    def _listar(self, **params):
        return self.client.get(reverse('prestamos_pendientes'), params)

    def test_lista_pendientes_del_rango_inclusivo_ordenados_por_dia_e_id(self):
        fuera_antes = _prestamo('antes', dia='2026-11-30')
        b = _prestamo('b', dia='2026-12-08', puesto=2)
        a = _prestamo('a', dia='2026-12-01')
        c = _prestamo('c', dia='2026-12-08', puesto=3)
        _prestamo('pagado', dia='2026-12-05', pagado_en=AHORA_FIJA)
        fuera_despues = _prestamo('despues', dia='2026-12-09')

        respuesta = self._listar(desde='2026-12-01', hasta='2026-12-08')

        self.assertEqual(respuesta.status_code, 200)
        self.assertEqual(respuesta.json(), {'prestamos': [
            {'id': a.pr_id, 'texto': 'a', 'dia': '2026-12-01', 'puesto': 1},
            {'id': b.pr_id, 'texto': 'b', 'dia': '2026-12-08', 'puesto': 2},
            {'id': c.pr_id, 'texto': 'c', 'dia': '2026-12-08', 'puesto': 3},
        ]})
        self.assertNotIn(fuera_antes.pr_id, [p['id'] for p in respuesta.json()['prestamos']])
        self.assertNotIn(fuera_despues.pr_id, [p['id'] for p in respuesta.json()['prestamos']])

    def test_un_solo_dia_y_sin_pendientes_devuelve_lista_vacia(self):
        self.assertEqual(self._listar(desde='2026-12-08', hasta='2026-12-08').json(), {'prestamos': []})

    def test_son_globales_sin_filtrar_por_puesto(self):
        _prestamo(puesto=1)
        _prestamo(puesto=7)

        self.assertEqual(len(self._listar(desde='2026-12-08', hasta='2026-12-08').json()['prestamos']), 2)

    def test_una_sola_consulta(self):
        for i in range(5):
            _prestamo(f'p{i}')
        with self.assertNumQueries(1):
            self._listar(desde='2026-12-01', hasta='2026-12-31')

    def test_rango_de_62_dias_es_valido_y_63_no(self):
        self.assertEqual(self._listar(desde='2026-11-01', hasta='2027-01-01').status_code, 200)  # 62 días
        respuesta = self._listar(desde='2026-11-01', hasta='2027-01-02')                          # 63 días
        self.assertEqual(respuesta.status_code, 400)
        self.assertEqual(respuesta.json(), {'error': 'Rango inválido: máximo 62 días', 'codigo': 'PAYLOAD_INVALIDO'})

    def test_parametros_invalidos_responden_400(self):
        casos = (
            {}, {'desde': '2026-12-01'}, {'hasta': '2026-12-01'},
            {'desde': '2026-12-1x', 'hasta': '2026-12-08'}, {'desde': '2026-12-01', 'hasta': 'mañana'},
            {'desde': '2026-02-30', 'hasta': '2026-03-01'}, {'desde': '', 'hasta': ''},
        )
        for params in casos:
            with self.subTest(params=params):
                respuesta = self._listar(**params)
                self.assertEqual(respuesta.status_code, 400)
                self.assertEqual(respuesta.json(), {
                    'error': 'desde y hasta requeridos: formato YYYY-MM-DD', 'codigo': 'PAYLOAD_INVALIDO',
                })

    def test_desde_posterior_a_hasta_responde_400(self):
        self.assertEqual(self._listar(desde='2026-12-09', hasta='2026-12-08').json(), {
            'error': 'Rango inválido: desde no puede ser posterior a hasta', 'codigo': 'PAYLOAD_INVALIDO',
        })


@patch('api_inventario.views._ahora_utc', return_value=AHORA_FIJA)
class PagarPrestamosTests(TestCase):
    def _pagar(self, cuerpo):
        return self.client.post(reverse('pagar_prestamos'), cuerpo, content_type='application/json')

    def test_paga_los_pendientes_y_responde_200(self, _ahora):
        a, b, otro = _prestamo('a'), _prestamo('b'), _prestamo('otro')

        respuesta = self._pagar({'ids': [b.pr_id, a.pr_id]})

        self.assertEqual(respuesta.status_code, 200)
        self.assertEqual(respuesta.json(), {'pagados': [a.pr_id, b.pr_id], 'ya_pagados': []})
        self.assertEqual(Prestamo.objects.get(pr_id=a.pr_id).pr_pagado_en, AHORA_FIJA)
        self.assertIsNone(Prestamo.objects.get(pr_id=otro.pr_id).pr_pagado_en)

    def test_es_idempotente_y_no_pisa_la_fecha_de_pago(self, ahora):
        antes = _utc(2026, 12, 1, 15, 0)
        ya = _prestamo('ya', pagado_en=antes)
        nuevo = _prestamo('nuevo')

        primera = self._pagar({'ids': [ya.pr_id, nuevo.pr_id]})
        ahora.return_value = _utc(2026, 12, 9, 5, 0)
        segunda = self._pagar({'ids': [ya.pr_id, nuevo.pr_id]})

        self.assertEqual(primera.json(), {'pagados': [nuevo.pr_id], 'ya_pagados': [ya.pr_id]})
        self.assertEqual(segunda.status_code, 200)
        self.assertEqual(segunda.json(), {'pagados': [], 'ya_pagados': [ya.pr_id, nuevo.pr_id]})
        self.assertEqual(Prestamo.objects.get(pr_id=ya.pr_id).pr_pagado_en, antes)
        self.assertEqual(Prestamo.objects.get(pr_id=nuevo.pr_id).pr_pagado_en, AHORA_FIJA)

    def test_ids_mixtos_paga_los_existentes_e_ignora_los_inexistentes(self, _ahora):
        existente = _prestamo()

        respuesta = self._pagar({'ids': [existente.pr_id, 999999]})

        self.assertEqual(respuesta.status_code, 200)
        self.assertEqual(respuesta.json(), {'pagados': [existente.pr_id], 'ya_pagados': []})

    def test_ids_repetidos_cuentan_una_vez(self, _ahora):
        p = _prestamo()

        self.assertEqual(self._pagar({'ids': [p.pr_id, p.pr_id]}).json(), {'pagados': [p.pr_id], 'ya_pagados': []})

    def test_ningun_id_existe_responde_404(self, _ahora):
        respuesta = self._pagar({'ids': [999998, 999999]})

        self.assertEqual(respuesta.status_code, 404)
        self.assertEqual(respuesta.json(), {'error': 'Préstamos no encontrados', 'codigo': 'PRESTAMO_NO_ENCONTRADO'})

    def test_payload_invalido_responde_400_sin_pagar(self, _ahora):
        p = _prestamo()
        invalidos = (
            {}, {'ids': []}, {'ids': None}, {'ids': p.pr_id}, {'ids': str(p.pr_id)},
            {'ids': [p.pr_id, 0]}, {'ids': [p.pr_id, -1]}, {'ids': [p.pr_id, '2']}, {'ids': [p.pr_id, True]},
            {'ids': [p.pr_id, 1.5]}, {'ids': [p.pr_id, 2147483648]}, {'ids': list(range(1, 52))},
            ['no', 'objeto'],
        )
        for cuerpo in invalidos:
            with self.subTest(cuerpo=cuerpo):
                respuesta = self._pagar(cuerpo)
                self.assertEqual(respuesta.status_code, 400)
                self.assertEqual(respuesta.json(), {
                    'error': 'ids requeridos: lista de 1 a 50 enteros mayores a 0', 'codigo': 'PAYLOAD_INVALIDO',
                })
        self.assertIsNone(Prestamo.objects.get().pr_pagado_en)

    def test_acepta_50_ids(self, _ahora):
        p = _prestamo()
        self.assertEqual(self._pagar({'ids': [p.pr_id] + list(range(900001, 900050))}).status_code, 200)


# ---------------------------------------------------------------------------
# QA Préstamos: bordes adicionales (límite en caracteres fuera del BMP,
# medianoche exacta de Chile, flujo completo crear → listar → pagar → listar).
# ---------------------------------------------------------------------------

@patch('api_inventario.views._ahora_utc', return_value=AHORA_FIJA)
class QaPrestamosBordesTests(TestCase):
    def _crear(self, cuerpo):
        return self.client.post(reverse('crear_prestamo'), cuerpo, content_type='application/json')

    def test_limite_200_cuenta_caracteres_unicode_como_la_app(self, _ahora):
        doscientos = '😀' * 200   # 200 caracteres, 400 unidades UTF-16
        self.assertEqual(self._crear({'texto': doscientos, 'puesto': 1}).status_code, 201)
        self.assertEqual(Prestamo.objects.get().pr_texto, doscientos)
        self.assertEqual(self._crear({'texto': '😀' * 201, 'puesto': 1}).status_code, 400)
        self.assertEqual(Prestamo.objects.count(), 1)

    def test_201_brutos_que_tras_recortar_son_200_se_aceptan(self, _ahora):
        respuesta = self._crear({'texto': ' ' + 'a' * 200, 'puesto': 1})
        self.assertEqual(respuesta.status_code, 201)
        self.assertEqual(len(respuesta.json()['texto']), 200)

    def test_medianoche_exacta_de_chile(self, _ahora):
        casos = (
            ('2026-12-08T23:59:59.999999-03:00', '2026-12-08'),
            ('2026-12-09T00:00:00-03:00', '2026-12-09'),
            ('2026-12-09T02:59:59.999Z', '2026-12-08'),
            ('2026-12-09T03:00:00Z', '2026-12-09'),
        )
        for fecha_registro, dia in casos:
            with self.subTest(fecha_registro=fecha_registro):
                respuesta = self._crear({'texto': 'x', 'puesto': 1, 'fecha_registro': fecha_registro})
                self.assertEqual(respuesta.status_code, 201)
                self.assertEqual(respuesta.json()['dia'], dia)

    def test_flujo_crear_listar_pagar_listar(self, _ahora):
        creado = self._crear({'texto': 'Juan 5000', 'puesto': 3, 'fecha_registro': '2026-12-08T10:00:00-03:00'}).json()
        listar = lambda: self.client.get(reverse('prestamos_pendientes'), {'desde': '2026-12-08', 'hasta': '2026-12-08'})
        self.assertEqual(listar().json(), {'prestamos': [
            {'id': creado['id'], 'texto': 'Juan 5000', 'dia': '2026-12-08', 'puesto': 3},
        ]})
        pago = self.client.post(reverse('pagar_prestamos'), {'ids': [creado['id']]}, content_type='application/json')
        self.assertEqual(pago.json(), {'pagados': [creado['id']], 'ya_pagados': []})
        self.assertEqual(listar().json(), {'prestamos': []})

    def test_todos_ya_pagados_responde_200_no_404(self, _ahora):
        p = _prestamo(pagado_en=AHORA_FIJA)
        respuesta = self.client.post(reverse('pagar_prestamos'), {'ids': [p.pr_id]}, content_type='application/json')
        self.assertEqual(respuesta.status_code, 200)
        self.assertEqual(respuesta.json(), {'pagados': [], 'ya_pagados': [p.pr_id]})

    def test_rango_bisiesto_y_un_dia(self, _ahora):
        listar = lambda d, h: self.client.get(reverse('prestamos_pendientes'), {'desde': d, 'hasta': h}).status_code
        self.assertEqual(listar('2028-02-29', '2028-02-29'), 200)
        self.assertEqual(listar('2027-02-29', '2027-03-01'), 400)
